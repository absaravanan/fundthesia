"""``make demo`` step 2: hydrate a fresh database so the app is browsable with no API key.

* With ``data/demo.dump`` and ``data/llm_cache.dump`` plus their verified blob archive/manifest: restore retained
  public research. ``LLM_MODE=cache_only`` reuses exact cached inputs at $0; unseen inputs remain unavailable.
  This does not establish complete replay coverage or reproduce a quality-evaluation result.
* Without them: a **fixture demo** — the five reference stories (test documents written from research/11) run
  through the real pipeline with a scripted reader. Pages say "fixture data" so nobody mistakes it for live output.

    python -m data.hydrate            # inside the api container
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import subprocess
import sys
import tarfile
from datetime import timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DUMPS = [ROOT / "data" / "demo.dump", ROOT / "data" / "llm_cache.dump"]


class RestoreError(RuntimeError):
    pass


def require_empty_database(*, reset: bool = False) -> None:
    """Check before migrations/bootstrap; never overwrite an existing research database implicitly."""
    from sqlalchemy import create_engine, text

    engine = create_engine(os.environ["DATABASE_URL"])
    try:
        with engine.connect() as conn:
            tables = conn.execute(text("select tablename from pg_tables where schemaname='public' "
                                       "and tablename <> 'alembic_version' order by tablename")).scalars()
            populated = []
            for table in list(tables):
                quoted = engine.dialect.identifier_preparer.quote_identifier(table)
                if conn.execute(text(f"select exists(select 1 from public.{quoted} limit 1)")).scalar():
                    populated.append(table)
            if populated and not reset:
                raise RestoreError("Refusing to replace a non-empty database. Use a fresh isolated demo database, "
                                   "or explicitly pass --reset after backing up the intended target. Populated tables: "
                                   + ", ".join(populated[:12]))
    finally:
        engine.dispose()


def verify_and_restore_blobs() -> None:
    """Verify the whole artifact set before any SQL restore, then hydrate only listed public blobs."""
    manifest_path = ROOT / "data" / "demo-manifest.json"
    if not manifest_path.is_file():
        raise RestoreError("Demo manifest missing; regenerate the sanitized bundle with python -m data.export_demo --export")
    manifest = json.loads(manifest_path.read_text())
    if manifest.get("policy") != "public-research-demo/v1" or manifest.get("credential_scan") != "passed":
        raise RestoreError("Demo bundle lacks a successful public-data sanitization receipt")
    for name in ("demo.dump", "llm_cache.dump", "demo-blobs.tar.gz"):
        expected = manifest.get("artifacts", {}).get(name, {})
        path = ROOT / "data" / name
        if not path.is_file() or path.stat().st_size != expected.get("bytes") or hashlib.sha256(path.read_bytes()).hexdigest() != expected.get("sha256"):
            raise RestoreError(f"Demo artifact missing or mismatched: {name}")
    root = Path(os.getenv("BLOB_DIR", str(ROOT / "data" / "files" / "blobs")))
    root.mkdir(parents=True, exist_ok=True)
    entries = {row["key"]: row for row in manifest.get("blobs", [])}
    with tarfile.open(ROOT / "data" / "demo-blobs.tar.gz", "r:gz") as archive:
        members = archive.getmembers()
        if len(members) != len(entries) or {m.name for m in members} != set(entries):
            raise RestoreError("Demo blob inventory differs from the archive")
        # Validate all bytes before writing any path; never trust tar metadata for destination resolution.
        for member in members:
            expected = entries[member.name]
            path = root / member.name
            if not member.isfile() or not path.resolve().is_relative_to(root.resolve()) or member.size != expected["bytes"]:
                raise RestoreError("Unsafe demo blob archive member")
            handle = archive.extractfile(member)
            content = handle.read() if handle else b""
            if hashlib.sha256(content).hexdigest() != expected["sha256"]:
                raise RestoreError("Demo blob digest mismatch")
        for member in members:
            path = root / member.name
            path.parent.mkdir(parents=True, exist_ok=True)
            content = archive.extractfile(member).read()
            if path.exists() and hashlib.sha256(path.read_bytes()).hexdigest() == entries[member.name]["sha256"]:
                continue
            temp = path.with_suffix(path.suffix + ".demo-tmp")
            temp.write_bytes(content)
            os.replace(temp, path)


def restore(dump: Path) -> None:
    """pg_restore one dump; any failure (missing client, version mismatch, SQL error) stops ``make demo`` loudly."""
    url = os.environ["DATABASE_URL"].replace("postgresql+psycopg://", "postgresql://")
    try:
        res = subprocess.run(["pg_restore", "--no-owner", "--no-privileges", "--clean", "--if-exists",
                              "--exit-on-error", "-d", url, str(dump)], capture_output=True, text=True)
    except FileNotFoundError as exc:
        raise RestoreError("pg_restore not found: the image needs postgresql-client-16 (see backend/Dockerfile)") from exc
    if res.returncode != 0:
        raise RestoreError(f"pg_restore {dump.name} failed (exit {res.returncode}):\n{res.stderr[-2000:]}")


async def fixture_demo() -> dict:
    os.environ.setdefault("EMBED_BACKEND", "hash")
    import settings
    from db.base import SessionLocal
    from packs.frontier.tests import fixtures as fx
    from services.boot import bootstrap
    from services.kg.seed import load_register
    from services.llm import gateway
    from services.llm.providers import FakeProvider
    from services.workflow import engine
    from services.workflow.clock import Clock

    bootstrap()
    with SessionLocal() as db:
        from services.config.store import GLOBAL_PACK, propose

        for name in ("triage", "extract", "writer", "orchestrator"):
            propose(db, pack=GLOBAL_PACK, kind="model_profile", key=name, body={"model": "fake/demo"}, author="demo",
                    change_note="fixture demo: scripted provider", status="active")
        propose(db, pack=GLOBAL_PACK, kind="model_profile", key="judge_a", body={"model": "fake-judge/demo"},
                author="demo", change_note="fixture demo", status="active")
        load_register(db, "frontier", recorded_at=fx.AS_OF - timedelta(days=60))
        fx.seed_items(db, extra=[fx.NOISE])
        db.commit()
    os.environ["LLM_MODE"] = "live"
    gateway.set_provider("fake", FakeProvider(fx.script()))
    run = await engine.run_preset("frontier", "frontier.events", clock=Clock.replay(fx.AS_OF, window_days=10),
                                  params={"skip_sync": True}, trigger="replay")
    return {"mode": "fixture demo (scripted reader)", "run": run["id"], "status": run["status"],
            "note": f"set as_of to {fx.AS_OF.date()} or widen the feed window to see the demo insights",
            "packs": str(settings.PACKS_DIR)}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Restore bundled demo into an empty isolated database")
    parser.add_argument("--reset", action="store_true", help="Explicitly replace the target database's demo tables")
    args = parser.parse_args(argv)
    from worker import migrate

    try:
        require_empty_database(reset=args.reset)
    except RestoreError as exc:
        print(f"hydrate: FAILED — {exc}", file=sys.stderr)
        return 2
    present = [d for d in DUMPS if d.exists()]
    if present and len(present) != len(DUMPS):
        print(f"hydrate: FAILED — found {[d.name for d in present]} but not "
              f"{[d.name for d in DUMPS if not d.exists()]}; both dumps are needed (make dump-demo writes both)",
              file=sys.stderr)
        return 2
    if present:
        try:
            verify_and_restore_blobs()
            for d in DUMPS:
                restore(d)
        except RestoreError as exc:
            print(f"hydrate: FAILED — {exc}", file=sys.stderr)
            return 1
        # The dump may predate newer migrations, and it ships without login tokens: bring it to head and seed the
        # demo principals (token "demo" analyst, "reviewer" read-only) the README promises.
        migrate()
        from services.boot import bootstrap
        bootstrap()
        print({"mode": "demo dump restored", "llm_mode": "cache_only"})
        return 0
    if args.reset:
        print("hydrate: FAILED — --reset requires both bundled dumps; fixture seeding does not reset data", file=sys.stderr)
        return 2
    migrate()
    print(asyncio.run(fixture_demo()))
    return 0


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    sys.exit(main())
