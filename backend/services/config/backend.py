"""``ConfigBackend``: packs projected as files at ``/packs/`` (v3 "Files for agents").

* ``ls`` / ``glob`` / ``read``: renders the **active** rows as YAML / MD / JSON with version and status in
  front-matter (YAML/JSON get a header comment). ``path@3`` reads version 3; ``_drafts/`` lists your open drafts.
* ``write`` / ``edit``: **never changes live config** — parses, validates and saves a draft (= ``config_propose``);
  validation errors come back as the tool error, like lint.
* Only packs the principal may see are mounted; read-only agents get a read-only mount.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from typing import Any

import yaml
from sqlalchemy import select

from db.base import SessionLocal
from db.config_models import ConfigObject
from infra.workspace import current_scope
from services.config import store
from services.config.import_export import DIR_KINDS, KIND_DIRS, parse_markdown, render_markdown
from services.config.schemas import MARKDOWN_KINDS
from services.files.projection import ProjectionBackend

_VERSIONED = re.compile(r"^(.*)@(\d+)$")


def _ext(kind: str) -> str:
    return "md" if kind in MARKDOWN_KINDS else "json" if kind == "rules" else "yaml"


def render(row: ConfigObject) -> str:
    meta = {"version": row.version, "status": row.status}
    if row.kind in MARKDOWN_KINDS:
        body = dict(row.body)
        body["front"] = {**body.get("front", {}), "_config": meta}
        return render_markdown(body)
    head = f"# {row.pack}/{row.kind}/{row.key} version={row.version} status={row.status}\n"
    if row.kind == "rules":
        return head.replace("#", "//", 1) + json.dumps(row.body, indent=2, ensure_ascii=False)
    return head + yaml.safe_dump(row.body, sort_keys=False, allow_unicode=True)


def path_for(row: ConfigObject) -> str:
    if row.kind == "pack":
        return f"/packs/{row.pack}/pack.yaml"
    return f"/packs/{row.pack}/{KIND_DIRS[row.kind]}/{row.key.replace('/', '__')}.{_ext(row.kind)}"


def parse_path(path: str) -> tuple[str, str, str, int | None]:
    parts = path.strip("/").split("/")
    if len(parts) < 3 or parts[0] != "packs":
        raise store.ConfigError("paths look like /packs/<pack>/<kind dir>/<key>.<ext>")
    pack = parts[1]
    if parts[2].startswith("pack.yaml"):
        return pack, "pack", pack, None
    if parts[2] == "_drafts":
        parts = [parts[0], parts[1], *parts[3:]]
    kind = DIR_KINDS.get(parts[2])
    if kind is None:
        raise store.ConfigError(f"unknown directory {parts[2]}; one of {', '.join(DIR_KINDS)}")
    stem = parts[-1].rsplit(".", 1)[0]
    m = _VERSIONED.match(stem)
    version = int(m.group(2)) if m else None
    key = (m.group(1) if m else stem).replace("__", "/")
    return pack, kind, key, version


def parse_content(kind: str, content: str) -> Any:
    if kind in MARKDOWN_KINDS:
        body = parse_markdown(content)
        body["front"].pop("_config", None)
        return body
    lines = [ln for ln in content.splitlines() if not ln.startswith(("#", "//"))]
    text = "\n".join(lines)
    return json.loads(text) if kind == "rules" else yaml.safe_load(text)


class ConfigBackend(ProjectionBackend):
    root = "/packs"

    def __init__(self, *, packs: list[str] | None = None, read_only: bool = False, author: str = "agent"):
        self.packs, self.read_only, self.author = packs, read_only, author
        self.scope = current_scope()

    def _check_scope(self):
        if self.scope != current_scope():
            raise store.ConfigError("configuration mount belongs to another workspace or user")

    def _tree(self, prefix: str) -> dict[str, Callable[[], str]]:
        self._check_scope()
        out: dict[str, Callable[[], str]] = {}
        with SessionLocal() as db:
            q = select(ConfigObject).where(ConfigObject.status.in_(("active", "draft", "shadow")))
            if self.packs is not None:
                q = q.where(ConfigObject.pack.in_(self.packs))
            for row in db.execute(q).scalars():
                p = path_for(row)
                if row.status != "active":
                    if row.author != self.author:
                        continue
                    p = p.replace(f"/packs/{row.pack}/", f"/packs/{row.pack}/_drafts/", 1).rsplit(".", 1)
                    p = f"{p[0]}@{row.version}.{p[1]}"
                if p.startswith(prefix.rstrip("/")):
                    out[p] = (lambda r=row: render(r))
        return out

    def read(self, file_path: str, offset: int = 0, limit: int = 2000) -> dict[str, Any]:
        self._check_scope()
        m = _VERSIONED.match(file_path.rsplit(".", 1)[0]) if "@" in file_path else None
        if m and "/_drafts/" not in file_path:
            try:
                pack, kind, key, version = parse_path(file_path)
                with SessionLocal() as db:
                    row = store.get_version(db, pack, kind, key, version)
                    text = render(row)
            except (store.ConfigError, store.ConfigNotFound) as exc:
                return {"error": str(exc), "file_data": None}
            lines = text.splitlines()
            return {"error": None, "file_data": {"content": "\n".join(lines[offset:offset + limit]), "encoding": "utf-8"},
                    "total_lines": len(lines), "start_line": offset + 1, "end_line": min(len(lines), offset + limit),
                    "next_offset": None, "no_lines_requested": False}
        return super().read(file_path, offset, limit)

    def _write(self, path: str, content: str) -> dict[str, Any]:
        try:
            self._check_scope()
            pack, kind, key, _ = parse_path(path)
            if self.packs is not None and pack not in self.packs:
                return {"error": f"permission_denied: pack {pack} is not shared with you", "path": None}
            body = parse_content(kind, content)
            with SessionLocal() as db:
                row = store.propose(db, pack=pack, kind=kind, key=key, body=body, author=self.author,
                                    change_note=f"edited via {path}", status="draft")
                db.commit()
                return {"error": None, "path": path_for(row).replace(f"/packs/{pack}/", f"/packs/{pack}/_drafts/", 1)}
        except (store.ConfigError, yaml.YAMLError, json.JSONDecodeError, ValueError) as exc:
            return {"error": f"lint: {exc}", "path": None}
