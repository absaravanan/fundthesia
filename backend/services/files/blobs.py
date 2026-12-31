"""Raw bytes in object storage, keyed by content hash (v3 Data as files: ``raw/`` are real blobs).

Backends (``BLOB_BACKEND``):

* ``local`` (default when ``S3_ENDPOINT`` is unset): a local volume (``BLOB_DIR``);
* ``s3``: S3 / MinIO through ``infra.s3.S3Client`` (SigV4 over httpx; boto3 is not a dependency).
  ``BLOB_BACKEND=s3`` without ``S3_ENDPOINT`` is a configuration error, never a silent local fallback.

Keys are ``sha256/<aa>/<hash>.<ext>``; writing the same bytes twice is a no-op.
"""

from __future__ import annotations

import hashlib
import logging
import os
from pathlib import Path

logger = logging.getLogger(__name__)

_S3_CLIENT = None  # cached client; tests may set it (with an httpx MockTransport)


class BlobConfigError(RuntimeError):
    pass


def _dir() -> Path:
    import settings

    d = Path(os.getenv("BLOB_DIR") or settings.BLOB_DIR)
    d.mkdir(parents=True, exist_ok=True)
    return d


def key_for(data: bytes, ext: str = "bin") -> str:
    h = hashlib.sha256(data).hexdigest()
    return f"sha256/{h[:2]}/{h}.{ext}"


def backend() -> str:
    explicit = (os.getenv("BLOB_BACKEND") or "").strip().lower()
    if explicit in ("s3", "minio"):
        if not os.getenv("S3_ENDPOINT"):
            raise BlobConfigError("BLOB_BACKEND=s3 needs S3_ENDPOINT (and S3_ACCESS_KEY / S3_SECRET_KEY)")
        return "s3"
    if explicit == "local":
        return "local"
    if explicit:
        raise BlobConfigError(f"unknown BLOB_BACKEND {explicit!r} (local | s3)")
    return "s3" if os.getenv("S3_ENDPOINT") else "local"


def _s3():
    global _S3_CLIENT
    if backend() != "s3":
        return None
    if _S3_CLIENT is None:
        from infra.s3 import S3Client

        _S3_CLIENT = S3Client.from_env()
        logger.info("blob store: S3 at %s bucket %s", _S3_CLIENT.endpoint, _S3_CLIENT.bucket)
    return _S3_CLIENT


def put_bytes(data: bytes, ext: str = "bin", *, prefix: str | None = None) -> str:
    key = key_for(data, ext)
    if prefix:
        if any(part in ("", ".", "..") for part in prefix.split("/")) or "\\" in prefix:
            raise ValueError("invalid blob prefix")
        key = prefix + "/" + key
    s3 = _s3()
    if s3 is not None:
        if not s3.head(key):
            s3.put(key, data, content_type="application/json" if ext == "json" else "application/octet-stream")
        return key
    path = _dir() / key
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_bytes(data)
        tmp.replace(path)
    return key


def get_bytes(key: str) -> bytes:
    s3 = _s3()
    if s3 is not None:
        return s3.get(key)
    return (_dir() / key).read_bytes()


def exists(key: str) -> bool:
    s3 = _s3()
    if s3 is not None:
        return s3.head(key)
    return (_dir() / key).exists()
