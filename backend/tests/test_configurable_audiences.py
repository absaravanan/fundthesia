"""Arbitrary audience IDs use workspace policy across routing and products."""
from datetime import datetime, timedelta, timezone

import pytest
from pydantic import ValidationError

from services.workspaces.audiences import reader_takes, sections
from services.workspaces.settings import AudienceDefinition


def test_custom_teams_share_renderers_without_requiring_builtin_ids():
    audiences = [AudienceDefinition(id="credit", name="Credit", presentation="investment").model_dump(),
                 AudienceDefinition(id="engineering", name="Engineering", presentation="technical").model_dump(),
                 AudienceDefinition(id="legal", name="Legal").model_dump()]
    takes = reader_takes(audiences, {"investment_take": "Review exposure", "adopt": "trial", "how_to_try": "Run evaluation"})
    assert takes == {"credit": {"what_it_means": "Review exposure"},
                     "engineering": {"adopt": "trial", "how_to_try": "Run evaluation"}, "legal": {}}
    assert sections(audiences[0])[0] == "Top call"
    assert sections(audiences[1])[0] == "What shipped"
    assert sections(audiences[2])[0] == "Findings"


@pytest.mark.parametrize("headings", [[], ["Same", "Same"], ["# heading"], ["line\nbreak"], [" "], ["x" * 101]])
def test_invalid_digest_headings_rejected(headings):
    with pytest.raises(ValidationError):
        AudienceDefinition(id="legal", name="Legal", digest_sections={"en": headings})


def test_digest_fallback_accepts_custom_headings_and_team_names():
    from services.insights.digests import code_digest
    lens = AudienceDefinition(id="legal", name="Legal", digest_sections={"en": ["Regulatory findings", "Review queue"]}).model_dump()
    pack = {"insights": [{"claim": "A regulation changed", "evidence": ["ev-source"]}]}
    body = code_digest(pack, audience="legal", language="en", definition=lens)
    assert "# Regulatory findings" in body and "# Review queue" in body
    assert "A regulation changed [ev-source]" in body
    assert "What shipped" not in body


def test_general_note_includes_workspace_types_and_obeys_configured_tier(db, monkeypatch):
    import services.workspaces.audiences as audiences
    from db.insight_models import Insight
    from services.insights.products.note import evidence_pack
    now = datetime.now(timezone.utc)
    for key, kind, tier in [("legal-high", "regulation", "high"), ("legal-low", "regulation", "low"), ("other-high", "release", "high")]:
        db.add(Insight(id=key, story_id=key, claim=key, type=kind, tier=tier, status="verified", available_at=now))
    db.flush()
    lens = AudienceDefinition(id="legal", name="Legal", minimum_tier="high").model_dump()
    monkeypatch.setattr(audiences, "definition", lambda *args: lens)
    pack = evidence_pack(db, audience="legal", start=now - timedelta(days=1), end=now)
    assert set(pack["insight_ids"]) == {"legal-high", "other-high"}
    lens["insight_types"] = ["regulation"]
    assert evidence_pack(db, audience="legal", start=now - timedelta(days=1), end=now)["insight_ids"] == ["legal-high"]


async def test_routing_visits_every_configured_team(monkeypatch):
    from contextlib import nullcontext
    from types import SimpleNamespace

    from services.insights import risk, steps
    from services.workspaces import runtime
    ids = ["legal", "engineering", "credit"]
    monkeypatch.setattr(runtime, "resolved_settings", lambda db: {"audiences": [{"id": key} for key in ids]})
    monkeypatch.setattr(steps.rules_mod, "evaluate", lambda *args: SimpleNamespace(first={"decision": "digest"}))
    async def review(*args, **kwargs):
        return SimpleNamespace(decisions={}, reasons={})
    monkeypatch.setattr(risk, "review", review)
    seen = []
    def decisions(db, **kwargs):
        seen.extend(kwargs["audiences"])
        return []
    monkeypatch.setattr(steps, "route_decisions", decisions)
    insight = SimpleNamespace(features={}, tier="high", type="regulation", change_kind="new", story_id="story")
    db = SimpleNamespace(get=lambda model, key: insight if key == "insight" else None)
    ctx = SimpleNamespace(session=lambda: nullcontext(db), params={}, namespace="test", run_id="run",
                          clock=SimpleNamespace(as_of=datetime.now(timezone.utc)),
                          view=SimpleNamespace(body=lambda *args: {}, list=lambda *args: []))
    assert await steps.route(ctx, ["insight"]) == []
    assert seen == ids
