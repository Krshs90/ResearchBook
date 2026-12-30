"""Google Drive qua API chính thức, quyền drive.file: app CHỈ thấy file do chính nó tạo, không đọc được phần còn lại.

Đăng nhập kiểu ứng dụng máy tính (OAuth + PKCE): trình duyệt mở trang của Google, đồng ý xong Google chuyển về đúng địa
chỉ ResearchBook đang chạy trên máy (http://127.0.0.1:<cổng>/?state=…&code=…, main.py chuyển tiếp vào finish_login).

Google bắt mỗi ứng dụng có một OAuth client. Có tệp google-client.json cạnh tệp này (tệp JSON tải từ Google Cloud, không
đưa lên git, có trong gói npm - docs/development.md) thì người dùng chỉ còn một nút "Đăng nhập Google"; không có thì họ tự
tạo client và dán vào. Client loại "Desktop app" không giữ được bí mật theo thiết kế của Google (có client còn không có
Client secret); PKCE bảo vệ lượt đăng nhập.

Mọi file nằm trong một thư mục ResearchBook, nhận ra bằng dấu riêng (appProperties) chứ không bằng tên hay chỗ đặt: người
dùng dời hoặc đổi tên nó trong Drive thì app vẫn tìm thấy. "Chọn thư mục" là cùng lượt đăng nhập đó kèm trang chọn thư mục
của Google (Google Picker): chọn thư mục nào thì app được thêm file vào đúng thư mục ấy, không thấy những gì có sẵn bên trong.
"""

from __future__ import annotations

import base64
import hashlib
import json
import re
import secrets
import threading
import time
from pathlib import Path
from urllib.parse import quote, urlencode

import httpx

from ..i18n import N_
from .base import (
    ROOT,
    CloudError,
    Store,
    clean_secret,
    client,
    file_hash,
    incomplete_upload,
    missing_error,
    network,
    save_response,
    server_error,
)

CLIENT_FILE = Path(__file__).with_name("google-client.json")

SCOPE = "https://www.googleapis.com/auth/drive.file"
AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
API = "https://www.googleapis.com/drive/v3"
UPLOAD = "https://www.googleapis.com/upload/drive/v3/files"
HOST = "Google Drive"
FOLDER_MIME = "application/vnd.google-apps.folder"
ROOT_MARK = {"researchbook": "root"}                # dấu của thư mục ResearchBook, chỉ app này đọc được
LOGIN_TTL = 15 * 60
_CLIENT_ID = re.compile(r"[0-9A-Za-z-]{6,200}\.apps\.googleusercontent\.com")

_lock = threading.Lock()
_login: dict | None = None                          # lượt đăng nhập đang chờ Google trả về (chỉ một)
_tokens: dict[str, tuple[str, float]] = {}          # refresh token -> (access token, hết hạn lúc)


def shared_client() -> tuple[str, str] | None:
    """(Client ID, Client secret) chung của dự án, hoặc None. Client secret có thể trống."""
    try:
        data = json.loads(CLIENT_FILE.read_text(encoding="utf-8"))["installed"]      # "installed" = loại Desktop app
        client_id, secret = str(data["client_id"]), str(data.get("client_secret") or "")
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None
    return (client_id, secret) if _CLIENT_ID.fullmatch(client_id) else None


# ------------------------------------------------------------------ đăng nhập

def start_login(form: dict, old: dict | None, redirect_uri: str, *, pick: bool = False) -> str:
    """Địa chỉ trang đồng ý của Google. pick=True: đồng ý xong Google cho chọn một thư mục."""
    global _login
    shared = shared_client()
    if shared and not form.get("client_id"):
        client_id, client_secret = shared
    else:       # client riêng của người dùng, kể cả khi đăng nhập lại sau khi app có client chung (file cũ thuộc client đó)
        client_id = clean_secret(form.get("client_id", ""), "Client ID")
        if not _CLIENT_ID.fullmatch(client_id):
            raise CloudError(N_("Client ID chưa đúng. Client ID luôn kết thúc bằng .apps.googleusercontent.com."))
        client_secret = (form.get("client_secret") or "").strip()
        if not client_secret and old and old.get("client_id") == client_id:
            client_secret = old.get("client_secret", "")
        if client_secret:
            client_secret = clean_secret(client_secret, "Client secret")
    state, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(64)
    with _lock:
        _login = {"state": state, "verifier": verifier, "client_id": client_id, "client_secret": client_secret,
                  "redirect_uri": redirect_uri, "at": time.monotonic(), "pick": pick}
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    extra = {"trigger_onepick": "true", "allow_folder_selection": "true", "mimetypes": FOLDER_MIME,
             "login_hint": (old or {}).get("label", "")} if pick else {}
    return AUTH_URL + "?" + urlencode({
        "client_id": client_id, "redirect_uri": redirect_uri, "response_type": "code", "scope": SCOPE, "state": state,
        "code_challenge": challenge, "code_challenge_method": "S256", "access_type": "offline", "prompt": "consent",
        **extra})


def is_login_state(state: str) -> bool:
    with _lock:
        return bool(state and _login and secrets.compare_digest(_login["state"].encode(), state.encode()))


def finish_login(state: str, code: str, error: str = "") -> tuple[dict, bool]:
    """Đổi mã Google trả về lấy quyền truy cập lâu dài. Mỗi lượt đăng nhập chỉ dùng được một lần.

    Trả về (kết nối, có phải lượt chọn thư mục không).
    """
    global _login
    if not is_login_state(state):
        raise CloudError(N_("Lượt đăng nhập này không còn hiệu lực. Hãy bấm đăng nhập lại."))
    with _lock:
        login, _login = _login, None
    if login is None or time.monotonic() - login["at"] > LOGIN_TTL:
        raise CloudError(N_("Lượt đăng nhập này không còn hiệu lực. Hãy bấm đăng nhập lại."))
    if (error or not code) and login["pick"]:
        raise nothing_picked()
    if error or not code:
        raise CloudError(N_("Bạn chưa cho phép ResearchBook dùng Google Drive nên chưa nối được."))
    with network("Google"), client() as http:
        data = _token(http, {"grant_type": "authorization_code", "code": code, "client_id": login["client_id"],
                             "client_secret": login["client_secret"], "code_verifier": login["verifier"],
                             "redirect_uri": login["redirect_uri"]})
        if SCOPE not in str(data.get("scope", "")).split() or not data.get("refresh_token"):
            raise CloudError(N_("Google chưa cấp quyền lưu file. Hãy đăng nhập lại và đồng ý với quyền Google Drive."))
        conn = {"kind": "gdrive", "client_id": login["client_id"], "client_secret": login["client_secret"],
                "refresh_token": data["refresh_token"], "account": "", "label": ""}
        _remember(conn["refresh_token"], data)
        user = GoogleDriveStore(conn)._call(http, "GET", f"{API}/about?fields=user(emailAddress,permissionId)").json()
    user = user.get("user") or {}
    conn["account"] = str(user.get("permissionId") or "")
    conn["label"] = str(user.get("emailAddress") or "Google Drive")
    if not conn["account"]:
        raise server_error(HOST, 502)
    return conn, login["pick"]


def nothing_picked() -> CloudError:
    return CloudError(N_("Bạn chưa chọn thư mục nào nên thư mục ResearchBook vẫn ở chỗ cũ."))


def _remember(refresh_token: str, data: dict) -> str:
    token = str(data.get("access_token") or "")
    with _lock:
        _tokens[refresh_token] = (token, time.monotonic() + int(data.get("expires_in") or 3600) - 120)
    return token


def _token(http: httpx.Client, body: dict) -> dict:
    resp = http.post(TOKEN_URL, data={k: v for k, v in body.items() if v})     # client không có secret: bỏ hẳn tham số
    if resp.status_code == 200:
        return resp.json()
    try:
        code, detail = str(resp.json().get("error")), str(resp.json().get("error_description"))
    except (ValueError, AttributeError):
        code = detail = ""
    if code == "invalid_request" and "client_secret" in detail:
        raise CloudError(N_("Google đòi Client secret cho client này. Hãy mở client đó trên Google Cloud, thêm một secret mới "
                            "rồi chép vào đây."), auth=True)
    if code == "invalid_client":
        raise CloudError(N_("Google không nhận Client ID hoặc Client secret này. Hãy chép lại cả hai."), auth=True)
    if code == "invalid_grant":
        raise CloudError(N_("Google Drive cần đăng nhập lại."), auth=True)
    raise server_error("Google", resp.status_code)


# ------------------------------------------------------------------ file

class GoogleDriveStore(Store):
    kind = "gdrive"

    def __init__(self, conn: dict):
        self.conn = conn
        # App chỉ thấy file do chính OAuth client đó tạo: đổi client cũng là đổi nơi lưu.
        app = hashlib.sha256(conn["client_id"].encode()).hexdigest()[:8]
        self.target = f"gdrive:{conn['account']}:{app}"

    def _access(self, http: httpx.Client, renew: bool = False) -> str:
        refresh = self.conn["refresh_token"]
        with _lock:
            token, until = _tokens.get(refresh, ("", 0.0))
        if token and not renew and time.monotonic() < until:
            return token
        return _remember(refresh, _token(http, {"grant_type": "refresh_token", "refresh_token": refresh,
                                                "client_id": self.conn["client_id"],
                                                "client_secret": self.conn.get("client_secret", "")}))

    def _call(self, http: httpx.Client, method: str, url: str, *, stream: bool = False, file: Path | None = None,
              headers: dict | None = None, **kwargs) -> httpx.Response:
        for renew in (False, True):
            auth = {**(headers or {}), "Authorization": f"Bearer {self._access(http, renew)}"}
            body = open(file, "rb") if file else None
            try:
                if body:
                    kwargs["content"] = body
                resp = http.send(http.build_request(method, url, headers=auth, **kwargs), stream=stream)
            finally:
                if body:
                    body.close()
            if resp.status_code < 300:
                return resp
            text = resp.read().decode("utf-8", "replace")
            resp.close()
            if resp.status_code != 401:
                break
        raise self._error(resp.status_code, text)

    @staticmethod
    def _error(status: int, text: str) -> CloudError:
        if status == 401:
            return CloudError(N_("Google Drive cần đăng nhập lại."), auth=True)
        if "storageQuotaExceeded" in text:
            return CloudError(N_("Kho lưu trữ đã đầy. Hãy dọn bớt hoặc nâng dung lượng rồi thử lại."))
        if "accessNotConfigured" in text or "SERVICE_DISABLED" in text:
            return CloudError(N_("Dự án Google của bạn chưa bật Google Drive API. Hãy bật rồi thử lại."), auth=True)
        if "ateLimitExceeded" in text:      # rateLimitExceeded, userRateLimitExceeded
            return server_error(HOST, 429)
        if status == 404:
            return missing_error()
        return server_error(HOST, status)

    def _folder(self, http: httpx.Client, name: str, parent: str) -> str:
        escaped = name.replace("\\", "\\\\").replace("'", "\\'")
        q = f"name = '{escaped}' and mimeType = '{FOLDER_MIME}' and '{parent}' in parents and trashed = false"
        found = self._call(http, "GET", f"{API}/files", params={"q": q, "fields": "files(id)", "pageSize": "1"}).json()
        if found.get("files"):
            return found["files"][0]["id"]
        return self._call(http, "POST", f"{API}/files?fields=id",
                          json={"name": name, "mimeType": FOLDER_MIME, "parents": [parent]}).json()["id"]

    def _root(self, http: httpx.Client) -> dict:
        """Thư mục ResearchBook (id, parents), ở bất cứ đâu trong Drive. Chưa có thì tạo ở Drive của tôi."""
        (mark, value), = ROOT_MARK.items()
        q = f"appProperties has {{ key='{mark}' and value='{value}' }} and trashed = false"
        found = self._call(http, "GET", f"{API}/files", params={"q": q, "fields": "files(id,parents)", "pageSize": "1",
                                                                "orderBy": "createdTime"}).json()
        if found.get("files"):
            return found["files"][0]
        folder = self._folder(http, ROOT, "root")       # mới tạo, hoặc có từ trước khi app biết đánh dấu
        return self._call(http, "PATCH", f"{self._url(folder)}?fields=id,parents", json={"appProperties": ROOT_MARK}).json()

    def folder_url(self) -> str:
        """Trang của thư mục ResearchBook trên Google Drive, mở đúng tài khoản đã nối."""
        with network(HOST), client() as http:
            folder = self._root(http)["id"]
        return f"https://drive.google.com/drive/folders/{quote(folder, safe='')}?" + urlencode({"authuser": self.conn["label"]})

    def move_into(self, picked: str) -> None:
        """Dời cả thư mục ResearchBook vào thư mục người dùng vừa chọn. File giữ nguyên id nên không phải tải lại."""
        with network(HOST), client() as http:
            target = self._call(http, "GET", self._url(picked), params={
                "fields": "id,mimeType,parents,driveId,capabilities(canAddChildren)", "supportsAllDrives": "true"}).json()
            if target.get("mimeType") != FOLDER_MIME:
                raise CloudError(N_("Mục bạn chọn không phải thư mục. Hãy chọn lại một thư mục."))
            if target.get("driveId"):
                raise CloudError(N_("Google không cho dời thư mục vào bộ nhớ dùng chung. Hãy chọn thư mục trong Drive của tôi."))
            if (target.get("capabilities") or {}).get("canAddChildren") is False:
                raise CloudError(N_("Bạn chỉ có quyền xem thư mục này. Hãy chọn thư mục mà bạn được thêm file."))
            root = self._root(http)
            here = root.get("parents") or ["root"]
            if target["id"] == root["id"] or target["id"] in here:
                return
            if root["id"] in (target.get("parents") or []):
                raise CloudError(N_("Thư mục này nằm trong thư mục ResearchBook. Hãy chọn một thư mục ở bên ngoài."))
            self._call(http, "PATCH", self._url(root["id"]), json={}, params={
                "addParents": target["id"], "removeParents": ",".join(here), "fields": "id"})

    def put(self, path: Path, folder: str, name: str) -> str:
        with network(HOST), client() as http:
            parent = self._root(http)["id"]
            if folder:
                parent = self._folder(http, folder, parent)
            start = self._call(http, "POST", f"{UPLOAD}?uploadType=resumable&fields=id,size,md5Checksum",
                               json={"name": name, "parents": [parent]},
                               headers={"X-Upload-Content-Length": str(path.stat().st_size)})
            session = start.headers.get("location", "")
            if not session.startswith("https://www.googleapis.com/"):
                raise server_error(HOST, 502)
            done = self._call(http, "PUT", session, file=path).json()
            if done.get("md5Checksum") != file_hash(path, "md5"):
                if done.get("id"):
                    self._call(http, "DELETE", self._url(done["id"]))
                raise incomplete_upload()
        return f"{done['id']}/{name}"      # id để đọc / xoá, tên để biết đuôi file

    @staticmethod
    def _url(key: str) -> str:
        return f"{API}/files/{quote(key.split('/', 1)[0], safe='')}"

    def get(self, key: str, dest: Path) -> None:
        with network(HOST), client() as http:
            resp = self._call(http, "GET", self._url(key) + "?alt=media", stream=True)
            try:
                save_response(resp, dest)
            finally:
                resp.close()

    def delete(self, key: str, *, forever: bool = False) -> None:
        with network(HOST), client() as http:
            try:
                if forever:
                    self._call(http, "DELETE", self._url(key))
                else:
                    self._call(http, "PATCH", self._url(key), json={"trashed": True})
            except CloudError as exc:
                if not exc.missing:
                    raise
