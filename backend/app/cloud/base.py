"""Phần chung của mọi nơi lưu: lỗi, đặt tên file, gọi mạng, kiểm tra kết nối."""

from __future__ import annotations

import hashlib
import ipaddress
import re
import secrets
import tempfile
import unicodedata
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from ..i18n import N_, tr

ROOT = "ResearchBook"          # thư mục của app trong kho của người dùng
BLOCK = 1024 * 1024
TRANSPORT: httpx.BaseTransport | None = None   # test thay bằng máy chủ giả


class CloudError(Exception):
    """Lỗi hiện cho người dùng. Giữ câu gốc + biến để luồng nền ghi lại, lúc trả về mới dịch theo ngôn ngữ đang xem."""

    def __init__(self, text: str, *, auth: bool = False, missing: bool = False, retry: bool = False, final: bool = False,
                 **values: object):
        super().__init__(text)
        self.text = text
        self.values = values
        self.auth = auth          # khoá sai / hết hạn: thử lại vô ích cho tới khi người dùng nối lại
        self.missing = missing    # file không còn ở đó
        self.retry = retry        # lỗi thoáng qua (mạng, máy chủ bận): đáng thử lại ngay
        self.final = final        # đã làm hết phần làm được: không tự thử lại

    @property
    def message(self) -> str:
        return tr(self.text, **self.values)

    def __str__(self) -> str:
        return self.message


class Store:
    """Một nơi lưu đã nối. `target` nhận diện nơi chứa: đổi bucket / tài khoản thì target khác."""

    kind = ""
    target = ""

    def put(self, path: Path, folder: str, name: str) -> str:
        """Tải file lên và kiểm tra đủ. Trả về key để sau này đọc / xoá."""
        raise NotImplementedError

    def get(self, key: str, dest: Path) -> None:
        raise NotImplementedError

    def delete(self, key: str, *, forever: bool = False) -> None:
        """Xoá file; không còn file cũng coi là xong. forever=False: vào thùng rác nếu dịch vụ có."""
        raise NotImplementedError


# ------------------------------------------------------------------ đặt tên

_BAD_CHARS = re.compile(r'[\x00-\x1f\x7f<>:"/\\|?*]+')
_RESERVED = re.compile(r"(?i)^(con|prn|aux|nul|com\d|lpt\d)$")


def safe_name(text: str, limit: int) -> str:
    """Tên dùng được trên mọi dịch vụ và mọi hệ điều hành, giữ chữ có dấu."""
    text = " ".join(_BAD_CHARS.sub(" ", unicodedata.normalize("NFC", text or "")).split())
    text = text[:limit].strip(" .")
    return f"_{text}" if _RESERVED.match(text) else text


def place(notebook_title: str, notebook_id: str, file_name: str, source_id: str, suffix: str) -> tuple[str, str]:
    """(thư mục, tên file) dễ đọc khi người dùng mở kho của mình. Mã ngắn ở cuối để không bao giờ trùng tên."""
    stem = file_name[: -len(suffix)] if suffix and file_name.lower().endswith(suffix) else file_name
    folder = f"{safe_name(notebook_title, 60) or 'Notebook'} ({notebook_id[:8]})"
    return folder, f"{safe_name(stem, 80) or 'file'} ({source_id[:8]}){suffix}"


# ------------------------------------------------------------------ địa chỉ

def is_private_host(host: str) -> bool:
    """Máy trong nhà (NAS, MinIO chạy trên máy): cho dùng http."""
    host = host.strip("[]").lower()
    if host == "localhost" or host.endswith((".localhost", ".local", ".lan", ".home.arpa")) or (host and "." not in host
                                                                                              and ":" not in host):
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    return ip.is_private or ip.is_loopback


def clean_url(raw: str) -> str:
    """Địa chỉ máy chủ, bỏ dấu / cuối. Bắt buộc https, trừ máy trong mạng nội bộ."""
    raw = (raw or "").strip()
    if raw and "://" not in raw:
        raw = "https://" + raw
    try:
        parts = urlsplit(raw)
        port = parts.port
    except ValueError:
        raise CloudError(N_("Địa chỉ chưa đúng. Hãy dán lại nguyên địa chỉ từ trang của dịch vụ.")) from None
    host = parts.hostname or ""
    if parts.scheme not in ("http", "https") or not host or parts.username or parts.password or re.search(r"\s", raw):
        raise CloudError(N_("Địa chỉ chưa đúng. Hãy dán lại nguyên địa chỉ từ trang của dịch vụ."))
    if parts.scheme == "http" and not is_private_host(host):
        raise CloudError(N_("Địa chỉ phải bắt đầu bằng https:// để khoá và tài liệu được mã hoá trên đường truyền."))
    netloc = f"[{host}]" if ":" in host else host
    if port and port != (443 if parts.scheme == "https" else 80):
        netloc += f":{port}"
    return f"{parts.scheme}://{netloc}{parts.path.rstrip('/')}"


def clean_secret(raw: str, label: str) -> str:
    value = (raw or "").strip()
    if not value:
        raise CloudError(N_("Chưa nhập {field}."), field=label)
    if len(value) > 4096 or re.search(r"[\x00-\x1f\x7f]", value):
        raise CloudError(N_("{field} có ký tự lạ. Hãy sao chép lại."), field=label)
    return value


# ------------------------------------------------------------------ gọi mạng

def client() -> httpx.Client:
    # Không tự theo chuyển hướng: khoá và tài liệu chỉ gửi tới đúng máy chủ người dùng đã nhập.
    return httpx.Client(timeout=httpx.Timeout(60.0, connect=20.0, read=180.0, write=180.0), transport=TRANSPORT,
                        follow_redirects=False, headers={"User-Agent": "ResearchBook", "Accept-Encoding": "identity"})


@contextmanager
def network(host: str) -> Iterator[None]:
    """Đổi lỗi mạng của httpx thành câu dễ hiểu."""
    try:
        yield
    except httpx.TimeoutException as exc:
        raise CloudError(N_("{host} không trả lời kịp. ResearchBook sẽ thử lại sau."), host=host, retry=True) from exc
    except (httpx.TransportError, httpx.InvalidURL) as exc:
        raise CloudError(N_("Không kết nối được tới {host}. Kiểm tra mạng và địa chỉ rồi thử lại."), host=host,
                         retry=True) from exc


def server_error(host: str, status: int) -> CloudError:
    return CloudError(N_("{host} báo lỗi {status}. Hãy thử lại sau."), host=host, status=status,
                      retry=status >= 500 or status in (408, 423, 425, 429))


def missing_error() -> CloudError:
    return CloudError(N_("Không tìm thấy file trên đám mây. Có thể file đã bị xoá ở đó."), missing=True)


def incomplete_upload() -> CloudError:
    return CloudError(N_("File tải lên chưa đủ. File vẫn còn trên máy và sẽ được tải lại."), retry=True)


def save_response(resp: httpx.Response, dest: Path) -> None:
    """Ghi nội dung tải về ra file, so với độ dài máy chủ báo."""
    size = 0
    with open(dest, "wb") as out:
        for block in resp.iter_raw(BLOCK):
            size += len(block)
            out.write(block)
    expected = resp.headers.get("content-length", "")
    if expected.isdigit() and int(expected) != size:
        raise CloudError(N_("File tải về chưa đủ. Hãy thử lại."), retry=True)


def file_hash(path: Path, name: str) -> str:
    h = hashlib.new(name, usedforsecurity=False)
    with open(path, "rb") as f:
        while block := f.read(BLOCK):
            h.update(block)
    return h.hexdigest()


# ------------------------------------------------------------------ kiểm tra kết nối

def check(store: Store) -> None:
    """Ghi, đọc lại rồi xoá một file nhỏ: chắc chắn đủ quyền TRƯỚC khi giao tài liệu cho nơi này."""
    data = secrets.token_hex(24).encode()
    with tempfile.TemporaryDirectory(prefix="researchbook-cloud-", ignore_cleanup_errors=True) as tmp:
        src, back = Path(tmp) / "a.txt", Path(tmp) / "b.txt"
        src.write_bytes(data)
        key = store.put(src, "", f"researchbook-test-{secrets.token_hex(4)}.txt")
        try:
            store.get(key, back)
            same = back.read_bytes() == data
        finally:
            store.delete(key, forever=True)
    if not same:
        raise CloudError(N_("Nơi lưu này trả về file khác với file đã gửi nên chưa dùng được."))
