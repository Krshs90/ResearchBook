"""Cloudflare R2 và mọi kho kiểu S3 (AWS S3, Backblaze B2, Wasabi, MinIO...): tự ký AWS Signature V4, không cần boto3.

Dùng địa chỉ dạng <máy chủ>/<bucket>/<file> (path-style): chạy được với mọi dịch vụ kể trên. Mỗi file gửi kèm SHA-256 đã
ký nên máy chủ tự từ chối nếu dữ liệu hỏng trên đường truyền; tải xong hỏi lại dung lượng.
"""

from __future__ import annotations

import hashlib
import hmac
import re
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote, urlsplit

import httpx

from ..i18n import N_
from .base import (
    ROOT,
    CloudError,
    Store,
    clean_secret,
    clean_url,
    client,
    file_hash,
    incomplete_upload,
    missing_error,
    network,
    save_response,
    server_error,
)

EMPTY_SHA = hashlib.sha256(b"").hexdigest()
_BUCKET = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{1,62}")
_ACCOUNT = re.compile(r"[0-9a-f]{32}")
_REGION_IN_HOST = (
    re.compile(r"(?:^|\.)s3[.-](?:dualstack\.)?([a-z0-9-]+)\.amazonaws\.com$"),
    re.compile(r"(?:^|\.)s3\.([a-z0-9-]+)\.(?:backblazeb2|wasabisys|scw)\.[a-z]+$"),
    re.compile(r"(?:^|\.)([a-z0-9-]+)\.digitaloceanspaces\.com$"),
)


def sign(method: str, host: str, path: str, headers: dict[str, str], payload_sha: str, *, key_id: str, secret: str,
         region: str, now: datetime) -> dict[str, str]:
    """Header đã ký (AWS Signature V4). `path` đã mã hoá %XX; không dùng tham số ?query."""
    stamp = now.strftime("%Y%m%dT%H%M%SZ")
    signed = {**{k.lower(): v.strip() for k, v in headers.items()}, "host": host, "x-amz-content-sha256": payload_sha,
              "x-amz-date": stamp}
    names = ";".join(sorted(signed))
    canonical = "\n".join([method, path, "", *(f"{k}:{signed[k]}" for k in sorted(signed)), "", names, payload_sha])
    scope = f"{stamp[:8]}/{region}/s3/aws4_request"
    text = "\n".join(["AWS4-HMAC-SHA256", stamp, scope, hashlib.sha256(canonical.encode()).hexdigest()])
    key = f"AWS4{secret}".encode()
    for part in (stamp[:8], region, "s3", "aws4_request"):
        key = hmac.new(key, part.encode(), hashlib.sha256).digest()
    signature = hmac.new(key, text.encode(), hashlib.sha256).hexdigest()
    return {**headers, "x-amz-content-sha256": payload_sha, "x-amz-date": stamp,
            "Authorization": f"AWS4-HMAC-SHA256 Credential={key_id}/{scope},SignedHeaders={names},Signature={signature}"}


def region_for(host: str) -> str:
    if host.endswith(".r2.cloudflarestorage.com"):
        return "auto"
    return next((m.group(1) for p in _REGION_IN_HOST if (m := p.search(host))), "us-east-1")


def _r2_endpoint(raw: str) -> tuple[str, str]:
    """(địa chỉ, bucket) từ Account ID hoặc địa chỉ S3 (có thể kèm tên bucket ở cuối)."""
    raw = (raw or "").strip()
    if _ACCOUNT.fullmatch(raw.lower()):
        return f"https://{raw.lower()}.r2.cloudflarestorage.com", ""
    url = urlsplit(clean_url(raw))
    if not (url.hostname or "").endswith(".r2.cloudflarestorage.com"):
        raise CloudError(N_("Đây không phải địa chỉ S3 của R2. Địa chỉ đúng có dạng https://….r2.cloudflarestorage.com."))
    return f"https://{url.hostname}", url.path.strip("/").split("/")[0]


class S3Store(Store):
    kind = "s3"

    def __init__(self, conn: dict):
        self.kind = conn.get("kind") or "s3"
        self.endpoint = conn["endpoint"]
        self.bucket = conn["bucket"]
        self.region = conn["region"]
        self.key_id = conn["key_id"]
        self.secret = conn["secret"]
        parts = urlsplit(self.endpoint)
        self.host = parts.netloc
        self.base = parts.path
        self.target = f"s3:{self.host}{self.base}/{self.bucket}"

    @classmethod
    def connection(cls, kind: str, form: dict, old: dict | None) -> dict:
        endpoint, bucket = _r2_endpoint(form.get("endpoint", "")) if kind == "r2" else (clean_url(form.get("endpoint", "")), "")
        bucket = (form.get("bucket") or "").strip() or bucket
        if not _BUCKET.fullmatch(bucket):
            raise CloudError(N_("Tên bucket chưa đúng. Hãy chép lại tên bucket từ trang của dịch vụ."))
        key_id = clean_secret(form.get("key_id", ""), "Access Key ID")
        secret = form.get("secret") or (old["secret"] if old and old.get("key_id") == key_id else "")
        region = (form.get("region") or "").strip().lower()
        if region and not re.fullmatch(r"[a-z0-9-]{2,40}", region):
            raise CloudError(N_("Tên vùng (region) chưa đúng, vd. us-east-1. Để trống nếu không chắc."))
        return {"kind": kind, "endpoint": endpoint, "bucket": bucket, "key_id": key_id,
                "secret": clean_secret(secret, "Secret Access Key"),
                "region": region or region_for(urlsplit(endpoint).hostname or ""), "label": bucket}

    def _path(self, key: str) -> str:
        return self.base + "/" + "/".join(quote(p, safe="-_.~") for p in f"{self.bucket}/{key}".split("/"))

    def _send(self, http: httpx.Client, method: str, key: str, *, file: Path | None = None, stream: bool = False,
              retried: bool = False) -> httpx.Response:
        path = self._path(key)
        sha = file_hash(file, "sha256") if file else EMPTY_SHA
        headers = sign(method, self.host, path, {}, sha, key_id=self.key_id, secret=self.secret, region=self.region,
                       now=datetime.now(timezone.utc))
        url = f"{urlsplit(self.endpoint).scheme}://{self.host}{path}"
        body = open(file, "rb") if file else None
        try:
            resp = http.send(http.build_request(method, url, headers=headers, content=body), stream=stream)
        finally:
            if body:
                body.close()
        if resp.status_code < 300:
            return resp
        text = resp.read().decode("utf-8", "replace")
        resp.close()
        # Sai vùng: máy chủ nói vùng đúng, ký lại một lần (người dùng khỏi phải biết "region" là gì).
        hint = resp.headers.get("x-amz-bucket-region") or _tag(text, "Region")
        if hint and hint != self.region and not retried and re.fullmatch(r"[a-z0-9-]{2,40}", hint):
            self.region = hint
            return self._send(http, method, key, file=file, stream=stream, retried=True)
        raise self._error(resp.status_code, _tag(text, "Code"))

    def _error(self, status: int, code: str) -> CloudError:
        if code in ("InvalidAccessKeyId", "SignatureDoesNotMatch", "InvalidArgument", "Unauthorized") or status == 401:
            return CloudError(N_("Khoá chưa đúng. Hãy chép lại cả Access Key ID và Secret Access Key."), auth=True)
        if code == "RequestTimeTooSkewed":
            return CloudError(N_("Đồng hồ của máy đang sai nên dịch vụ từ chối. Hãy chỉnh lại ngày giờ rồi thử lại."))
        if code == "NoSuchBucket":
            return CloudError(N_("Không có bucket tên \"{bucket}\". Hãy kiểm tra lại tên bucket."), bucket=self.bucket,
                              auth=True)
        if status == 403:
            return CloudError(N_("Khoá này không có quyền đọc và ghi trong bucket \"{bucket}\"."), bucket=self.bucket,
                              auth=True)
        if status == 404:
            return missing_error()
        return server_error(self.host, status)

    def put(self, path: Path, folder: str, name: str) -> str:
        key = "/".join(p for p in (ROOT, folder, name) if p)
        with network(self.host), client() as http:
            self._send(http, "PUT", key, file=path)
            size = self._send(http, "HEAD", key).headers.get("content-length", "")
        if size != str(path.stat().st_size):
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


def _tag(text: str, name: str) -> str:
    m = re.search(rf"<{name}>([^<]{{1,200}})</{name}>", text)
    return m.group(1).strip() if m else ""
