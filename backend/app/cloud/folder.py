"""Thư mục do ứng dụng của OneDrive, Dropbox, iCloud Drive, Google Drive... tự đồng bộ lên đám mây: không cần khoá nào."""

from __future__ import annotations

import json
import os
import shutil
import sys
import time
from pathlib import Path

from ..config import settings
from ..i18n import N_
from .base import ROOT, CloudError, Store, file_hash, incomplete_upload, missing_error

_MY_DRIVE = ("My Drive", "Drive của tôi", "Mon Drive", "Mi unidad", "Meine Ablage", "我的云端硬盘")  # i18n-ignore: tên thư mục


class FolderStore(Store):
    kind = "folder"

    def __init__(self, conn: dict):
        self.root = Path(conn["path"])
        self.target = f"folder:{os.path.normcase(str(self.root))}"

    @classmethod
    def connection(cls, kind: str, form: dict, old: dict | None) -> dict:
        raw = (form.get("path") or "").strip().strip('"')
        path = Path(raw).expanduser()
        if not raw or not path.is_absolute():
            raise CloudError(N_("Hãy nhập đường dẫn đầy đủ của thư mục, vd. C:\\Users\\Ten\\OneDrive."))
        path = path.resolve()
        if not path.is_dir():
            raise CloudError(N_("Không thấy thư mục {path}. Hãy kiểm tra ứng dụng đồng bộ đang chạy."), path=str(path))
        data = settings.data_dir.resolve()
        if path == data or path.is_relative_to(data):
            raise CloudError(N_("Thư mục này là nơi ResearchBook lưu dữ liệu trên máy. Hãy chọn thư mục của ứng dụng đồng bộ."))
        return {"kind": kind, "path": str(path), "label": str(path)}

    def _file(self, key: str) -> Path:
        if not self.root.is_dir():
            raise CloudError(N_("Không thấy thư mục {path}. Hãy kiểm tra ứng dụng đồng bộ đang chạy."), path=str(self.root),
                             retry=True)
        file = (self.root / key).resolve()
        if not file.is_relative_to(self.root.resolve() / ROOT):
            raise missing_error()
        return file

    def put(self, path: Path, folder: str, name: str) -> str:
        key = "/".join(p for p in (ROOT, folder, name) if p)
        dest = self._file(key)
        part = dest.with_name(f".{dest.name}.part")
        try:
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, part)
            with open(part, "rb+") as f:
                os.fsync(f.fileno())
            if file_hash(part, "sha256") != file_hash(path, "sha256"):
                raise incomplete_upload()
            os.replace(part, dest)
        except OSError as exc:
            if not path.is_file():
                raise FileNotFoundError(str(path)) from exc      # nguồn vừa bị xoá, không phải lỗi của nơi lưu
            raise CloudError(N_("Không ghi được vào {path}: {error}"), path=str(self.root),
                             error=exc.strerror or type(exc).__name__, retry=True) from exc
        finally:
            _unlink(part)
        return key

    def get(self, key: str, dest: Path) -> None:
        file = self._file(key)
        if not file.is_file():
            raise missing_error()
        try:
            shutil.copyfile(file, dest)
        except OSError as exc:
            raise CloudError(N_("Không đọc được file trong {path}: {error}"), path=str(self.root),
                             error=exc.strerror or type(exc).__name__, retry=True) from exc

    def delete(self, key: str, *, forever: bool = False) -> None:
        file = self._file(key)
        try:
            file.unlink(missing_ok=True)
        except OSError as exc:
            raise CloudError(N_("Không xoá được file trong {path}: {error}"), path=str(self.root),
                             error=exc.strerror or type(exc).__name__, retry=True) from exc
        if file.parent != self.root.resolve() / ROOT:
            try:
                file.parent.rmdir()   # chỉ xoá được khi thư mục của notebook đã trống
            except OSError:
                pass


def _unlink(path: Path) -> None:
    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass


# ------------------------------------------------------------------ tự tìm thư mục đồng bộ có sẵn trên máy

_found: tuple[float, list[dict]] = (0.0, [])


def suggestions() -> list[dict]:
    """Nhớ lại một phút: giao diện hỏi trạng thái mỗi giây lúc đang chuyển file."""
    global _found
    if not _found[0] or time.monotonic() - _found[0] > 60:
        _found = (time.monotonic(), _find())
    return _found[1]


def _find() -> list[dict]:
    home = Path.home()
    found: list[tuple[str, Path]] = []
    for name, env in (("OneDrive", "OneDriveConsumer"), ("OneDrive", "OneDriveCommercial"), ("OneDrive", "OneDrive")):
        if os.environ.get(env):
            found.append((name, Path(os.environ[env])))
    found += [("Dropbox", p) for p in _dropbox(home)]
    found += [("iCloud Drive", home / "iCloudDrive"),
              ("iCloud Drive", home / "Library" / "Mobile Documents" / "com~apple~CloudDocs")]
    storage = home / "Library" / "CloudStorage"      # macOS: OneDrive, Google Drive, Dropbox đời mới
    try:
        for d in sorted(storage.iterdir()) if storage.is_dir() else []:
            name = d.name.split("-", 1)[0]
            if name == "GoogleDrive":
                found += [("Google Drive", d / n) for n in _MY_DRIVE]
            elif name in ("OneDrive", "Dropbox", "Box"):
                found.append((name, d))
    except OSError:
        pass
    found += [("Google Drive", d / n) for d in _windows_google_drives() for n in _MY_DRIVE]
    out, seen = [], set()
    for name, path in found:
        key = os.path.normcase(str(path))
        try:
            if key in seen or not path.is_dir():
                continue
        except OSError:
            continue
        seen.add(key)
        out.append({"name": name, "path": str(path)})
    return out


def _dropbox(home: Path) -> list[Path]:
    out = []
    for info in (Path(os.environ.get("LOCALAPPDATA") or home) / "Dropbox" / "info.json",
                 Path(os.environ.get("APPDATA") or home) / "Dropbox" / "info.json", home / ".dropbox" / "info.json"):
        try:
            data = json.loads(info.read_text(encoding="utf-8"))
            out += [Path(v["path"]) for v in data.values() if isinstance(v, dict) and v.get("path")]
        except (OSError, ValueError, AttributeError):
            continue
    return out


def _windows_google_drives() -> list[Path]:
    """Ổ đĩa ảo của Google Drive. Chỉ xem ổ gắn trong máy: hỏi ổ mạng đang mất kết nối sẽ treo vài giây."""
    if sys.platform != "win32":
        return []
    import ctypes

    kernel = ctypes.windll.kernel32
    mask = kernel.GetLogicalDrives()
    drives = [f"{chr(65 + i)}:\\" for i in range(2, 26) if mask >> i & 1]
    return [Path(d) for d in drives if kernel.GetDriveTypeW(d) == 3 and Path(d, ".shortcut-targets-by-id").exists()]
