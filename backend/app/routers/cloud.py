"""Cài đặt → Lưu trữ → "Tài liệu sổ tay lưu ở đâu?": trên máy này, hoặc trên đám mây của người dùng (app/cloud)."""

from __future__ import annotations

import sqlite3
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse

from ..cloud import config, folder, gdrive, sync
from ..cloud.base import CloudError, check
from ..db import get_db
from ..i18n import N_, tr
from ..schemas import CloudChoice, CloudConnect, CloudConnection, CloudLogin, CloudStatus
from ..security import LOCAL_HOSTS

router = APIRouter(prefix="/storage/cloud", tags=["storage"])

_login_error: CloudError | None = None     # lượt đăng nhập Google gần nhất hỏng vì sao (Google chuyển về bằng một trang mới)


def _status(db: sqlite3.Connection) -> CloudStatus:
    data = config.load()
    counts = sync.counts(db)
    by_target = counts["by_target"]
    connections = []
    for kind, conn in data["connections"].items():
        files = by_target.pop(config.STORES[kind](conn).target, None) or {"count": 0, "bytes": 0}  # type: ignore[call-arg]
        connections.append(CloudConnection(kind=kind, label=conn.get("label") or kind, fields=config.public(conn),
                                           files=files))
    state = sync.status()
    if _login_error is not None and state["error"] is None:
        state.update(error=_login_error.message, needs_login=True)
    return CloudStatus(
        mode="cloud" if data["mode"] == "cloud" else "device", provider=data["provider"], connections=connections,
        on_device=counts["on_device"],
        unreachable={"count": sum(f["count"] for f in by_target.values()), "bytes": sum(f["bytes"] for f in by_target.values())},
        sync=state, google_ready=gdrive.shared_client() is not None, suggestions=folder.suggestions())


def _known(kind: str) -> str:
    if kind not in config.STORES:
        raise HTTPException(404, tr("Không có nơi lưu trữ này."))
    return kind


def _forget_errors() -> None:
    global _login_error
    _login_error = None
    sync.clear_error()


def _use(kind: str, conn: dict) -> None:
    """Thử ghi, đọc, xoá một file nhỏ; được thì lưu lại và dùng luôn."""
    store = config.STORES[kind](conn)  # type: ignore[call-arg]
    check(store)
    if "region" in conn:
        conn["region"] = store.region  # type: ignore[attr-defined]  # vùng đúng do máy chủ cho biết
    config.connect(kind, conn)
    _forget_errors()
    sync.kick()


@router.get("", response_model=CloudStatus)
def cloud_status(db: sqlite3.Connection = Depends(get_db)):
    return _status(db)


@router.put("/choice", response_model=CloudStatus)
def choose(body: CloudChoice, db: sqlite3.Connection = Depends(get_db)):
    if body.provider is not None:
        _known(body.provider)
        sync.cancel_bring_back()
    if not config.choose(body.provider):
        raise HTTPException(409, tr("Nơi này chưa được kết nối."))
    _forget_errors()
    sync.kick()
    return _status(db)


@router.post("/retry", response_model=CloudStatus)
def retry(db: sqlite3.Connection = Depends(get_db)):
    _forget_errors()
    sync.kick()
    return _status(db)


@router.post("/bring-back", response_model=CloudStatus)
def bring_back(db: sqlite3.Connection = Depends(get_db)):
    if config.active() is not None:
        raise HTTPException(409, tr("Hãy chọn lưu trên máy này trước, rồi đưa file về."))
    _forget_errors()
    sync.bring_back()
    return _status(db)


def _to_google(request: Request, form: dict, *, pick: bool = False) -> CloudLogin:
    _forget_errors()
    host = request.headers.get("host", "")
    name = urlsplit(f"//{host}").hostname or ""
    if name not in LOCAL_HOSTS:
        raise HTTPException(409, tr("Google chỉ cho đăng nhập khi mở ResearchBook bằng địa chỉ http://127.0.0.1. Hãy mở "
                                    "bằng địa chỉ đó rồi thử lại."))
    try:
        return CloudLogin(url=gdrive.start_login(form, config.load()["connections"].get("gdrive"), f"http://{host}",
                                                 pick=pick))
    except CloudError as exc:
        raise HTTPException(422, exc.message) from exc


@router.post("/google/login", response_model=CloudLogin)
def google_login(body: CloudConnect, request: Request):
    return _to_google(request, body.model_dump())


@router.post("/google/folder", response_model=CloudLogin)
def google_pick_folder(request: Request):
    """Trang của Google để chọn thư mục sẽ chứa thư mục ResearchBook."""
    conn = config.load()["connections"].get("gdrive")
    if conn is None:
        raise HTTPException(409, tr("Nơi này chưa được kết nối."))
    return _to_google(request, {"client_id": conn["client_id"]}, pick=True)


@router.get("/google/folder", include_in_schema=False)
def google_open_folder():
    """Mở thư mục ResearchBook trên Google Drive (nút "Mở trong Drive", ở thẻ mới)."""
    global _login_error
    conn = config.load()["connections"].get("gdrive")
    try:
        if conn is None:
            raise CloudError(N_("Nơi này chưa được kết nối."))
        return RedirectResponse(gdrive.GoogleDriveStore(conn).folder_url(), status_code=303)
    except CloudError as exc:
        _login_error = exc
        return RedirectResponse("/settings?tab=storage&cloud=failed", status_code=303)


def _move_google_folder(conn: dict, picked: str) -> None:
    old = config.load()["connections"].get("gdrive")
    if old is None or old["client_id"] != conn["client_id"]:
        raise CloudError(N_("Lượt đăng nhập này không còn hiệu lực. Hãy bấm đăng nhập lại."))
    if old["account"] != conn["account"]:
        raise CloudError(N_("Bạn vừa chọn một tài khoản Google khác. Hãy chọn lại bằng tài khoản {email}."), email=old["label"])
    if not picked:
        raise gdrive.nothing_picked()
    gdrive.GoogleDriveStore(conn).move_into(picked)
    config.connect("gdrive", conn, use=False)
    _forget_errors()
    sync.kick()


@router.get("/google/callback", include_in_schema=False)
def google_callback(state: str = "", code: str = "", error: str = "", picked_file_ids: str = ""):
    """Google chuyển trình duyệt về đây (qua main.spa). Chỉ nhận lượt đăng nhập do chính app vừa mở (state)."""
    global _login_error
    try:
        conn, pick = gdrive.finish_login(state, code, error)
        if pick:
            _move_google_folder(conn, picked_file_ids.split(",")[0].strip())
        else:
            _use("gdrive", conn)
        result = "moved" if pick else "connected"
    except CloudError as exc:
        _login_error = exc
        result = "failed"
    except Exception as exc:  # noqa: BLE001 - không để người dùng dừng ở một trang JSON lỗi
        sync.log.exception("Lỗi khi nối Google Drive")
        _login_error = CloudError(N_("Chưa nối được Google Drive ({name}). Hãy thử lại."), name=type(exc).__name__)
        result = "failed"
    return RedirectResponse(f"/settings?tab=storage&cloud={result}", status_code=303)


@router.put("/{kind}", response_model=CloudStatus)
def connect(kind: str, body: CloudConnect, db: sqlite3.Connection = Depends(get_db)):
    if _known(kind) == "gdrive":
        raise HTTPException(409, tr("Google Drive được nối bằng nút đăng nhập Google."))
    try:
        old = config.load()["connections"].get(kind)
        _use(kind, config.STORES[kind].connection(kind, body.model_dump(), old))  # type: ignore[attr-defined]
    except CloudError as exc:
        raise HTTPException(422, exc.message) from exc
    return _status(db)


@router.delete("/{kind}", response_model=CloudStatus)
def disconnect(kind: str, db: sqlite3.Connection = Depends(get_db)):
    """Quên khoá trên máy này. File ở đám mây giữ nguyên."""
    config.disconnect(_known(kind))
    _forget_errors()
    return _status(db)
