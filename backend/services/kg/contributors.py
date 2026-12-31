"""Contributor assessment dispatches to the configured model-owned research path.

In LLM mode, public activity is evidence for a model decision; counts do not
establish employment or importance. Model failures remain pending. The formula
and proxy checks below describe the retained legacy implementation only.

Legacy contributor scores: who inside a tracked lab is "key", computed from data (register rules (a) and (c)).

Rules (``research/08_register.md``):

* (a) **founder or lead**: a registered person with a current affiliation to the lab (the curated seed).
* (c) **top-decile output**: a person in the top 10% of a lab's recent public engineering output, measured on the
  lab's own GitHub organisations from the ``github/contributors`` stream (per-repo commit counts over 365 days).

Output for a person at a lab is ``Σ_repo commits × log2(2 + stars)``: commits count the work, and the repo's stars
weight it by how much that repo matters outside the lab, so 40 commits to a 30k-star inference engine outrank 400 to an
internal test repo. ``output_share`` is the person's share of the lab's total; ``output_rank_pct`` is the rank
percentile inside the lab (0 = top). ``key`` = (a) or ((c) and active in the last 180 days and ≥ 3 commits). Bots
and organisation accounts are excluded. Rules (b) card contributors and (d) alumni need sources that are not ingested
yet and stay ``False``; the score says so rather than guessing.

GitHub logins that match a registered identity score as that person; the rest score as ``gh:<login>`` and, when key,
become ``register_candidates`` (kind ``person``) with the repos and commit counts as evidence, so the register agent
or an operator can promote them. Deterministic and free: no model call.

:func:`validate` checks the score against a proxy it never sees: whether a lab's top-scored contributors commit to the
repositories that our extraction later turned into insights, compared with the lab's contributors as a whole.
"""

from __future__ import annotations

import math
import re
from collections import defaultdict
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from db.data_models import Evidence
from db.insight_models import Insight
from db.kg_models import Affiliation, Channel, ContributorScore, Identity, Node
from db.platform_models import SourceItem
from db.types import now
from services.kg import discovery

FORMULA = "commits*log2(2+stars)/v1"
TOP_DECILE = 0.10
ACTIVE_DAYS = 180
MIN_COMMITS = 3
GH_REPO = re.compile(r"github\.com/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)")


# Automation accounts that GitHub reports as type "User" (found on the real backfill: actions-user, claude,
# qwencoder, mistral-vibe). A pattern list, not a model: it is reviewable and errs towards dropping service accounts.
AUTOMATION = re.compile(r"(\[bot\]|-bot$|^bot-|^actions-user$|^github-actions|^dependabot|^renovate|^claude$|"
                        r"^copilot|^codex$|^qwencoder$|-vibe$|^mistral-vibe|release|^ci-|-ci$|automation)", re.I)
# Lab staff markers in logins (an independent validation proxy only, never a score input).
STAFF = {"lab:openai": ("-oai", "openai"), "lab:anthropic": ("anthropic", "-ant"), "lab:mistral": ("mstrl", "mistral"),
         "lab:google_deepmind": ("deepmind", "-gdm"), "lab:meta_ai": ("meta", "fb"), "lab:qwen": ("qwen",),
         "lab:deepseek": ("deepseek", "ds-"), "lab:xai": ("xai",), "lab:sakana": ("sakana",), "lab:moonshot": ("moonshot", "kimi")}


def _is_bot(c: dict[str, Any]) -> bool:
    login = c.get("login") or ""
    return c.get("type") not in (None, "User") or bool(AUTOMATION.search(login))


def _latest_std(db: Session, stream: str, *, as_of: datetime | None = None) -> dict[str, tuple[str, dict]]:
    """Newest record per repo for a GitHub stream → {full_name: (connection_id, std)}."""
    out: dict[str, tuple[str, dict, datetime]] = {}
    rows = db.execute(select(SourceItem.connection_id, SourceItem.std, SourceItem.fetched_at).where(
        SourceItem.connector_type == "github", SourceItem.stream == stream,
        SourceItem.fetched_at <= (as_of or now()))).all()
    for conn, std, fetched in rows:
        repo = (std or {}).get("repo") or (std or {}).get("full_name")
        if repo and (repo not in out or fetched > out[repo][2]):
            out[repo] = (conn, std, fetched)
    return {k: (v[0], v[1]) for k, v in out.items()}


def collect(db: Session, *, as_of: datetime | None = None) -> dict[str, Any]:
    """Per (login, lab) output from the latest contributor stats of every tracked lab repo."""
    as_of = as_of or now()
    lab_of_conn = {c: n for c, n in db.execute(select(Channel.connection_id, Channel.node_id).where(
        Channel.connection_id.is_not(None), Channel.connector_type == "github")).all()}
    stars = {repo: int((std or {}).get("stars") or 0) for repo, (_, std) in _latest_std(db, "repos", as_of=as_of).items()}
    output: dict[tuple[str, str], dict[str, Any]] = defaultdict(lambda: {"output": 0.0, "commits": 0, "repos": {},
                                                                         "last_week": None})
    for repo, (conn, std) in _latest_std(db, "contributors", as_of=as_of).items():
        lab = lab_of_conn.get(conn)
        if not lab:
            continue
        weight = math.log2(2 + stars.get(repo, 0))
        for c in std.get("contributors") or []:
            if _is_bot(c) or not c.get("login") or not c.get("commits"):
                continue
            row = output[(c["login"], lab)]
            row["output"] += c["commits"] * weight
            row["commits"] += c["commits"]
            row["repos"][repo] = c["commits"]
            lw = c.get("last_week")
            if lw and (row["last_week"] is None or lw > row["last_week"]):
                row["last_week"] = lw
    return {"output": dict(output), "stars": stars}


def _legacy_compute(db: Session, *, as_of: datetime | None = None, candidates: bool = True) -> dict[str, Any]:
    """Recompute every contributor score for the workspace (full replace) and file key unregistered people as
    register candidates. Returns counts and the top contributors per lab."""
    as_of = as_of or now()
    data = collect(db, as_of=as_of)
    gh_person = {h.lower(): n for h, n in db.execute(select(Identity.handle, Identity.node_id).where(
        Identity.platform == "github", Identity.superseded_at.is_(None))).all()}
    person_ids = set(db.execute(select(Node.id).where(Node.kind == "person")).scalars())
    leads: dict[tuple[str, str], bool] = {}
    for a in db.execute(select(Affiliation).where(Affiliation.superseded_at.is_(None))).scalars():
        current = a.valid_to is None or a.valid_to > as_of
        if a.person_id in person_ids and current:
            leads[(a.person_id, a.org_id)] = True

    by_lab: dict[str, list[tuple[str, dict]]] = defaultdict(list)
    for (login, lab), row in data["output"].items():
        pid = gh_person.get(login.lower(), f"gh:{login}")
        by_lab[lab].append((pid, {**row, "login": login}))
    active_since = (as_of - timedelta(days=ACTIVE_DAYS)).date()
    rows: dict[tuple[str, str], ContributorScore] = {}
    summary: dict[str, Any] = {"labs": {}, "people": 0, "key": 0, "candidates": 0, "formula": FORMULA}
    for lab, people in by_lab.items():
        total = sum(r["output"] for _, r in people) or 1.0
        ranked = sorted(people, key=lambda p: -p[1]["output"])
        n = len(ranked)
        for i, (pid, r) in enumerate(ranked):
            rank_pct = round(i / n, 4) if n > 1 else 0.0
            active = bool(r["last_week"]) and date.fromisoformat(r["last_week"][:10]) >= active_since
            top = rank_pct < TOP_DECILE and active and r["commits"] >= MIN_COMMITS
            lead = leads.get((pid, lab), False)
            rows[(pid, lab)] = ContributorScore(person_id=pid, lab_id=lab, founder_or_lead=lead, card_contributor=False,
                                                output_share=round(r["output"] / total, 5), output_rank_pct=rank_pct,
                                                alumni_12m=False, key=lead or top, computed_at=as_of)
            if top and pid.startswith("gh:") and candidates:
                repos = sorted(r["repos"].items(), key=lambda kv: -kv[1])[:5]
                c = discovery.add_candidate(
                    db, kind="person", name=r["login"], source="github_top_contributor", linked_entity=lab,
                    evidence={"rule": "c: top-decile output", "lab": lab, "repos": dict(repos),
                              "rank_pct": rank_pct, "last_week": r["last_week"]},
                    features={"recent_output": min(r["commits"] / 20, 5), "github": r["login"],
                              "output_share": round(r["output"] / total, 4), "touches_exposure": False})
                summary["candidates"] += int(c is not None)
        summary["labs"][lab] = {"contributors": n, "key": sum(1 for (p, l), s in rows.items() if l == lab and s.key),
                                "top": [{"person": p, "share": round(r["output"] / total, 3), "commits": r["commits"]}
                                        for p, r in ranked[:5]]}
    # Leaders without GitHub output still get their rule-(a) row, so "key" covers both rules.
    for (pid, lab), _ in leads.items():
        if (pid, lab) not in rows and db.get(Node, lab) is not None:
            rows[(pid, lab)] = ContributorScore(person_id=pid, lab_id=lab, founder_or_lead=True, card_contributor=False,
                                                output_share=0.0, output_rank_pct=None, alumni_12m=False, key=True,
                                                computed_at=as_of)
    db.execute(delete(ContributorScore))
    db.add_all(rows.values())
    db.flush()
    summary["people"] = len(rows)
    summary["key"] = sum(1 for s in rows.values() if s.key)
    return summary


async def compute_async(db: Session, *, as_of: datetime | None = None, candidates: bool = True) -> dict[str, Any]:
    """Configured model assessment; legacy packs retain their original explicitly configured behaviour."""
    from services.kg.semantic import enabled
    if enabled(db):
        from services.kg.contributor_assessment import assess
        return await assess(db, as_of=as_of, candidates=candidates)
    return _legacy_compute(db, as_of=as_of, candidates=candidates)


def compute(db: Session, *, as_of: datetime | None = None, candidates: bool = True) -> dict[str, Any]:
    import asyncio
    return asyncio.run(compute_async(db, as_of=as_of, candidates=candidates))


def validate(db: Session, *, k: int = 10) -> dict[str, Any]:
    """Proxy check: among each lab's top-k scored GitHub contributors, the share who commit to a repo that one of our
    insights cites, versus that share among all the lab's contributors (the base rate). Lift > 1 means the score
    finds the people behind what we later judged worth reporting; the score never sees insights."""
    cited: set[str] = set()
    ev_ids = {e for (ids,) in db.execute(select(Insight.evidence_ids).where(
        Insight.status.in_(("verified", "caveated", "published")))) for e in ids or []}
    for (url,) in db.execute(select(Evidence.url).where(Evidence.id.in_(ev_ids or [""]), Evidence.url.is_not(None))):
        for m in GH_REPO.finditer(url):
            cited.add(m.group(1).rstrip(".").lower())
    data = collect(db)["output"]
    by_lab: dict[str, list[tuple[float, bool]]] = defaultdict(list)
    for (_, lab), r in data.items():
        by_lab[lab].append((r["output"], any(repo.lower() in cited for repo in r["repos"])))
    labs, top_hits, top_n, all_hits, all_n = {}, 0, 0, 0, 0
    for lab, rows in by_lab.items():
        if not any(hit for _, hit in rows):
            continue  # no insight cites this lab's repos: nothing to validate against
        ranked = sorted(rows, key=lambda r: -r[0])
        top = ranked[:k]
        labs[lab] = {"top_k_hit_rate": round(sum(h for _, h in top) / len(top), 3),
                     "base_rate": round(sum(h for _, h in rows) / len(rows), 3), "contributors": len(rows)}
        top_hits, top_n = top_hits + sum(h for _, h in top), top_n + len(top)
        all_hits, all_n = all_hits + sum(h for _, h in rows), all_n + len(rows)
    top_rate = top_hits / top_n if top_n else None
    base = all_hits / all_n if all_n else None
    # Second proxy: a key contributor should be lab staff rather than an outside contributor. Logins that carry the
    # lab's own marker ("-oai", "anthropic", "mstrl") are a conservative staff label the score never sees.
    staff_top = staff_all = n_top = n_all = 0
    for lab, marks in STAFF.items():
        rows = sorted(((r["output"], login) for (login, l), r in data.items() if l == lab), key=lambda r: -r[0])
        if not rows:
            continue
        is_staff = [any(m in login.lower() for m in marks) for _, login in rows]
        cut = max(1, math.ceil(len(rows) * TOP_DECILE))
        staff_top, n_top = staff_top + sum(is_staff[:cut]), n_top + cut
        staff_all, n_all = staff_all + sum(is_staff), n_all + len(rows)
    s_top = staff_top / n_top if n_top else None
    s_all = staff_all / n_all if n_all else None
    return {"insight_repos": {"k": k, "cited_repos": len(cited), "labs": labs,
                              "top_k_hit_rate": round(top_rate, 3) if top_rate is not None else None,
                              "base_rate": round(base, 3) if base is not None else None,
                              "lift": round(top_rate / base, 2) if top_rate is not None and base else None},
            "staff_marker": {"top_decile_rate": round(s_top, 3) if s_top is not None else None,
                             "base_rate": round(s_all, 3) if s_all is not None else None,
                             "lift": round(s_top / s_all, 2) if s_top is not None and s_all else None,
                             "top_decile_n": n_top, "contributors": n_all}}
