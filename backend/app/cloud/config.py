"""Nơi lưu đang dùng và khoá của từng nơi, ở tệp cloud-storage.json cạnh .env (chỉ chủ máy đọc được).

Không để trong database: database nằm trong bản sao lưu và bản xuất, khoá thì không được đi theo. Khoá không bao giờ
trả về trình duyệt (public()). Mặc định (chưa có tệp): lưu trên máy.
"""

from __future__ import annotations

import json
import logging
import os
import tempfile
import threading
from pathlib import Path

from ..config import ENV_FILE
from .base import Store
from .folder import FolderStore
from .gdrive import GoogleDriveStore
from .s3 import S3Store
from .webdav import WebDavStore

log = logging.getLogger("researchbook.cloud")

STORES: dict[str, type[Store]] = {"r2": S3Store, "gdrive": GoogleDriveStore, "s3": S3Store, "webdav": WebDavStore,
                                  "folder": FolderStore}
SECRET_FIELDS = ("secret", "password", "client_secret", "refresh_token")
PUBLIC_FIELDS = ("endpoint", "bucket", "region", "key_id", "url", "user", "path", "client_id")

_lock = threading.RLock()


def path() -> Path:
    return ENV_FILE.parent / "cloud-storage.json"


def load() -> dict:
    data = None
    with _lock:
        try:
            data = json.loads(path().read_text(encoding="utf-8"))
        except FileNotFoundError:
            pass
        except (OSError, ValueError):
            log.exception("Không đọc được cấu hình lưu trữ đám mây: tạm coi như lưu trên máy")
    if not isinstance(data, dict):
        data = {}
    conns = data.get("connections")
    conns = {k: v for k, v in conns.items() if k in STORES and _valid(k, v)} if isinstance(conns, dict) else {}
    provider = data.get("provider") if data.get("provider") in conns else None
    return {"mode": "cloud" if data.get("mode") == "cloud" and provider else "local", "provider": provider,
            "connections": conns}


def _valid(kind: str, conn: object) -> bool:
    try:
        STORES[kind](conn)  # type: ignore[call-arg]
        return True
    except Exception:  # noqa: BLE001 - tệp bị sửa tay: bỏ qua mục hỏng, không làm hỏng app
        return False


def _save(data: dict) -> None:
    file = path()
    file.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".cloud-storage.", suffix=".tmp", dir=str(file.parent))   # quyền 0600
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
        os.replace(tmp, file)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def connect(kind: str, conn: dict, *, use: bool = True) -> None:
    """Lưu một nơi đã kiểm tra xong và dùng luôn nơi đó (use=False: chỉ đổi khoá, giữ nguyên lựa chọn)."""
    with _lock:
        data = load()
        data["connections"][kind] = conn
        _save({**data, "mode": "cloud", "provider": kind} if use else data)


def disconnect(kind: str) -> None:
    with _lock:
        data = load()
        data["connections"].pop(kind, None)
        if data["provider"] == kind:
            data.update(mode="local", provider=None)
        _save(data)


def choose(provider: str | None) -> bool:
    """None = lưu trên máy. False nếu nơi đó chưa nối."""
    with _lock:
        data = load()
        if provider is not None and provider not in data["connections"]:
            return False
        _save({**data, "mode": "cloud" if provider else "local", "provider": provider or data["provider"]})
        return True


def active() -> Store | None:
    """Nơi nhận file mới. None = lưu trên máy."""
    data = load()
    return STORES[data["provider"]](data["connections"][data["provider"]]) if data["mode"] == "cloud" else None  # type: ignore[call-arg]


def stores() -> dict[str, Store]:
    """target -> nơi lưu, cho mọi nơi đã nối (file cũ ở nơi khác vẫn đọc / xoá được)."""
    out: dict[str, Store] = {}
    for kind, conn in load()["connections"].items():
        store = STORES[kind](conn)  # type: ignore[call-arg]
        out[store.target] = store
    return out


def secret_values() -> list[str]:
    """Để tệp báo lỗi xoá đúng các giá trị này nếu lỡ có trong nhật ký."""
    names = (*SECRET_FIELDS, "key_id", "client_id", "bucket", "user", "account")
    return [str(c[n]) for c in load()["connections"].values() for n in names if len(str(c.get(n) or "")) >= 4]


def public(conn: dict) -> dict:
    return {k: str(conn[k]) for k in PUBLIC_FIELDS if conn.get(k)}
