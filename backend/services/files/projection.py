"""Shared base for virtual filesystems projected from the database (deepagents ``BackendProtocol``).

Subclasses implement ``_tree(prefix)`` → {path: renderer} and ``_write``; this base provides ls / read / glob /
grep / write / edit / delete with the result shapes deepagents expects, plus per-call caps.
"""

from __future__ import annotations

import fnmatch
import re
from collections.abc import Callable
from typing import Any

from deepagents.backends.protocol import BackendProtocol

MAX_GLOB = 300
MAX_GREP = 150


class CapError(Exception):
    pass


class ProjectionBackend(BackendProtocol):
    root: str = "/"
    read_only: bool = True

    # -- to implement --------------------------------------------------------
    def _tree(self, prefix: str) -> dict[str, Callable[[], str]]:  # pragma: no cover - interface
        raise NotImplementedError

    def _write(self, path: str, content: str) -> dict[str, Any]:  # pragma: no cover - interface
        return {"error": "permission_denied: read-only mount", "path": None}

    # -- helpers ---------------------------------------------------------------
    def _norm(self, path: str | None) -> str:
        p = "/" + (path or "").strip("/")
        return p if p.startswith(self.root.rstrip("/")) or self.root == "/" else self.root.rstrip("/") + p

    def _paths(self, prefix: str) -> dict[str, Callable[[], str]]:
        return self._tree(self._norm(prefix))

    # -- protocol ----------------------------------------------------------------
    def ls(self, path: str) -> dict[str, Any]:
        base = self._norm(path).rstrip("/") + "/"
        seen: dict[str, dict] = {}
        for p in self._paths(base):
            if not p.startswith(base):
                continue
            rest = p[len(base):]
            head = rest.split("/", 1)[0]
            full = base + head
            seen[full] = {"path": full + ("/" if "/" in rest else ""), "is_dir": "/" in rest}
        return {"error": None, "entries": sorted(seen.values(), key=lambda e: e["path"])}

    def read(self, file_path: str, offset: int = 0, limit: int = 2000) -> dict[str, Any]:
        path = self._norm(file_path)
        tree = self._paths(path.rsplit("/", 1)[0] + "/")
        fn = tree.get(path)
        if fn is None:
            return {"error": "file_not_found", "file_data": None}
        try:
            text = fn()
        except CapError as exc:
            return {"error": str(exc), "file_data": None}
        lines = text.splitlines()
        chunk = lines[offset: offset + limit]
        return {"error": None, "file_data": {"content": "\n".join(chunk), "encoding": "utf-8"},
                "total_lines": len(lines), "start_line": offset + 1, "end_line": offset + len(chunk),
                "next_offset": offset + limit if offset + limit < len(lines) else None, "no_lines_requested": limit == 0}

    def glob(self, pattern: str, path: str | None = None) -> dict[str, Any]:
        base = self._norm(path or self.root)
        hits = [p for p in self._paths(base) if fnmatch.fnmatch(p, base.rstrip("/") + "/" + pattern.lstrip("/"))
                or fnmatch.fnmatch(p, pattern)]
        if len(hits) > MAX_GLOB:
            return {"error": f"{len(hits)} matches: narrow your pattern (cap {MAX_GLOB})", "matches": None,
                    "truncated": True, "truncation_reason": "budget"}
        return {"error": None, "matches": [{"path": p} for p in sorted(hits)], "truncated": False,
                "truncation_reason": None}

    def grep(self, pattern: str, path: str | None = None, glob: str | None = None, *, max_count: int | None = None
             ) -> dict[str, Any]:
        try:
            rx = re.compile(pattern)
        except re.error as exc:
            return {"error": f"bad regex: {exc}", "matches": None, "truncated": False}
        base = self._norm(path or self.root)
        paths = [p for p in self._paths(base) if not glob or fnmatch.fnmatch(p.rsplit("/", 1)[-1], glob)]
        if len(paths) > MAX_GLOB * 2:
            return {"error": f"{len(paths)} files under {base}: narrow the path or glob", "matches": None,
                    "truncated": True}
        tree = self._paths(base)
        out = []
        for p in paths:
            try:
                text = tree[p]()
            except CapError:
                continue
            for i, line in enumerate(text.splitlines(), 1):
                if rx.search(line):
                    out.append({"path": p, "line": i, "text": line[:300]})
                    if len(out) >= min(max_count or MAX_GREP, MAX_GREP):
                        return {"error": None, "matches": out, "truncated": True}
        return {"error": None, "matches": out, "truncated": False}

    def write(self, file_path: str, content: str) -> dict[str, Any]:
        if self.read_only:
            return {"error": "permission_denied: read-only mount", "path": None}
        return self._write(self._norm(file_path), content)

    def edit(self, file_path: str, old_string: str, new_string: str, replace_all: bool = False) -> dict[str, Any]:
        if self.read_only:
            return {"error": "permission_denied: read-only mount", "path": None, "occurrences": None}
        cur = self.read(file_path, 0, 100_000)
        if cur["error"]:
            return {"error": cur["error"], "path": None, "occurrences": None}
        text = cur["file_data"]["content"]
        n = text.count(old_string)
        if n == 0 or (n > 1 and not replace_all):
            return {"error": f"old_string found {n} times", "path": None, "occurrences": n}
        res = self._write(self._norm(file_path), text.replace(old_string, new_string, -1 if replace_all else 1))
        return {**res, "occurrences": n if replace_all else 1}

    def delete(self, file_path: str) -> dict[str, Any]:
        return {"error": "permission_denied", "path": None}

    def upload_files(self, files):
        return [{"path": p, "error": "permission_denied"} for p, _ in files]

    def download_files(self, paths):
        out = []
        for p in paths:
            r = self.read(p, 0, 1_000_000)
            out.append({"path": p, "content": (r["file_data"] or {}).get("content", "").encode(), "error": r["error"]})
        return out
