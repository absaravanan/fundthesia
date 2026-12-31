"""`pack import` / `pack export`: packs/<name>/** in git is the seed; export writes the DB back in the same layout.

Layout (directory → kind)::

    pack.yaml                 pack
    entity_types/*.yaml       entity_type
    entities/**/*.yaml        entity       (a file may hold one object or a list; key = id)
    sources/*.yaml            source       (list allowed)
    insight_types/*.md        insight_type (front-matter + notes)
    prompts/*.md              prompt
    skills/*.md               skill
    agents/*.md               agent
    rules/*.json              rules
    exposure/*.yaml           exposure     (list allowed, key = entity)
    theses/*.yaml             thesis       (list allowed)
    presets/*.yaml            preset
    blocks/*.yaml             block
    model_profiles/*.yaml     model_profile (mapping name → settings)
    digests/*.md              digest
    alert_rules/*.yaml        alert_rule   (list allowed)

First import activates the seed. Later imports of a changed file save a draft
("local edits re-import as drafts") unless ``activate=True``.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import yaml
from sqlalchemy.orm import Session

from services.config import store
from services.config.schemas import MARKDOWN_KINDS

DIR_KINDS = {
    "entity_types": "entity_type", "entities": "entity", "sources": "source", "insight_types": "insight_type",
    "prompts": "prompt", "skills": "skill", "agents": "agent", "rules": "rules", "exposure": "exposure",
    "theses": "thesis", "presets": "preset", "blocks": "block", "model_profiles": "model_profile",
    "digests": "digest", "alert_rules": "alert_rule",
}
KIND_DIRS = {v: k for k, v in DIR_KINDS.items()}
KEY_FIELD = {"exposure": "entity", "preset": "name", "block": "block"}


def parse_markdown(text: str) -> dict[str, Any]:
    if text.startswith("---"):
        _, front, rest = text.split("---", 2)
        return {"front": yaml.safe_load(front) or {}, "text": rest.lstrip("\n")}
    return {"front": {}, "text": text}


def render_markdown(body: dict[str, Any]) -> str:
    front = yaml.safe_dump(body.get("front", {}), sort_keys=False, allow_unicode=True).strip()
    return f"---\n{front}\n---\n{body.get('text', '')}"


def _objects_in(path: Path, kind: str, root: Path) -> Iterator[tuple[str, Any]]:
    if kind in MARKDOWN_KINDS:
        body = parse_markdown(path.read_text())
        yield str(body["front"].get("id") or path.stem), body
        return
    raw = json.loads(path.read_text()) if path.suffix == ".json" else yaml.safe_load(path.read_text())
    if kind == "model_profile" and isinstance(raw, dict) and all(isinstance(v, dict) for v in raw.values()) \
            and "model" not in raw:
        yield from raw.items()
        return
    items = raw if isinstance(raw, list) else [raw]
    for obj in items:
        key = obj.get(KEY_FIELD.get(kind, "id")) or path.stem
        yield str(key), obj


def iter_pack(pack_dir: Path) -> Iterator[tuple[str, str, Any]]:
    """Yields (kind, key, body) for every object in a pack directory."""
    pack_file = pack_dir / "pack.yaml"
    if pack_file.exists():
        body = yaml.safe_load(pack_file.read_text())
        yield "pack", body.get("name", pack_dir.name), body
    for sub, kind in DIR_KINDS.items():
        d = pack_dir / sub
        if not d.is_dir():
            continue
        for path in sorted(d.rglob("*")):
            if path.is_file() and path.suffix in (".yaml", ".yml", ".json", ".md") and not path.name.startswith("_"):
                for key, body in _objects_in(path, kind, d):
                    yield kind, key, body


def import_pack(db: Session, pack_dir: Path, *, pack: str | None = None, author: str = "seed",
                activate: bool | None = None) -> dict[str, int]:
    pack = pack or pack_dir.name
    stats = {"created": 0, "unchanged": 0, "drafts": 0}
    for kind, key, body in iter_pack(pack_dir):
        try:
            current = store.get_active(db, pack, kind, key, fallback_global=False)
        except store.ConfigNotFound:
            current = None
        if current is not None and current.body_hash == store.body_hash(body):
            stats["unchanged"] += 1
            continue
        first = current is None and store.latest_version(db, pack, kind, key) == 0
        make_active = activate if activate is not None else first
        try:
            store.propose(db, pack=pack, kind=kind, key=key, body=body, author=author,
                          change_note="pack import", status="active" if make_active else "draft")
        except store.ConfigError as exc:
            raise store.ConfigError(f"{pack_dir.name}/{KIND_DIRS.get(kind, kind)}/{key}: {exc}") from exc
        stats["created" if make_active else "drafts"] += 1
    return stats


def export_pack(db: Session, pack: str, out_dir: Path) -> int:
    """Write active rows back as files (one object per file)."""
    n = 0
    for row in store.list_objects(db, pack):
        if row.kind == "pack":
            path = out_dir / "pack.yaml"
            text = yaml.safe_dump(row.body, sort_keys=False, allow_unicode=True)
        elif row.kind in MARKDOWN_KINDS:
            path = out_dir / KIND_DIRS[row.kind] / f"{row.key.replace('/', '__')}.md"
            text = render_markdown(row.body)
        elif row.kind == "rules":
            path = out_dir / "rules" / f"{row.key}.json"
            text = json.dumps(row.body, indent=2, ensure_ascii=False)
        elif row.kind == "model_profile":
            path = out_dir / "model_profiles" / f"{row.key}.yaml"
            text = yaml.safe_dump({row.key: row.body}, sort_keys=False)
        else:
            path = out_dir / KIND_DIRS[row.kind] / f"{row.key.replace('/', '__')}.yaml"
            text = yaml.safe_dump(row.body, sort_keys=False, allow_unicode=True)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        n += 1
    return n


def import_all(db: Session, packs_root: Path, global_dir: Path | None = None) -> dict[str, dict[str, int]]:
    out = {}
    if global_dir and global_dir.is_dir():
        out[store.GLOBAL_PACK] = import_pack(db, global_dir, pack=store.GLOBAL_PACK)
    for d in sorted(p for p in packs_root.iterdir() if p.is_dir() and (p / "pack.yaml").exists()):
        out[d.name] = import_pack(db, d)
    return out
