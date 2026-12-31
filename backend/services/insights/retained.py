"""Point-in-time row projections using database-captured workspace history."""
from types import SimpleNamespace

from services.workflow.clock import parse_dt


def at(row, cutoff):
    if row is None:
        return None
    entries = getattr(row, "history", None)
    if not isinstance(entries, list):
        return None
    choices = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        stamp = parse_dt(entry.get("at"))
        state = entry.get("state")
        if stamp is None or stamp > cutoff or not isinstance(state, dict):
            continue
        if state.get("workspace_id") != row.workspace_id or state.get("id") != row.id:
            continue
        choices.append((stamp, state))
    if not choices:
        return None
    _, data = max(choices, key=lambda value: value[0])
    data = dict(data)
    for key in ("created_at", "recorded_at", "superseded_at", "valid_from", "valid_to", "available_at", "published_at"):
        if key in data:
            data[key] = parse_dt(data[key])
    return SimpleNamespace(**data)


def active(edge, cutoff):
    return (edge is not None and edge.recorded_at <= cutoff
        and (edge.superseded_at is None or edge.superseded_at > cutoff)
        and (edge.valid_from is None or edge.valid_from <= cutoff)
        and (edge.valid_to is None or edge.valid_to > cutoff))
