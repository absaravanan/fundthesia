"""Legacy contributor compatibility: bots excluded, star-weighted output ranked inside each lab, top decile
keyed only when active, unregistered key people filed as register candidates, and leaders keyed by rule (a)."""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy import select

from db.kg_models import Candidate, ContributorScore
from db.types import now
from services.kg import contributors


def test_automation_accounts_are_not_people():
    for login in ("github-actions[bot]", "actions-user", "claude", "qwencoder", "mistral-vibe", "release-please"):
        assert contributors._is_bot({"login": login, "type": "User"})
    assert contributors._is_bot({"login": "anthropic", "type": "Organization"})
    assert not contributors._is_bot({"login": "bryan-anthropic", "type": "User"})


def test_compute_ranks_inside_each_lab_and_files_candidates(frontier, monkeypatch):
    db = frontier
    recent = (now() - timedelta(days=10)).date().isoformat()
    stale = (now() - timedelta(days=400)).date().isoformat()

    def row(output, commits, last_week, repos):
        return {"output": output, "commits": commits, "last_week": last_week, "repos": repos}

    output = {(f"dev{i}", "lab:openai"): row(10.0 - i * 0.1, 5, recent, {"openai/small": 5}) for i in range(19)}
    output[("star-dev", "lab:openai")] = row(500.0, 40, recent, {"openai/codex": 40})
    output[("old-dev", "lab:anthropic")] = row(900.0, 300, stale, {"anthropics/sdk": 300})
    output[("new-dev", "lab:anthropic")] = row(10.0, 4, recent, {"anthropics/sdk": 4})
    monkeypatch.setattr(contributors, "collect", lambda db, as_of=None: {"output": output, "stars": {}})

    out = contributors._legacy_compute(db)
    db.flush()
    scores = {(s.person_id, s.lab_id): s for s in db.execute(select(ContributorScore)).scalars()}
    star = scores[("gh:star-dev", "lab:openai")]
    assert star.key and star.output_rank_pct == 0.0 and star.output_share > 0.7
    assert not scores[("gh:dev5", "lab:openai")].key  # below the top decile
    assert not scores[("gh:old-dev", "lab:anthropic")].key  # top output, but inactive for > 180 days
    assert out["labs"]["lab:openai"]["top"][0]["person"] == "gh:star-dev"
    cand = db.execute(select(Candidate).where(Candidate.kind == "person", Candidate.name == "star-dev")).scalar_one()
    assert cand.linked_entity == "lab:openai" and cand.evidence[-1]["repos"] == {"openai/codex": 40}
    leaders = [s for s in scores.values() if s.founder_or_lead]
    assert leaders and all(s.key for s in leaders)  # rule (a) from the seeded affiliations
