"""Chuyển file gốc giữa máy và đám mây ở nền, lần lượt từng file.

- Đang chọn đám mây: mọi nguồn đã xử lý xong mà file còn ở máy được tải lên. Tải lên + kiểm tra đủ -> ghi database -> MỚI
  xoá bản trên máy, nên mất mạng / tắt máy giữa chừng không bao giờ mất file.
- bring_back(): đưa file từ đám mây về máy (khi đã chọn lưu trên máy), theo đúng thứ tự an toàn đó.
- cloud_deletes: file của nguồn / notebook đã xoá, xoá dần trên đám mây.
- Lỗi thì dừng lượt, ghi lại để giao diện hiện, tự thử lại sau RETRY_SECONDS (hoặc khi có nguồn mới / mở lại app).
"""

from __future__ import annotations

import logging
import os
import shutil
import sqlite3
import threading
from collections.abc import Callable
from pathlib import Path, PurePosixPath

from ..config import settings
from ..db import connect, now_iso
from ..i18n import N_
from . import config
from .base import CloudError, Store, missing_error, place

log = logging.getLogger("researchbook.cloud")

RETRY_SECONDS = 600
QUICK_RETRIES = (2, 6)               # giây: mạng chập chờn thì thử lại ngay vài lần trước khi dừng cả lượt
SPARE_BYTES = 200 * 1024 * 1024      # chừa lại trên ổ đĩa khi đưa file về máy

_lock = threading.Lock()
_thread: threading.Thread | None = None
_timer: threading.Timer | None = None
_again = False
_bring_back = False
_stopping = threading.Event()
_state: dict = {"direction": None, "done": 0, "total": 0, "current": None}
_error: CloudError | None = None


# ------------------------------------------------------------------ điều khiển

def start() -> None:
    """Lúc mở app: làm tiếp việc còn dở của lần trước."""
    _stopping.clear()
    kick()


def stop() -> None:
    global _bring_back
    _stopping.set()
    with _lock:
        _bring_back = False
        _cancel_timer()


def kick() -> None:
    """Có thể có việc mới: chạy một lượt ở nền (đang chạy thì làm thêm lượt nữa sau đó)."""
    global _thread, _again
    with _lock:
        if _stopping.is_set():
            return
        _cancel_timer()
        if _thread is not None:
            _again = True
            return
        _thread = threading.Thread(target=_loop, daemon=True, name="cloud-files")
        _thread.start()


def bring_back() -> None:
    global _bring_back
    with _lock:
        _bring_back = True
    kick()


def cancel_bring_back() -> None:
    global _bring_back
    with _lock:
        _bring_back = False


def status() -> dict:
    with _lock:
        return {"running": _state["direction"] is not None, **_state, "error": _error.message if _error else None,
                "needs_login": bool(_error and _error.auth)}


def error_text() -> str | None:
    """Loại lỗi gần nhất, không kèm địa chỉ / đường dẫn (cho tệp báo lỗi)."""
    with _lock:
        return _error.text if _error else None


def clear_error() -> None:
    global _error
    with _lock:
        _error = None


def _cancel_timer() -> None:
    global _timer
    if _timer is not None:
        _timer.cancel()
        _timer = None


def _loop() -> None:
    global _thread, _again, _error, _timer, _bring_back
    while True:
        error: CloudError | None = None
        try:
            _pass()
        except CloudError as exc:
            error = exc
            log.warning("Chưa chuyển được file với đám mây: %s", exc.text)
        except Exception:  # noqa: BLE001 - lỗi lạ không được làm chết luồng mà không báo
            log.exception("Lỗi khi chuyển file với đám mây")
            error = CloudError(N_("Có lỗi khi chuyển file. ResearchBook sẽ thử lại sau."), retry=True)
        with _lock:
            _error = error
            _state.update(direction=None, done=0, total=0, current=None)
            if _again and not _stopping.is_set():
                _again = False
                continue
            _again = False
            _thread = None
            if error is not None and not error.auth and not error.final and not _stopping.is_set():
                _timer = threading.Timer(RETRY_SECONDS, kick)
                _timer.daemon = True
                _timer.start()
            elif error is not None:
                _bring_back = False
            return


def _pass() -> None:
    global _bring_back
    conn = connect()
    try:
        _upload_all(conn)
        if _bring_back:
            _download_all(conn)
            cancel_bring_back()
        _delete_all(conn)
    finally:
        conn.close()


def _progress(**values: object) -> None:
    with _lock:
        _state.update(values)


def _patiently(job: Callable[[], object]) -> object:
    for wait in (*QUICK_RETRIES, None):
        try:
            return job()
        except CloudError as exc:
            if not exc.retry or wait is None or _stopping.wait(wait):
                raise
    raise AssertionError


# ------------------------------------------------------------------ máy -> đám mây

def waiting(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    """Nguồn đã xử lý xong mà file gốc còn ở máy (nguồn lỗi giữ file ở máy để bấm "Xử lý lại")."""
    from ..services.ingestion import FILE_SOURCE_TYPES

    marks = ",".join("?" for _ in FILE_SOURCE_TYPES)
    return conn.execute(
        "SELECT s.id, s.notebook_id, s.file_path, s.original_name, s.title, s.size_bytes, n.title AS notebook_title"
        " FROM sources s JOIN notebooks n ON n.id = s.notebook_id"
        f" WHERE s.status = 'ready' AND s.file_path IS NOT NULL AND s.type IN ({marks}) ORDER BY s.created_at",
        tuple(FILE_SOURCE_TYPES)).fetchall()


def _upload_all(conn: sqlite3.Connection) -> None:
    from ..services.ingestion import remove_file_quietly, upload_path

    rows = [r for r in waiting(conn) if upload_path(r["file_path"]).is_file()] if config.active() else []
    for i, r in enumerate(rows):
        store = config.active()      # hỏi lại mỗi file: người dùng có thể vừa đổi nơi lưu
        if store is None or _stopping.is_set():
            return
        name = r["original_name"] or r["title"]
        _progress(direction="up", done=i, total=len(rows), current=name)
        path = upload_path(r["file_path"])
        folder, file_name = place(r["notebook_title"], r["notebook_id"], name, r["id"], path.suffix.lower())
        try:
            key = str(_patiently(lambda: store.put(path, folder, file_name)))  # noqa: B023 - chạy ngay trong vòng lặp
        except FileNotFoundError:
            continue                 # nguồn vừa bị xoá, hoặc vừa bỏ file gốc
        with conn:
            moved = conn.execute(
                "UPDATE sources SET file_path = NULL, cloud_target = ?, cloud_key = ?, updated_at = ?"
                " WHERE id = ? AND file_path = ? AND status = 'ready'",
                (store.target, key, now_iso(), r["id"], r["file_path"])).rowcount
            if not moved:            # nguồn đổi trong lúc tải lên: bỏ bản vừa tải, lượt sau xét lại
                _queue_delete(conn, store.target, key)
        if moved:
            remove_file_quietly(path)


# ------------------------------------------------------------------ đám mây -> máy

def _download_all(conn: sqlite3.Connection) -> None:
    from ..services.ingestion import remove_file_quietly, upload_path

    stores = config.stores()
    rows = [r for r in conn.execute("SELECT id, notebook_id, original_name, title, size_bytes, cloud_target, cloud_key"
                                    " FROM sources WHERE cloud_key IS NOT NULL ORDER BY created_at")
            if r["cloud_target"] in stores]
    lost = 0
    for i, r in enumerate(rows):
        if _stopping.is_set() or not _bring_back or config.active() is not None:
            return
        _progress(direction="down", done=i, total=len(rows), current=r["original_name"] or r["title"])
        rel = f"{r['notebook_id']}/{r['id']}{_suffix(r['cloud_key'])}"
        dest = upload_path(rel)
        try:
            _patiently(lambda: fetch(stores[r["cloud_target"]], r["cloud_key"], dest, r["size_bytes"]))  # noqa: B023
        except CloudError as exc:
            if not exc.missing:
                raise
            lost += 1                # người dùng đã tự xoá trên đám mây: các file khác vẫn đưa về
            continue
        with conn:
            moved = conn.execute(
                "UPDATE sources SET file_path = ?, size_bytes = ?, cloud_target = NULL, cloud_key = NULL, updated_at = ?"
                " WHERE id = ? AND cloud_target = ? AND cloud_key = ?",
                (rel, dest.stat().st_size, now_iso(), r["id"], r["cloud_target"], r["cloud_key"])).rowcount
            if moved:
                _queue_delete(conn, r["cloud_target"], r["cloud_key"])
        if not moved:
            remove_file_quietly(dest)
    if lost:
        raise CloudError(N_("Có {n} file không còn trên đám mây nên không đưa về được. Nội dung chữ vẫn dùng bình thường."),
                         n=lost, final=True)


def _suffix(key: str) -> str:
    suffix = PurePosixPath(key).suffix.lower()
    return suffix if suffix[1:].isalnum() and len(suffix) <= 10 else ""


def fetch(store: Store, key: str, dest: Path, size: int | None) -> None:
    """Tải một file về `dest`; chỉ hiện ra ở đó khi đã đủ (so với dung lượng dịch vụ báo). `size` chỉ để ước tính chỗ
    trống: người dùng có thể đã sửa file ngay trên đám mây."""
    if size and shutil.disk_usage(settings.data_dir).free < size + SPARE_BYTES:
        raise CloudError(N_("Ổ đĩa không đủ chỗ trống để đưa file về máy. Hãy dọn bớt rồi thử lại."))
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(f"{dest.name}.part")
    try:
        store.get(key, part)
        os.replace(part, dest)
    finally:
        part.unlink(missing_ok=True)


def fetch_for_reading(row: sqlite3.Row) -> Path | None:
    """"Xử lý lại" nguồn có file trên đám mây: tải về tạm. None nếu lúc này không lấy được (dùng phần chữ đã lưu)."""
    from ..services.ingestion import upload_path

    dest = upload_path(f"{row['notebook_id']}/{row['id']}.cloud{_suffix(row['cloud_key'])}")
    try:
        store = config.stores().get(row["cloud_target"])
        if store is None:
            raise missing_error()
        fetch(store, row["cloud_key"], dest, row["size_bytes"])
        return dest
    except (CloudError, OSError) as exc:
        log.warning("Không lấy được file gốc từ đám mây, dùng phần chữ đã lưu: %s", getattr(exc, "text", type(exc).__name__))
        return None


# ------------------------------------------------------------------ xoá trên đám mây

def _queue_delete(conn: sqlite3.Connection, target: str, key: str) -> None:
    conn.execute("INSERT OR IGNORE INTO cloud_deletes (target, key, created_at) VALUES (?, ?, ?)",
                 (target, key, now_iso()))


def _delete_all(conn: sqlite3.Connection) -> None:
    rows = conn.execute("SELECT target, key FROM cloud_deletes ORDER BY created_at").fetchall()
    stores = config.stores() if rows else {}
    for r in rows:
        store = stores.get(r["target"])
        if store is None:
            continue                 # nơi này đang ngắt kết nối: để dành, nối lại thì xoá tiếp
        if _stopping.is_set():
            return
        # Bản khôi phục từ sao lưu có thể vẫn dùng file này: còn nguồn trỏ tới thì không xoá.
        if conn.execute("SELECT 1 FROM sources WHERE cloud_target = ? AND cloud_key = ?", tuple(r)).fetchone() is None:
            _patiently(lambda: store.delete(r["key"]))  # noqa: B023
        with conn:
            conn.execute("DELETE FROM cloud_deletes WHERE target = ? AND key = ?", tuple(r))


# ------------------------------------------------------------------ số liệu

def counts(conn: sqlite3.Connection) -> dict:
    rows = waiting(conn)
    out = {"on_device": {"count": len(rows), "bytes": sum(r["size_bytes"] or 0 for r in rows)},
           "by_target": {}}
    for target, n, size in conn.execute("SELECT cloud_target, COUNT(*), COALESCE(SUM(size_bytes), 0) FROM sources"
                                        " WHERE cloud_key IS NOT NULL GROUP BY cloud_target"):
        out["by_target"][target] = {"count": n, "bytes": size}
    return out
