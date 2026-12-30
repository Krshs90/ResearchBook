"""Lưu tài liệu trên đám mây của người dùng (app/cloud): máy chủ S3 / WebDAV / Google Drive giả, không gọi mạng thật."""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import time
from datetime import datetime, timezone
from urllib.parse import parse_qs, unquote, urlsplit

import httpx
import pytest
from conftest import FIXTURES, wait_for_source

from app.cloud import base, config, folder, gdrive, s3, sync
from app.config import settings
from app.db import connect, migrate
from app.remote_gate import host_only
from app.services import backup, ingestion, report

PDF = (FIXTURES / "sample.pdf").read_bytes()
ACCOUNT = "0123456789abcdef0123456789abcdef"
R2 = {"endpoint": f"https://{ACCOUNT}.r2.cloudflarestorage.com/tai-lieu", "key_id": "KEYID-1234567890",
      "secret": "bi/mat+cua=toi 123"}
GOOGLE = {"client_id": "123-abc.apps.googleusercontent.com", "client_secret": "GOCSPX-bi-mat"}


# ------------------------------------------------------------------ máy chủ giả

def _download(data: bytes) -> httpx.Response:
    return httpx.Response(200, headers={"content-length": str(len(data))}, stream=httpx.ByteStream(data))


class Fake:
    def __init__(self):
        self.files: dict[str, bytes] = {}
        self.down = False            # mất mạng
        self.calls: list[tuple[str, str]] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if self.down:
            raise httpx.ConnectError("mất mạng", request=request)
        self.calls.append((request.method, unquote(request.url.path)))
        return self.handle(request, request.read())


class FakeS3(Fake):
    region = "auto"
    secret = R2["secret"]
    truncate = False
    can_delete = True

    def handle(self, request, body):
        raw = request.url.raw_path.decode()
        when = datetime.strptime(request.headers["x-amz-date"], "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
        asked = re.search(r"/(\d{8})/([^/]+)/s3/", request.headers["authorization"]).group(2)
        if asked != self.region:
            return httpx.Response(400, text=f"<Error><Code>AuthorizationHeaderMalformed</Code><Region>{self.region}</Region></Error>")
        want = s3.sign(request.method, request.headers["host"], raw, {}, hashlib.sha256(body).hexdigest(),
                       key_id=R2["key_id"], secret=self.secret, region=self.region, now=when)
        if want["Authorization"] != request.headers["authorization"]:
            return httpx.Response(403, text="<Error><Code>SignatureDoesNotMatch</Code></Error>")
        _, bucket, key = request.url.path.split("/", 2)
        if bucket != "tai-lieu":
            return httpx.Response(404, text="<Error><Code>NoSuchBucket</Code></Error>")
        if request.method == "PUT":
            self.files[key] = body[:-1] if self.truncate else body
            return httpx.Response(200)
        if request.method == "DELETE":
            if not self.can_delete:
                return httpx.Response(403, text="<Error><Code>AccessDenied</Code></Error>")
            self.files.pop(key, None)
            return httpx.Response(204)
        if key not in self.files:
            return httpx.Response(404, text="<Error><Code>NoSuchKey</Code></Error>")
        if request.method == "HEAD":
            return httpx.Response(200, headers={"content-length": str(len(self.files[key]))})
        return _download(self.files[key])


class FakeDav(Fake):
    def __init__(self):
        super().__init__()
        self.dirs = {"/dav"}

    def handle(self, request, body):
        if request.headers.get("authorization") != httpx.BasicAuth("an", "mật khẩu $#")._auth_header:
            return httpx.Response(401)
        path = request.url.path.rstrip("/")
        parent = path.rsplit("/", 1)[0]
        if request.method == "MKCOL":
            if path in self.dirs:
                return httpx.Response(405)
            if parent not in self.dirs:
                return httpx.Response(409)
            self.dirs.add(path)
            return httpx.Response(201)
        if request.method == "PUT":
            if parent not in self.dirs:
                return httpx.Response(409)
            self.files[path] = body
            return httpx.Response(201)
        if path not in self.files:
            return httpx.Response(404)
        if request.method == "PROPFIND":
            return httpx.Response(207, text=f"<d:multistatus xmlns:d='DAV:'><d:getcontentlength>{len(self.files[path])}"
                                            "</d:getcontentlength></d:multistatus>")
        if request.method == "DELETE":
            del self.files[path]
            return httpx.Response(204)
        return _download(self.files[path])


class FakeDrive(Fake):
    def __init__(self):
        super().__init__()
        self.items: dict[str, dict] = {}
        self.uploads: dict[str, dict] = {}
        self.access = "access-1"
        self.revoked = False
        self.secret: str | None = GOOGLE["client_secret"]
        self.scope = gdrive.SCOPE
        self.verifier = ""

    def handle(self, request, body):
        url = str(request.url)
        if url == gdrive.TOKEN_URL:
            form = {k: v[0] for k, v in parse_qs(body.decode(), keep_blank_values=True).items()}
            if self.secret != form.get("client_secret"):
                missing = "client_secret" not in form
                return httpx.Response(400, json={"error": "invalid_request" if missing else "invalid_client",
                                                 "error_description": "client_secret is missing." if missing else ""})
            if self.revoked:
                return httpx.Response(400, json={"error": "invalid_grant"})
            if form["grant_type"] == "authorization_code":
                self.verifier = form["code_verifier"]
                assert form["code"] == "ma-dang-nhap" and form["redirect_uri"] == "http://127.0.0.1:8000"
                return httpx.Response(200, json={"access_token": self.access, "refresh_token": "refresh-token-1",
                                                 "expires_in": 3600, "scope": self.scope})
            assert form["refresh_token"] == "refresh-token-1"
            return httpx.Response(200, json={"access_token": self.access, "expires_in": 3600})
        if request.headers.get("authorization") != f"Bearer {self.access}":
            return httpx.Response(401)
        path = request.url.path
        if path == "/drive/v3/about":
            return httpx.Response(200, json={"user": {"emailAddress": "an@example.com", "permissionId": "9988"}})
        if path == "/drive/v3/files" and request.method == "GET":
            if "appProperties" in request.url.params["q"]:
                assert "key='researchbook' and value='root'" in request.url.params["q"]
                return httpx.Response(200, json={"files": [{"id": i, "parents": f["parents"]} for i, f in self.items.items()
                                                           if f.get("appProperties") == gdrive.ROOT_MARK and not f.get("trashed")]})
            name, parent = re.search(r"name = '(.*)' and mimeType.* and '([^']+)' in parents", request.url.params["q"]).groups()
            name = name.replace("\\'", "'")
            return httpx.Response(200, json={"files": [{"id": i} for i, f in self.items.items()
                                                       if f["name"] == name and f["parents"] == [parent] and not f.get("trashed")]})
        if path == "/drive/v3/files":
            return httpx.Response(200, json={"id": self.add(json.loads(body))})
        if path == "/upload/drive/v3/files" and request.method == "POST":
            session = f"u{len(self.uploads)}"
            self.uploads[session] = json.loads(body)
            return httpx.Response(200, headers={"location": f"https://www.googleapis.com/upload/drive/v3/files?upload_id={session}"})
        if path == "/upload/drive/v3/files":
            fid = self.add(self.uploads[request.url.params["upload_id"]], body)
            return httpx.Response(200, json={"id": fid, "size": str(len(body)), "md5Checksum": hashlib.md5(body).hexdigest()})
        item = self.items.get(path.rsplit("/", 1)[1])
        if item is None:
            return httpx.Response(404)
        if request.method == "PATCH":
            item.update(json.loads(body))
            if "addParents" in request.url.params:       # Google đòi bỏ đúng thư mục cha cũ trong cùng yêu cầu
                if request.url.params["removeParents"] != ",".join(item["parents"]):
                    return httpx.Response(403, json={"error": {"message": "cannotAddParent"}})
                item["parents"] = [request.url.params["addParents"]]
            return httpx.Response(200, json={"id": path.rsplit("/", 1)[1], "parents": item["parents"]})
        if request.method == "DELETE":
            del self.items[path.rsplit("/", 1)[1]]
            return httpx.Response(204)
        if request.url.params.get("alt") != "media":
            return httpx.Response(200, json={"id": path.rsplit("/", 1)[1], **{k: v for k, v in item.items() if k != "data"}})
        return _download(item["data"])

    def add(self, meta, data=None):
        fid = f"id{len(self.items)}_{len(self.calls)}"
        self.items[fid] = {**meta, "data": data}
        return fid


@pytest.fixture(autouse=True)
def clean(client, monkeypatch):
    monkeypatch.setattr(sync, "QUICK_RETRIES", (0,))
    monkeypatch.setattr(gdrive, "_tokens", {})
    config.path().unlink(missing_ok=True)
    yield
    _idle()
    config.path().unlink(missing_ok=True)
    sync.clear_error()
    conn = connect()
    with conn:
        conn.execute("UPDATE sources SET cloud_target = NULL, cloud_key = NULL")
        conn.execute("DELETE FROM cloud_deletes")
    conn.close()


def _serve(monkeypatch, fake: Fake) -> Fake:
    monkeypatch.setattr(base, "TRANSPORT", httpx.MockTransport(fake))
    return fake


def _idle(timeout: float = 15) -> None:
    end = time.time() + timeout
    while time.time() < end:
        with sync._lock:
            if sync._thread is None:
                return
        time.sleep(0.01)
    raise AssertionError("chuyển file chưa xong")


def _upload(client, nb: str, name: str = "Hợp đồng thuê #1.pdf") -> dict:
    r = client.post(f"/api/notebooks/{nb}/sources/upload", files=[("files", (name, PDF, "application/pdf"))])
    assert r.status_code == 201, r.text
    src = wait_for_source(client, r.json()["created"][0]["id"])
    _idle()
    return client.get(f"/api/sources/{src['id']}").json()


def _local(nb: str) -> list:
    d = settings.uploads_dir / nb
    return [p for p in d.iterdir() if p.is_file()] if d.is_dir() else []


def _connect(client, kind="r2", body=R2) -> dict:
    r = client.put(f"/api/storage/cloud/{kind}", json=body)
    assert r.status_code == 200, r.text
    _idle()
    return client.get("/api/storage/cloud").json()


# ------------------------------------------------------------------ chữ ký, địa chỉ, tên

def test_s3_signature_matches_the_aws_example():
    signed = s3.sign("GET", "examplebucket.s3.amazonaws.com", "/test.txt", {"Range": "bytes=0-9"}, s3.EMPTY_SHA,
                     key_id="AKIAIOSFODNN7EXAMPLE", secret="wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY", region="us-east-1",
                     now=datetime(2013, 5, 24, tzinfo=timezone.utc))
    assert signed["Authorization"].endswith("Signature=f0e8bdb87c964420e857bd35b5d6ed310bd44f0170aba48dd91039c6036bdb41")


@pytest.mark.parametrize("raw, ok", [
    ("https://s3.example.com/", "https://s3.example.com"), ("s3.example.com", "https://s3.example.com"),
    ("http://192.168.1.5:9000", "http://192.168.1.5:9000"), ("http://nas.local/dav/", "http://nas.local/dav"),
    ("http://s3.example.com", None), ("https://a:b@s3.example.com", None), ("ftp://x.example.com", None), ("", None),
    ("https://s3.example.com:abc", None),
])
def test_server_address_needs_https_outside_the_home_network(raw, ok):
    if ok:
        assert base.clean_url(raw) == ok
    else:
        with pytest.raises(base.CloudError):
            base.clean_url(raw)


def test_file_names_are_safe_everywhere_and_never_collide():
    assert base.place("Luận văn: phần 1/2", "a" * 32, "Bản <nháp>?.PDF", "b" * 32, ".pdf") == (
        "Luận văn phần 1 2 (aaaaaaaa)", "Bản nháp (bbbbbbbb).pdf")
    assert base.place("..", "a" * 32, "con.pdf", "b" * 32, ".pdf") == ("Notebook (aaaaaaaa)", "_con (bbbbbbbb).pdf")


# ------------------------------------------------------------------ mặc định và chuyển lên

def test_default_is_on_this_device(client, notebook):
    st = client.get("/api/storage/cloud").json()
    assert (st["mode"], st["provider"], st["connections"]) == ("device", None, [])
    src = _upload(client, notebook["id"])
    assert src["has_file"] and not src["in_cloud"] and len(_local(notebook["id"])) == 1


def test_files_move_to_r2_and_every_feature_still_works(client, notebook, monkeypatch):
    fake = _serve(monkeypatch, FakeS3())
    old = _upload(client, notebook["id"], "Có từ trước.pdf")
    st = _connect(client)
    assert st["mode"] == "cloud" and st["provider"] == "r2" and st["connections"][0]["label"] == "tai-lieu"
    assert st["connections"][0]["files"]["count"] == 1 and st["on_device"]["count"] == 0
    assert not any("researchbook-test" in k for k in fake.files)     # file thử kết nối đã được xoá

    new = _upload(client, notebook["id"])
    assert new["status"] == "ready" and new["in_cloud"] and not new["has_file"] and new["chunk_count"] > 0
    assert client.get(f"/api/sources/{old['id']}").json()["in_cloud"] is True
    assert _local(notebook["id"]) == []
    assert sorted(fake.files) == sorted([f"ResearchBook/Test ({notebook['id'][:8]})/Có từ trước ({old['id'][:8]}).pdf",
                                         f"ResearchBook/Test ({notebook['id'][:8]})/Hợp đồng thuê #1 ({new['id'][:8]}).pdf"])
    assert set(fake.files.values()) == {PDF}

    # Dọn dẹp không thấy gì để dọn và không đụng tới đám mây.
    info = client.get("/api/storage").json()
    assert next(c for c in info["cleanup"] if c["key"] == "originals")["count"] == 0
    client.post("/api/storage/cleanup", json={"keys": ["originals", "temp"]})
    assert len(fake.files) == 2 and client.get(f"/api/sources/{new['id']}").json()["in_cloud"]

    # "Xử lý lại" đọc lại file thật từ đám mây rồi bỏ bản tải tạm.
    before = client.get(f"/api/sources/{new['id']}/content").json()["text"]
    conn = connect()
    with conn:
        conn.execute("UPDATE source_contents SET text = 'chữ cũ bị sai' WHERE source_id = ?", (new["id"],))
    conn.close()
    assert client.post(f"/api/sources/{new['id']}/reprocess").status_code == 200
    again = wait_for_source(client, new["id"])
    assert again["status"] == "ready" and client.get(f"/api/sources/{new['id']}/content").json()["text"] == before
    assert _local(notebook["id"]) == []

    # Xoá nguồn thì file của nó trên đám mây cũng được xoá, file khác giữ nguyên.
    client.delete(f"/api/sources/{new['id']}")
    _idle()
    assert [k for k in fake.files if "Hợp đồng" in k] == [] and len(fake.files) == 1


def test_deleting_a_notebook_deletes_its_cloud_files_even_after_going_offline(client, monkeypatch):
    fake = _serve(monkeypatch, FakeS3())
    _connect(client)
    nb = client.post("/api/notebooks", json={"title": "Xoá"}).json()["id"]
    _upload(client, nb)
    assert len(fake.files) == 1
    fake.down = True
    assert client.delete(f"/api/notebooks/{nb}").status_code == 204
    _idle()
    assert len(fake.files) == 1
    fake.down = False
    client.post("/api/storage/cloud/retry")
    _idle()
    assert fake.files == {}


# ------------------------------------------------------------------ không bao giờ mất file

def test_offline_upload_keeps_the_file_and_continues_later(client, notebook, monkeypatch):
    fake = _serve(monkeypatch, FakeS3())
    _connect(client)
    fake.down = True
    src = _upload(client, notebook["id"])
    assert src["status"] == "ready" and src["has_file"] and not src["in_cloud"]
    st = client.get("/api/storage/cloud").json()
    assert "Không kết nối được" in st["sync"]["error"] and st["on_device"]["count"] == 1 and not st["sync"]["needs_login"]
    en = client.get("/api/storage/cloud", headers={"X-RB-Lang": "en"}).json()["sync"]["error"]
    assert "Không" not in en and "r2.cloudflarestorage.com" in en
    assert sync._timer is not None
    # Dọn dẹp lúc này không được bỏ file đang chờ chuyển.
    client.post("/api/storage/cleanup", json={"keys": ["originals"]})
    assert len(_local(notebook["id"])) == 1
    fake.down = False
    client.post("/api/storage/cloud/retry")
    _idle()
    assert client.get(f"/api/sources/{src['id']}").json()["in_cloud"] and _local(notebook["id"]) == []
    assert client.get("/api/storage/cloud").json()["sync"]["error"] is None


def test_damaged_upload_never_replaces_the_local_file(client, notebook, monkeypatch):
    fake = _serve(monkeypatch, FakeS3())
    _connect(client)
    fake.truncate = True
    src = _upload(client, notebook["id"])
    assert src["has_file"] and not src["in_cloud"] and _local(notebook["id"])[0].read_bytes() == PDF


def test_source_deleted_during_upload_leaves_nothing_behind(client, notebook, monkeypatch):
    fake = _serve(monkeypatch, FakeS3())
    _connect(client)
    real = s3.S3Store.put

    def put(self, path, folder_, name):
        key = real(self, path, folder_, name)
        conn = connect()
        with conn:
            conn.execute("DELETE FROM sources WHERE notebook_id = ?", (notebook["id"],))
        conn.close()
        return key

    monkeypatch.setattr(s3.S3Store, "put", put)
    client.post(f"/api/notebooks/{notebook['id']}/sources/upload", files=[("files", ("a.pdf", PDF, "application/pdf"))])
    end = time.time() + 15
    while time.time() < end and not any(m == "DELETE" and "/a (" in p for m, p in fake.calls):
        time.sleep(0.02)
    _idle()
    assert fake.files == {}


def test_reprocess_uses_saved_text_when_the_cloud_is_unreachable(client, notebook, monkeypatch):
    fake = _serve(monkeypatch, FakeS3())
    _connect(client)
    src = _upload(client, notebook["id"])
    fake.down = True
    client.post(f"/api/sources/{src['id']}/reprocess")
    again = wait_for_source(client, src["id"])
    assert again["status"] == "ready" and again["chunk_count"] == src["chunk_count"] and again["in_cloud"]


# ------------------------------------------------------------------ đưa về máy, ngắt kết nối

def test_bring_files_back_to_this_device(client, notebook, monkeypatch):
    fake = _serve(monkeypatch, FakeS3())
    _connect(client)
    src = _upload(client, notebook["id"])
    assert client.post("/api/storage/cloud/bring-back").status_code == 409   # đang chọn đám mây
    st = client.put("/api/storage/cloud/choice", json={"provider": None}).json()
    assert st["mode"] == "device" and st["connections"][0]["files"]["count"] == 1   # đổi nơi lưu không tự tải gì về
    client.post("/api/storage/cloud/bring-back")
    _idle()
    src = client.get(f"/api/sources/{src['id']}").json()
    assert src["has_file"] and not src["in_cloud"] and _local(notebook["id"])[0].read_bytes() == PDF
    assert _local(notebook["id"])[0].name == f"{src['id']}.pdf" and fake.files == {}


def test_file_edited_in_the_cloud_is_read_again_and_brought_back(client, notebook, tmp_path):
    _connect(client, "folder", {"path": str(tmp_path)})
    r = client.post(f"/api/notebooks/{notebook['id']}/sources/upload",
                    files=[("files", ("ghi.txt", "Bản đầu tiên của ghi chép.".encode(), "text/plain"))])
    src = wait_for_source(client, r.json()["created"][0]["id"])
    _idle()
    edited = "Bản đã sửa trên đám mây, dài hơn bản đầu tiên.".encode()
    next(p for p in tmp_path.rglob("*.txt")).write_bytes(edited)
    client.post(f"/api/sources/{src['id']}/reprocess")
    wait_for_source(client, src["id"])
    assert "đã sửa" in client.get(f"/api/sources/{src['id']}/content").json()["text"]
    client.put("/api/storage/cloud/choice", json={"provider": None})
    client.post("/api/storage/cloud/bring-back")
    _idle()
    src = client.get(f"/api/sources/{src['id']}").json()
    assert src["has_file"] and src["size_bytes"] == len(edited) and _local(notebook["id"])[0].read_bytes() == edited


def test_bring_back_reports_files_removed_by_the_user(client, notebook, monkeypatch):
    fake = _serve(monkeypatch, FakeS3())
    _connect(client)
    kept, gone = _upload(client, notebook["id"], "con.pdf"), _upload(client, notebook["id"], "mat.pdf")
    del fake.files[next(k for k in fake.files if "mat (" in k)]
    client.put("/api/storage/cloud/choice", json={"provider": None})
    client.post("/api/storage/cloud/bring-back")
    _idle()
    assert client.get(f"/api/sources/{kept['id']}").json()["has_file"]
    st = client.get("/api/storage/cloud").json()
    assert "1 file" in st["sync"]["error"] and not st["sync"]["needs_login"] and sync._timer is None
    assert client.get(f"/api/sources/{gone['id']}").json()["status"] == "ready"


def test_disconnect_keeps_cloud_files_and_reconnect_finds_them(client, notebook, monkeypatch):
    fake = _serve(monkeypatch, FakeS3())
    _connect(client)
    src = _upload(client, notebook["id"])
    st = client.delete("/api/storage/cloud/r2").json()
    assert st["mode"] == "device" and st["connections"] == [] and st["unreachable"]["count"] == 1
    assert len(fake.files) == 1 and R2["secret"] not in config.path().read_text(encoding="utf-8")
    client.delete(f"/api/sources/{src['id']}")      # đang ngắt kết nối: để dành, nối lại mới xoá
    _idle()
    assert len(fake.files) == 1
    _connect(client)
    assert fake.files == {}


# ------------------------------------------------------------------ kiểm tra lúc nối

@pytest.mark.parametrize("change, message", [
    ({"secret": "sai-khoa-roi"}, "Khoá chưa đúng"),
    ({"bucket": "khong-co"}, "khong-co"),
    ({"endpoint": "https://pub-123.r2.dev"}, "địa chỉ S3 của R2"),
    ({"endpoint": ACCOUNT}, "bucket"),
    ({"key_id": ""}, "Access Key ID"),
])
def test_wrong_details_are_explained_and_not_saved(client, monkeypatch, change, message):
    _serve(monkeypatch, FakeS3())
    r = client.put("/api/storage/cloud/r2", json={**R2, **change})
    assert r.status_code == 422 and message in r.json()["detail"]
    assert client.get("/api/storage/cloud").json()["mode"] == "device" and not config.path().exists()


def test_key_without_delete_permission_is_refused(client, monkeypatch):
    fake = _serve(monkeypatch, FakeS3())
    fake.can_delete = False
    assert client.put("/api/storage/cloud/r2", json=R2).status_code == 422
    assert not config.path().exists()


def test_s3_finds_the_region_by_itself(client, notebook, monkeypatch):
    fake = _serve(monkeypatch, FakeS3())
    fake.region = "ap-southeast-1"
    _connect(client, "s3", {"endpoint": "https://s3.amazonaws.com", "bucket": "tai-lieu", "key_id": R2["key_id"],
                            "secret": R2["secret"]})
    assert config.load()["connections"]["s3"]["region"] == "ap-southeast-1"
    assert _upload(client, notebook["id"])["in_cloud"]


def test_secrets_stay_on_the_server(client, notebook, monkeypatch, tmp_path):
    _serve(monkeypatch, FakeS3())
    st = _connect(client)
    assert R2["secret"] not in json.dumps(st)
    # Sửa mà để trống khoá thì giữ khoá cũ, nhưng không dùng khoá cũ cho Access Key ID khác.
    assert client.put("/api/storage/cloud/r2", json={**R2, "secret": ""}).status_code == 200
    assert client.put("/api/storage/cloud/r2", json={**R2, "secret": "", "key_id": "KEY-KHAC-123"}).status_code == 422
    assert R2["secret"] in report._secret_values() and "tai-lieu" not in report.redact("bucket tai-lieu lỗi")
    _upload(client, notebook["id"])
    conn = connect()
    try:
        out = backup.export_notebook(conn, notebook["id"], tmp_path / "nb.zip")
    finally:
        conn.close()
    import zipfile

    with zipfile.ZipFile(out) as z:
        text = z.read("notebook.json").decode()
    assert "tai-lieu" not in text and "cloud_" not in text
    new = backup.import_notebook(out)
    _idle()
    assert client.get(f"/api/notebooks/{new}/sources").json()[0]["status"] == "ready"
    client.delete(f"/api/notebooks/{new}")


def test_phone_cannot_see_or_change_cloud_settings():
    assert host_only("/api/storage/cloud", "GET") and host_only("/api/storage/cloud/r2", "PUT")
    assert host_only("/api/storage/cloud/google/callback", "GET") and not host_only("/api/storage", "GET")


# ------------------------------------------------------------------ WebDAV, thư mục đồng bộ

def test_webdav_round_trip(client, notebook, monkeypatch):
    fake = _serve(monkeypatch, FakeDav())
    body = {"url": "https://cloud.example.com/dav/", "user": "an", "password": "mật khẩu $#"}
    assert "mật khẩu ứng dụng" in client.put("/api/storage/cloud/webdav", json={**body, "password": "sai"}).json()["detail"]
    assert "WebDAV" in client.put("/api/storage/cloud/webdav", json={**body, "url": "https://cloud.example.com/x"}).json()["detail"]
    _connect(client, "webdav", body)
    # Mật khẩu cũ không được gửi sang máy chủ khác.
    assert client.put("/api/storage/cloud/webdav", json={**body, "url": "https://evil.example.com/dav", "password": ""}).status_code == 422
    src = _upload(client, notebook["id"])
    assert src["in_cloud"] and list(fake.files.values()) == [PDF]
    client.delete(f"/api/sources/{src['id']}")
    _idle()
    assert fake.files == {}


def test_synced_folder_round_trip(client, notebook, tmp_path):
    assert client.put("/api/storage/cloud/folder", json={"path": "OneDrive"}).status_code == 422
    assert client.put("/api/storage/cloud/folder", json={"path": str(tmp_path / "khong-co")}).status_code == 422
    assert client.put("/api/storage/cloud/folder", json={"path": str(settings.uploads_dir)}).status_code == 422
    _connect(client, "folder", {"path": str(tmp_path)})
    src = _upload(client, notebook["id"])
    files = [p for p in tmp_path.rglob("*") if p.is_file()]
    assert src["in_cloud"] and len(files) == 1 and files[0].read_bytes() == PDF
    client.delete(f"/api/sources/{src['id']}")
    _idle()
    assert [p.name for p in tmp_path.rglob("*")] == ["ResearchBook"]


def test_synced_folder_never_leaves_its_own_directory(tmp_path):
    outside = tmp_path / "rieng.txt"
    outside.write_text("x")
    store = folder.FolderStore({"path": str(tmp_path)})
    for key in ("rieng.txt", "ResearchBook/../rieng.txt", str(outside)):
        with pytest.raises(base.CloudError):
            store.delete(key)
    assert outside.exists()


# ------------------------------------------------------------------ Google Drive


def _google_login(client, fake, body=None, **params):
    r = client.post("/api/storage/cloud/google/login", json=GOOGLE if body is None else body)
    assert r.status_code == 200, r.text
    asked = {k: v[0] for k, v in parse_qs(urlsplit(r.json()["url"]).query).items()}
    back = client.get("/api/storage/cloud/google/callback", params={"state": asked["state"], "code": "ma-dang-nhap", **params},
                      follow_redirects=False)
    _idle()
    return asked, back


def test_google_drive_round_trip(client, notebook, monkeypatch):
    fake = _serve(monkeypatch, FakeDrive())
    asked, back = _google_login(client, fake)
    assert asked["scope"] == gdrive.SCOPE and asked["redirect_uri"] == "http://127.0.0.1:8000"
    assert back.status_code == 303 and back.headers["location"] == "/settings?tab=storage&cloud=connected"
    challenge = hashlib.sha256(fake.verifier.encode()).digest()
    import base64

    assert asked["code_challenge"] == base64.urlsafe_b64encode(challenge).rstrip(b"=").decode()
    st = client.get("/api/storage/cloud").json()
    assert st["provider"] == "gdrive" and st["connections"][0]["label"] == "an@example.com"
    assert "refresh-token" not in json.dumps(st) and GOOGLE["client_secret"] not in json.dumps(st)

    client.patch(f"/api/notebooks/{notebook['id']}", json={"title": "Bà Triệu's"})
    a, b = _upload(client, notebook["id"], "a.pdf"), _upload(client, notebook["id"], "b.pdf")
    files = [f for f in fake.items.values() if f["data"] is not None]
    folders = [f["name"] for f in fake.items.values() if f["data"] is None]
    assert a["in_cloud"] and b["in_cloud"] and [f["data"] for f in files] == [PDF, PDF]
    assert folders == ["ResearchBook", f"Bà Triệu's ({notebook['id'][:8]})"]      # dùng lại thư mục, không tạo trùng

    fake.access = "access-2"            # mã truy cập hết hạn: tự xin mã mới
    client.delete(f"/api/sources/{a['id']}")
    _idle()
    assert [f.get("trashed", False) for f in files] == [True, False]             # vào thùng rác, còn khôi phục được

    fake.revoked, fake.access = True, "access-3"
    c = _upload(client, notebook["id"], "c.pdf")
    st = client.get("/api/storage/cloud").json()
    assert c["has_file"] and st["sync"]["needs_login"] and "đăng nhập lại" in st["sync"]["error"]
    fake.revoked = False
    _google_login(client, fake)
    assert client.get(f"/api/sources/{c['id']}").json()["in_cloud"]


def _pick(client, fake, **params):
    r = client.post("/api/storage/cloud/google/folder")
    assert r.status_code == 200, r.text
    asked = {k: v[0] for k, v in parse_qs(urlsplit(r.json()["url"]).query).items()}
    back = client.get("/api/storage/cloud/google/callback", params={"state": asked["state"], "code": "ma-dang-nhap", **params},
                      follow_redirects=False)
    _idle()
    return asked, back.headers["location"], client.get("/api/storage/cloud").json()["sync"]["error"]


def test_google_drive_folder_can_be_chosen(client, notebook, monkeypatch):
    fake = _serve(monkeypatch, FakeDrive())
    assert client.post("/api/storage/cloud/google/folder").status_code == 409        # chưa nối
    _google_login(client, fake)
    a = _upload(client, notebook["id"], "a.pdf")
    root = next(f for f in fake.items.values() if f["name"] == "ResearchBook")
    mine = fake.add({"name": "Tài liệu học", "mimeType": gdrive.FOLDER_MIME, "parents": ["root"]})

    asked, where, error = _pick(client, fake, picked_file_ids=mine)
    assert asked["trigger_onepick"] == asked["allow_folder_selection"] == "true" and asked["scope"] == gdrive.SCOPE
    assert asked["login_hint"] == "an@example.com" and asked["mimetypes"] == gdrive.FOLDER_MIME
    assert where.endswith("cloud=moved") and error is None and root["parents"] == [mine]
    assert _pick(client, fake, picked_file_ids=mine)[1].endswith("cloud=moved")      # chọn lại đúng chỗ cũ: không sao

    root["name"] = "Sổ tay"                              # người dùng tự đổi tên trong Drive: vẫn tìm thấy
    b = _upload(client, notebook["id"], "b.pdf")
    assert b["in_cloud"] and sum(f["data"] is None for f in fake.items.values()) == 3
    r = client.get("/api/storage/cloud/google/folder", follow_redirects=False)
    root_id = next(i for i, f in fake.items.items() if f is root)
    assert r.headers["location"] == f"https://drive.google.com/drive/folders/{root_id}?authuser=an%40example.com"


def test_google_drive_refuses_unsuitable_folders(client, notebook, monkeypatch):
    fake = _serve(monkeypatch, FakeDrive())
    _google_login(client, fake)
    _upload(client, notebook["id"])
    root_id, root = next((i, f) for i, f in fake.items.items() if f["name"] == "ResearchBook")
    folder_meta = {"name": "x", "mimeType": gdrive.FOLDER_MIME, "parents": ["root"]}
    inside = next(i for i, f in fake.items.items() if f["parents"] == [root_id])
    for picked, message in (
        (fake.add({**folder_meta, "mimeType": "application/pdf"}), "không phải thư mục"),
        (fake.add({**folder_meta, "driveId": "d1"}), "dùng chung"),
        (fake.add({**folder_meta, "capabilities": {"canAddChildren": False}}), "chỉ có quyền xem"),
        (inside, "nằm trong"),
        ("", "chưa chọn thư mục"),
    ):
        _, where, error = _pick(client, fake, picked_file_ids=picked)
        assert where.endswith("cloud=failed") and message in error and root["parents"] == ["root"]
    assert "chưa chọn thư mục" in _pick(client, fake, error="access_denied")[2]
    saved = config.load()
    config.connect("gdrive", {**saved["connections"]["gdrive"], "account": "khac"})
    assert "tài khoản Google khác" in _pick(client, fake, picked_file_ids=fake.add(folder_meta))[2]
    assert root["parents"] == ["root"]


def test_google_drive_folder_from_an_older_version_is_reused(client, notebook, monkeypatch):
    fake = _serve(monkeypatch, FakeDrive())
    old = fake.add({"name": "ResearchBook", "mimeType": gdrive.FOLDER_MIME, "parents": ["root"]})
    _google_login(client, fake)
    _upload(client, notebook["id"])
    assert [i for i, f in fake.items.items() if f["name"] == "ResearchBook"] == [old]
    assert fake.items[old]["appProperties"] == gdrive.ROOT_MARK


def test_google_login_is_single_use_and_needs_the_right_state(client, monkeypatch):
    fake = _serve(monkeypatch, FakeDrive())
    assert client.post("/api/storage/cloud/google/login", json={**GOOGLE, "client_id": "abc"}).status_code == 422
    r = client.get("/api/storage/cloud/google/callback", params={"state": "ke-xau", "code": "x"}, follow_redirects=False)
    assert r.headers["location"].endswith("cloud=failed") and not config.path().exists()
    asked, back = _google_login(client, fake, error="access_denied")
    assert back.headers["location"].endswith("cloud=failed")
    assert "chưa cho phép" in client.get("/api/storage/cloud").json()["sync"]["error"]
    r = client.get("/api/storage/cloud/google/callback", params={"state": asked["state"], "code": "ma-dang-nhap"}, follow_redirects=False)
    assert r.headers["location"].endswith("cloud=failed") and not config.path().exists()
    fake.scope = "openid"
    _google_login(client, fake)
    assert not config.path().exists()


def test_google_client_without_a_secret(client, notebook, monkeypatch):
    fake = _serve(monkeypatch, FakeDrive())
    only_id = {"client_id": GOOGLE["client_id"]}
    _google_login(client, fake, only_id)                 # client này có secret mà người dùng để trống
    assert "Client secret" in client.get("/api/storage/cloud").json()["sync"]["error"] and not config.path().exists()
    fake.secret = None                                   # client đời mới: không có secret
    _google_login(client, fake, only_id)
    assert _upload(client, notebook["id"])["in_cloud"]


def test_shared_google_client_file(client, monkeypatch, tmp_path):
    fake = _serve(monkeypatch, FakeDrive())
    monkeypatch.setattr(gdrive, "CLIENT_FILE", tmp_path / "google-client.json")
    assert client.get("/api/storage/cloud").json()["google_ready"] is False
    for bad in ("{hỏng", "[]", '{"web": {"client_id": "9-w.apps.googleusercontent.com"}}', '{"installed": {"client_id": "x"}}'):
        gdrive.CLIENT_FILE.write_text(bad, encoding="utf-8")
        assert client.get("/api/storage/cloud").json()["google_ready"] is False
    _google_login(client, fake)                          # nối bằng client riêng trước
    gdrive.CLIENT_FILE.write_text(json.dumps({"installed": {"client_id": "999-chung.apps.googleusercontent.com",
                                                            "client_secret": "GOCSPX-chung"}}), encoding="utf-8")
    assert client.get("/api/storage/cloud").json()["google_ready"] is True
    asked, _ = _google_login(client, fake, {"client_id": GOOGLE["client_id"]})
    assert asked["client_id"] == GOOGLE["client_id"]     # đăng nhập lại vẫn giữ client cũ để còn thấy file cũ
    fake.secret = "GOCSPX-chung"
    asked, back = _google_login(client, fake, {})
    assert asked["client_id"].startswith("999-chung") and back.headers["location"].endswith("cloud=connected")


def test_google_returns_to_the_home_address(client, monkeypatch):
    from app.config import FRONTEND_DIST

    if not (FRONTEND_DIST / "index.html").is_file():
        pytest.skip("chưa build giao diện")
    url = client.post("/api/storage/cloud/google/login", json=GOOGLE).json()["url"]
    state = parse_qs(urlsplit(url).query)["state"][0]
    r = client.get("/", params={"state": state, "code": "x"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/api/storage/cloud/google/callback?state=")
    assert client.get("/", params={"state": "khac", "code": "x"}, follow_redirects=False).status_code == 200


# ------------------------------------------------------------------ database cũ, cấu hình hỏng

def test_migration_keeps_old_sources_and_queues_cloud_deletes(tmp_path):
    db = tmp_path / "old.db"
    assert migrate(db, target=33) == 33
    c = connect(db)
    with c:
        c.execute("INSERT INTO notebooks (id, title, created_at, updated_at) VALUES ('nb', 'N', 't', 't')")
        c.execute("INSERT INTO sources (id, notebook_id, type, title, status, file_path, created_at, updated_at)"
                  " VALUES ('s1', 'nb', 'pdf', 'A', 'ready', 'nb/s1.pdf', 't', 't')")
    c.close()
    assert migrate(db) >= 34
    c = connect(db)
    try:
        assert tuple(c.execute("SELECT file_path, cloud_target, cloud_key FROM sources").fetchone()) == ("nb/s1.pdf", None, None)
        with c:
            c.execute("INSERT INTO sources (id, notebook_id, type, title, status, cloud_target, cloud_key, created_at, updated_at)"
                      " VALUES ('s2', 'nb', 'pdf', 'B', 'ready', 's3:x/y', 'k', 't', 't')")
            c.execute("DELETE FROM notebooks")          # xoá dây chuyền vẫn phải ghi lại file cần xoá
        assert [tuple(r) for r in c.execute("SELECT target, key FROM cloud_deletes")] == [("s3:x/y", "k")]
    finally:
        c.close()


def test_broken_config_falls_back_to_this_device(client):
    for text in ("{hỏng", "[]", '{"mode": "cloud", "provider": "r2", "connections": {"r2": {"bucket": "x"}}}'):
        config.path().write_text(text, encoding="utf-8")
        assert client.get("/api/storage/cloud").json()["mode"] == "device"


def test_sqlite_used_here_is_not_the_real_one():
    assert "researchbook-test-" in str(settings.db_path) and "researchbook-test-" in str(config.path())
    assert sqlite3.sqlite_version_info >= (3, 24) and ingestion.FILE_SOURCE_TYPES
