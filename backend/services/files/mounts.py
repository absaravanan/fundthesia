"""Agent file mounts: the deepagents ``CompositeBackend`` the runner gives analysts and operators.

    /            StateBackend   working memory (scratch files in graph state, checkpointed per thread)
    /packs/      ConfigBackend  config projected as files; write = validated DRAFT (pack_builder only), else read-only
    /data/       DataBackend    every stage, read-only, clock-filtered; untrusted text → reader output for analysts

Readers get no mount (no tools at all); writers get none either (findings + evidence packs only, never raw docs).
The projection backends keep their dict results (used directly by code and tests); :class:`DeepagentsBackend`
adapts them to the deepagents 0.7 result dataclasses and strips the mount prefix that ``CompositeBackend``
re-adds.
"""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any

from deepagents.backends import CompositeBackend, StateBackend
from deepagents.backends.protocol import (
    BackendProtocol,
    EditResult,
    GlobResult,
    GrepResult,
    LsResult,
    ReadResult,
    WriteResult,
)

from services.files.projection import ProjectionBackend

FS_READ_TOOLS = ["ls", "read_file", "glob", "grep"]
FS_WRITE_TOOLS = ["write_file", "edit_file"]


class DeepagentsBackend(BackendProtocol):
    """Wrap a :class:`ProjectionBackend` (dict results, absolute ``/packs``/``/data`` paths) for CompositeBackend."""

    def __init__(self, inner: ProjectionBackend):
        self.inner = inner
        self.root = inner.root.rstrip("/")

    def _strip(self, p: str | None) -> str:
        if p and p.startswith(self.root + "/"):
            return p[len(self.root):]
        return "/" if p == self.root else (p or "/")

    def _abs(self, p: str | None) -> str:
        p = "/" + (p or "").lstrip("/")
        return p if p.startswith(self.root + "/") or p == self.root else self.root + (p if p != "/" else "")

    def ls(self, path: str) -> LsResult:
        r = self.inner.ls(self._abs(path))
        if r.get("error"):
            return LsResult(error=r["error"])
        return LsResult(entries=[{**e, "path": self._strip(e["path"].rstrip("/")) + ("/" if e.get("is_dir") else "")}
                                 for e in r["entries"]])

    def read(self, file_path: str, offset: int = 0, limit: int = 2000) -> ReadResult:
        r = self.inner.read(self._abs(file_path), offset, limit)
        if r.get("error"):
            return ReadResult(error=r["error"])
        if limit <= 0:
            return ReadResult(file_data=r["file_data"], no_lines_requested=True)
        total = r.get("total_lines") or 0
        start, end = r.get("start_line"), r.get("end_line")
        if not total or end is None or end < (start or 1):
            return ReadResult(file_data=r["file_data"])
        return ReadResult(file_data=r["file_data"], total_lines=total, start_line=start, end_line=end,
                          next_offset=end if end < total else None)

    def glob(self, pattern: str, path: str | None = None) -> GlobResult:
        r = self.inner.glob(pattern, self._abs(path or "/"))
        if r.get("error"):
            return GlobResult(error=r["error"], truncated=bool(r.get("truncated")),
                              truncation_reason=r.get("truncation_reason"))
        return GlobResult(matches=[{"path": self._strip(m["path"])} for m in r["matches"]])

    def grep(self, pattern: str, path: str | None = None, glob: str | None = None, *, max_count: int | None = None
             ) -> GrepResult:
        r = self.inner.grep(re.escape(pattern), self._abs(path or "/"), glob, max_count=max_count)
        if r.get("error"):
            return GrepResult(error=r["error"], truncated=bool(r.get("truncated")))
        return GrepResult(matches=[{**m, "path": self._strip(m["path"])} for m in r["matches"]],
                          truncated=bool(r.get("truncated")))

    def write(self, file_path: str, content: str) -> WriteResult:
        r = self.inner.write(self._abs(file_path), content)
        return WriteResult(error=r.get("error"), path=r.get("path"))

    def edit(self, file_path: str, old_string: str, new_string: str, replace_all: bool = False) -> EditResult:
        r = self.inner.edit(self._abs(file_path), old_string, new_string, replace_all)
        return EditResult(error=r.get("error"), path=r.get("path"), occurrences=r.get("occurrences"))


def composite_for(*, tier: str, as_of: datetime, author: str, packs: list[str] | None, writable_packs: bool
                  ) -> CompositeBackend | None:
    """The mount set for one agent run (None for readers and writers)."""
    if tier not in ("analyst", "operator"):
        return None
    from services.config.backend import ConfigBackend
    from services.files.data_backend import DataBackend

    cfg = ConfigBackend(packs=packs, read_only=not writable_packs, author=author)
    data = DataBackend(as_of=as_of, reader=False, packs=packs, user_id=author.split("@user:")[-1].removeprefix("user:"))
    return CompositeBackend(default=StateBackend(), routes={"/packs/": DeepagentsBackend(cfg),
                                                           "/data/": DeepagentsBackend(data)})


def middleware_for(**kw: Any):
    """deepagents ``FilesystemMiddleware`` over :func:`composite_for` (no eviction: the dispatcher offloads)."""
    backend = composite_for(**kw)
    if backend is None:
        return None
    from deepagents.middleware.filesystem import FilesystemMiddleware

    return FilesystemMiddleware(backend=backend, tool_token_limit_before_evict=None,
                                human_message_token_limit_before_evict=None, tools=FS_READ_TOOLS + FS_WRITE_TOOLS,
                                system_prompt=(
                                    "Files: /packs/ is pack config (writes save a DRAFT, never live config; read-only "
                                    "unless you build packs); /data/ is read-only data as of the clock (raw page text "
                                    "is withheld: you get the reader's facts); any other path is your scratch space "
                                    "for this thread. Reading a file is not evidence: cite ev- ids."))
