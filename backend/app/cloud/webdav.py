"""WebDAV: Nextcloud, ownCloud, Koofr, NAS Synology / QNAP... (tên đăng nhập + mật khẩu ứng dụng)."""

from __future__ import annotations

import re
from pathlib import Path
from urllib.parse import quote, urlsplit

import httpx

from ..i18n import N_, tr
from .base import (
    ROOT,
    CloudError,
    Store,
    clean_secret,
    clean_url,
    client,
    incomplete_upload,
    missing_error,
    network,
    save_response,
    server_error,
)

_LENGTH = re.compile(r"<(?:[\w.-]+:)?getcontentlength[^>]*>\s*(\d+)\s*<", re.IGNORECASE)


class WebDavStore(Store):
    kind = "webdav"

    def __init__(self, conn: dict):
        self.url = conn["url"]
        self.user = conn["user"]
        self.auth = httpx.BasicAuth(self.user, conn["password"])
        parts = urlsplit(self.url)
        self.host = parts.netloc
        self.target = f"webdav:{self.user}@{self.host}{parts.path}"

    @classmethod
    def connection(cls, kind: str, form: dict, old: dict | None) -> dict:
        url = clean_url(form.get("url", ""))
        user = clean_secret(form.get("user", ""), tr("tên đăng nhập"))
        # Mật khẩu cũ chỉ dùng lại cho đúng máy chủ và tài khoản đó, không gửi sang máy chủ khác.
        same = old and old.get("user") == user and urlsplit(old["url"]).netloc == urlsplit(url).netloc
        password = form.get("password") or (old["password"] if same else "")
        return {"kind": kind, "url": url, "user": user, "password": clean_secret(password, tr("mật khẩu")),
                "label": f"{user} · {urlsplit(url).hostname}"}

    def _send(self, http: httpx.Client, method: str, key: str, *, stream: bool = False, ok: tuple[int, ...] = (),
              **kwargs) -> httpx.Response:
        url = self.url + "/" + "/".join(quote(p, safe="-_.~") for p in key.split("/"))
        resp = http.send(http.build_request(method, url, **kwargs), auth=self.auth, stream=stream)
        if resp.status_code < 300 or resp.status_code in ok:
            return resp
        resp.close()
        if resp.status_code == 401:
            raise CloudError(N_("Tên đăng nhập hoặc mật khẩu chưa đúng. Tài khoản bật xác minh hai bước thì phải dùng "
                                "mật khẩu ứng dụng."), auth=True)
        if resp.status_code == 403:
            raise CloudError(N_("Tài khoản này không có quyền ghi vào {host}."), host=self.host, auth=True)
        if resp.status_code == 507:
            raise CloudError(N_("Kho lưu trữ đã đầy. Hãy dọn bớt hoặc nâng dung lượng rồi thử lại."))
        if resp.status_code in (404, 409, 410):
            raise missing_error()
        if resp.status_code < 400 or resp.status_code in (405, 501):
            raise CloudError(N_("Địa chỉ này không phải WebDAV. Hãy chép đúng địa chỉ WebDAV trong phần cài đặt của dịch vụ."))
        raise server_error(self.host, resp.status_code)

    def _size(self, http: httpx.Client, key: str) -> int:
        resp = self._send(http, "PROPFIND", key, headers={"Depth": "0"})
        if m := _LENGTH.search(resp.text):
            return int(m.group(1))
        # Máy chủ không báo dung lượng: đếm bằng cách đọc lại.
        resp = self._send(http, "GET", key, stream=True)
        try:
            return sum(len(b) for b in resp.iter_raw())
        finally:
            resp.close()

    def put(self, path: Path, folder: str, name: str) -> str:
        with network(self.host), client() as http:
            parent = ""
            for part in (ROOT, folder):
                if part:
                    parent = f"{parent}/{part}".lstrip("/")
                    try:
                        self._send(http, "MKCOL", parent + "/", ok=(405,))   # 405: thư mục đã có
                    except CloudError as exc:
                        if exc.missing:
                            raise CloudError(N_("Địa chỉ này không phải WebDAV. Hãy chép đúng địa chỉ WebDAV trong phần "
                                                "cài đặt của dịch vụ.")) from exc
                        raise
            key = f"{parent}/{name}"
            with open(path, "rb") as f:
                self._send(http, "PUT", key, content=f)
            if self._size(http, key) != path.stat().st_size:
                raise incomplete_upload()
        return key

    def get(self, key: str, dest: Path) -> None:
        with network(self.host), client() as http:
            resp = self._send(http, "GET", key, stream=True)
            try:
                save_response(resp, dest)
            finally:
                resp.close()

    def delete(self, key: str, *, forever: bool = False) -> None:
        with network(self.host), client() as http:
            try:
                self._send(http, "DELETE", key)
            except CloudError as exc:
                if not exc.missing:
                    raise
