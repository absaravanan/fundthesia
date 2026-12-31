"""The clock: one notion of "now" per run, injected into every step and tool (HARNESS §3.2).

Live runs freeze ``as_of`` at run start, so every step sees the same instant. Replays
set ``as_of`` in the past; ``visible`` hides anything with ``available_at > as_of``
and drops undated items. Model-supplied dates are clamped (RC1).
"""

from __future__ import annotations

from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def parse_dt(value: Any) -> datetime | None:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return _aware(value)
    s = str(value).strip().replace("Z", "+00:00")
    try:
        return _aware(datetime.fromisoformat(s))
    except ValueError:
        try:
            return _aware(datetime.strptime(s[:10], "%Y-%m-%d"))
        except ValueError:
            return None


@dataclass(frozen=True)
class Clock:
    mode: str = "live"  # live | replay
    as_of: datetime = None  # type: ignore[assignment]
    window_days: int = 1
    capture_cutoff: datetime | None = None

    def __post_init__(self) -> None:
        if self.mode not in ("live", "replay", "historical", "retrospective"):
            raise ValueError(f"clock mode {self.mode!r}")
        if self.as_of is None:
            if self.mode in ("replay", "historical", "retrospective"):
                raise ValueError("a replay clock needs as_of")
            object.__setattr__(self, "as_of", datetime.now(timezone.utc))
        else:
            object.__setattr__(self, "as_of", _aware(self.as_of))
        if self.capture_cutoff is not None:
            object.__setattr__(self, "capture_cutoff", _aware(self.capture_cutoff))
        if self.mode == "retrospective" and self.capture_cutoff is None:
            raise ValueError("retrospective processing requires an explicit immutable capture cutoff")

    @classmethod
    def live(cls, window_days: int = 1) -> Clock:
        return cls(mode="live", window_days=window_days)

    @classmethod
    def replay(cls, as_of: datetime | str, window_days: int = 1) -> Clock:
        return cls(mode="replay", as_of=parse_dt(as_of), window_days=window_days)

    @property
    def is_replay(self) -> bool:
        return self.mode in ("replay", "historical", "retrospective")

    @classmethod
    def retrospective(cls, as_of: datetime | str, *, captured_at: datetime | str, window_days: int = 1) -> Clock:
        """Publication-time research using later captured bytes, never a historical knowledge claim."""
        return cls(mode="retrospective", as_of=parse_dt(as_of), capture_cutoff=parse_dt(captured_at), window_days=window_days)

    def window(self, days: int | None = None) -> tuple[datetime, datetime]:
        return self.as_of - timedelta(days=days if days is not None else self.window_days), self.as_of

    def _available(self, item: Any) -> datetime | None:
        def value(name):
            return item.get(name) if isinstance(item, dict) else getattr(item, name, None)
        if self.mode == "retrospective":
            return parse_dt(value("published_at"))
        if self.mode == "historical":
            from db.types import sha256

            archive = (value("meta") or {}).get("archive") or {}
            # An archive locator alone does not prove that this exact text was present then.
            if (archive.get("text_digest") != sha256(value("text") or "")
                    or not archive.get("url") or not archive.get("captured_at")):
                return None
            return parse_dt(archive["captured_at"])
        at = parse_dt(value("available_at"))
        if at is not None:
            return at
        return parse_dt(value("first_seen_at")) if self.mode == "live" else None

    def visible(self, item: Any) -> bool:
        at = self._available(item)
        if at is None:
            return not self.is_replay  # undated items are excluded from replays
        return at <= self.as_of

    def clamp(self, dt: datetime | str | None) -> datetime:
        """Clamp a (possibly model-supplied) date to as_of. None → as_of."""
        d = parse_dt(dt)
        if d is None or d > self.as_of:
            return self.as_of
        return d

    def to_dict(self) -> dict[str, Any]:
        result = {"mode": self.mode, "as_of": self.as_of.isoformat(), "window_days": self.window_days}
        if self.capture_cutoff is not None:
            result["capture_cutoff"] = self.capture_cutoff.isoformat()
        return result

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> Clock:
        return cls(mode=d.get("mode", "live"), as_of=parse_dt(d.get("as_of")), window_days=int(d.get("window_days", 1)),
                   capture_cutoff=parse_dt(d.get("capture_cutoff")))


CURRENT_CLOCK: ContextVar[Clock | None] = ContextVar("workflow_clock", default=None)
