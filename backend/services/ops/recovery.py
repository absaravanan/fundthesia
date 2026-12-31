"""Checksummed DB/blob recovery bundles. Verification is separate from fixture startup."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from sqlalchemy import select, text

from db.data_models import Evidence
from db.platform_models import RawItem
from db.types import sha256


def file_digest(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def manifest(db, *, dump: Path, blob_root: Path) -> dict:
    blobs = {}
    for row in db.execute(select(RawItem).where(RawItem.blob_key.is_not(None))).scalars():
        path = (blob_root / row.blob_key).resolve()
        if blob_root.resolve() not in path.parents:
            raise ValueError("blob key escapes configured root")
        if not path.is_file():
            raise ValueError(f"missing raw blob {row.blob_key}")
        blobs[row.blob_key] = file_digest(path)
    body = {"schema": db.execute(text("select version_num from alembic_version")).scalar_one(),
            "dump_sha256": file_digest(dump), "blobs": blobs,
            "evidence_ids": sorted(db.execute(select(Evidence.id)).scalars())}
    return {**body, "manifest_sha256": sha256(body)}


def verify(db, bundle: dict, *, dump: Path, blob_root: Path) -> dict:
    # Recompute against the restored database, never infer restore success from pg_restore's exit alone.
    expected = {k: v for k, v in bundle.items() if k != "manifest_sha256"}
    if sha256(expected) != bundle.get("manifest_sha256"):
        raise ValueError("recovery manifest checksum mismatch")
    actual = manifest(db, dump=dump, blob_root=blob_root)
    if actual != bundle:
        raise ValueError("restored DB/blob/evidence inventory differs from the recovery manifest")
    return {"ok": True, "schema": actual["schema"], "blobs": len(actual["blobs"]),
            "evidence": len(actual["evidence_ids"])}


def write_manifest(db, output: Path, *, dump: Path, blob_root: Path) -> dict:
    result = manifest(db, dump=dump, blob_root=blob_root)
    output.write_text(json.dumps(result, indent=2, sort_keys=True))
    return result
