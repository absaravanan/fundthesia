"""Minimal S3 / MinIO client (AWS Signature V4 over httpx), because boto3 is not a dependency.

Covers what the blob store needs: ``put``, ``get``, ``head`` and ``ensure_bucket`` on path-style URLs
(``{endpoint}/{bucket}/{key}``), which is what MinIO serves. Payloads are signed with their SHA-256
(no streaming / chunked signing); blobs are content-addressed and small enough for that.

Env: ``S3_ENDPOINT``, ``S3_ACCESS_KEY``, ``S3_SECRET_KEY``, ``S3_BUCKET`` (default ``frontier-raw``),
``S3_REGION`` (default ``us-east-1``).
"""

from __future__ import annotations

import hashlib
import hmac
import os
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any
from urllib.parse import quote, urlsplit

import httpx


class S3Error(RuntimeError):
    def __init__(self, message: str, status_code: int | None = None):
        super().__init__(message)
        self.status_code = status_code


def _hmac(key: bytes, msg: str) -> bytes:
    return hmac.new(key, msg.encode("utf-8"), hashlib.sha256).digest()


def signing_key(secret: str, date: str, region: str, service: str = "s3") -> bytes:
    k = _hmac(("AWS4" + secret).encode("utf-8"), date)
    k = _hmac(k, region)
    k = _hmac(k, service)
    return _hmac(k, "aws4_request")


def sign(method: str, url: str, *, access_key: str, secret_key: str, region: str, payload: bytes = b"",
         headers: dict[str, str] | None = None, at: datetime | None = None, service: str = "s3") -> dict[str, str]:
    """Return the headers (incl. ``Authorization``) for a SigV4-signed request."""
    at = at or datetime.now(timezone.utc)
    amz_date = at.strftime("%Y%m%dT%H%M%SZ")
    date = at.strftime("%Y%m%d")
    parts = urlsplit(url)
    host = parts.netloc
    payload_hash = hashlib.sha256(payload).hexdigest()
    hdrs = {k.lower(): str(v).strip() for k, v in (headers or {}).items()}
    hdrs.update({"host": host, "x-amz-date": amz_date, "x-amz-content-sha256": payload_hash})
    signed = sorted(hdrs)
    canonical_headers = "".join(f"{k}:{hdrs[k]}\n" for k in signed)
    signed_headers = ";".join(signed)
    query = "&".join(sorted(f"{quote(k, safe='-_.~')}={quote(v, safe='-_.~')}" for k, _, v in
                            (q.partition("=") for q in parts.query.split("&") if q)))
    canonical = "\n".join([method, quote(parts.path or "/", safe="/-_.~"), query, canonical_headers, signed_headers,
                           payload_hash])
    scope = f"{date}/{region}/{service}/aws4_request"
    to_sign = "\n".join(["AWS4-HMAC-SHA256", amz_date, scope, hashlib.sha256(canonical.encode()).hexdigest()])
    sig = hmac.new(signing_key(secret_key, date, region, service), to_sign.encode(), hashlib.sha256).hexdigest()
    out = {k: v for k, v in hdrs.items() if k != "host"}
    out["authorization"] = (f"AWS4-HMAC-SHA256 Credential={access_key}/{scope}, SignedHeaders={signed_headers}, "
                            f"Signature={sig}")
    return out


@dataclass
class S3Client:
    endpoint: str
    access_key: str
    secret_key: str
    bucket: str = "frontier-raw"
    region: str = "us-east-1"
    transport: Any = None
    timeout_s: float = 30.0
    _client: httpx.Client | None = field(default=None, repr=False)

    @classmethod
    def from_env(cls, transport: Any = None) -> S3Client | None:
        endpoint = os.getenv("S3_ENDPOINT")
        if not endpoint:
            return None
        return cls(endpoint=endpoint.rstrip("/"), access_key=os.getenv("S3_ACCESS_KEY", "frontier"),
                   secret_key=os.getenv("S3_SECRET_KEY", "frontier-secret"),
                   bucket=os.getenv("S3_BUCKET", "frontier-raw"), region=os.getenv("S3_REGION", "us-east-1"),
                   transport=transport)

    @property
    def client(self) -> httpx.Client:
        if self._client is None:
            self._client = httpx.Client(timeout=self.timeout_s, transport=self.transport)
        return self._client

    def _url(self, key: str = "") -> str:
        return f"{self.endpoint}/{self.bucket}" + (f"/{quote(key, safe='/-_.~')}" if key else "")

    def _do(self, method: str, url: str, body: bytes = b"", headers: dict[str, str] | None = None) -> httpx.Response:
        hdrs = sign(method, url, access_key=self.access_key, secret_key=self.secret_key, region=self.region,
                    payload=body, headers=headers)
        return self.client.request(method, url, content=body or None, headers=hdrs)

    def put(self, key: str, data: bytes, content_type: str = "application/octet-stream") -> None:
        r = self._do("PUT", self._url(key), data, {"content-type": content_type})
        if r.status_code >= 300:
            raise S3Error(f"PUT {key}: HTTP {r.status_code} {r.text[:200]}", r.status_code)

    def get(self, key: str) -> bytes:
        r = self._do("GET", self._url(key))
        if r.status_code == 404:
            raise FileNotFoundError(key)
        if r.status_code >= 300:
            raise S3Error(f"GET {key}: HTTP {r.status_code} {r.text[:200]}", r.status_code)
        return r.content

    def head(self, key: str) -> bool:
        r = self._do("HEAD", self._url(key))
        if r.status_code == 404:
            return False
        if r.status_code >= 300:
            raise S3Error(f"HEAD {key}: HTTP {r.status_code}", r.status_code)
        return True

    def ensure_bucket(self) -> None:
        r = self._do("HEAD", self._url())
        if r.status_code == 404:
            r = self._do("PUT", self._url())
            if r.status_code >= 300 and r.status_code != 409:
                raise S3Error(f"create bucket {self.bucket}: HTTP {r.status_code}", r.status_code)
