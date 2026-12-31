"""Discovery from text: a cheap LLM reader names people/orgs, code keeps only verbatim quotes, candidates follow."""

from __future__ import annotations

import uuid
from datetime import timedelta

import pytest

from db.insight_models import Story, StoryItem
from db.kg_models import Candidate
from db.platform_models import Connection, SourceItem
from db.types import now
from db.workflow_models import ItemStage
from services.ingest import discovery_jobs as dj
from services.kg import register
from tests.helpers import put, seed_profiles

TEXT = ("Big news: Ada Example has left DeepMind to found Nova Research, a new lab. "
        "She joins Bob Sample, formerly at OpenAI, as co-founder.")
PROMPT = {"front": {"id": "discovery_mentions", "version": 1, "role": "triage", "schema": "DiscoveryMentions"},
          "text": "# system\nExtract.\n# user\nItem:\n{{item}}\n"}


def _seed(db, *, triaged=True):
    seed_profiles(db)
    put(db, "frontier", "prompt", "discovery_mentions", PROMPT)
    register.upsert_node(db, id="lab:deepmind", kind="lab", name="DeepMind", status="core")
    db.add(Connection(connection_id="c-blog", connector_type="rss", category="source", name="b", slug="c-blog",
                      config={}, secrets={}, meta={"entity": "lab:deepmind"}))
    db.flush()
    iid = str(uuid.uuid4())
    db.add(SourceItem(item_id=iid, connection_id="c-blog", connector_type="rss", stream="s", external_id="e1",
                      kind="article", url="https://blog.example/nova", title="Nova", text=TEXT, content_hash="h1",
                      first_seen_at=now() - timedelta(hours=3)))
    db.add(Story(id="st1", title="Nova", namespace="live:frontier"))
    db.flush()
    db.add(StoryItem(story_id="st1", item_id=iid))
    db.add(ItemStage(namespace="live:frontier", unit_kind="story", unit_id="st1", step="insights.triage",
                     status="done" if triaged else "dropped", updated_at=now()))
    db.commit()
    return iid


def _reply(req):
    return {"people": [
        {"name": "Ada Example", "org": "Nova Research", "role": "founder", "change": "founded",
         "quote": "Ada Example has left DeepMind to found Nova Research"},
        {"name": "Bob Sample", "org": "Nova Research", "role": "co-founder", "change": "joined",
         "quote": "Bob Sample was CTO at OpenAI"},  # not in the text: dropped
        {"name": "Ada", "change": "none", "quote": "Ada Example has left DeepMind"},  # single token: dropped
    ], "orgs": [
        {"name": "Nova Research", "kind": "lab", "quote": "to found Nova Research, a new lab"},
        {"name": "DeepMind", "kind": "lab", "quote": "has left DeepMind to found"},  # already registered
        {"name": "OpenAI", "kind": "other", "quote": "formerly at OpenAI"},  # other: ignored
    ]}


async def test_text_discovery_verifies_quotes_and_adds_candidates(db, fake_llm):
    iid = _seed(db)
    fake_llm.script = _reply
    out = await dj.text_candidates(pack="frontier")
    assert out["items"] == 1 and out["people"] == 1 and out["orgs"] == 1 and out["dropped"] == 2, out
    assert len(fake_llm.calls) == 1 and fake_llm.calls[0].model == "fake/cheap"  # triage-class profile
    db.expire_all()
    by = {(c.kind, c.name): c for c in db.query(Candidate).all()}
    assert set(by) == {("person", "Ada Example"), ("lab", "Nova Research")}
    ada = by[("person", "Ada Example")]
    assert ada.sources == ["text_mentions"] and ada.linked_entity == "lab:deepmind"
    assert ada.evidence[0]["url"] == "https://blog.example/nova"
    assert ada.evidence[0]["quote"] == "Ada Example has left DeepMind to found Nova Research"
    assert ada.features["talent_move"] and ada.features["text_change"] == "founded"
    # the item is read once per prompt version
    assert db.query(ItemStage).filter_by(unit_id=iid, step=dj.TEXT_STEP, status="done").count() == 1
    again = await dj.text_candidates(pack="frontier")
    assert again["items"] == 0 and len(fake_llm.calls) == 1


async def test_text_discovery_skips_untriaged_and_respects_cap(db, fake_llm):
    _seed(db, triaged=False)
    fake_llm.script = _reply
    assert (await dj.text_candidates(pack="frontier"))["items"] == 0
    assert (await dj.text_candidates(pack="frontier", max_items=0)) == {"skipped": "max_items=0"}
    # opt-in fallback to recent items of given kinds
    out = await dj.text_candidates(pack="frontier", fallback_kinds=("article",), max_items=1)
    assert out["items"] == 1
    assert len(fake_llm.calls) == 1


async def test_text_discovery_is_a_noop_when_llm_not_live(db, fake_llm, monkeypatch):
    _seed(db)
    monkeypatch.setenv("LLM_MODE", "cache_only")
    out = await dj.text_candidates(pack="frontier")
    assert out == {"skipped": "llm_mode=cache_only"} and not fake_llm.calls
    assert "text_mentions" in dj.SOURCES


@pytest.mark.parametrize("name,quote,ok", [("Ada Example", "and Ada Example joined", True),
                                           ("Ada Example", "someone joined", False),
                                           ("Nova Research", "Nova Research launched", True)])
def test_named_in(name, quote, ok):
    assert dj._named_in(name, quote) is ok


def test_pack_prompt_parses():
    import settings
    from services.llm.prompts import parse

    raw = (settings.PACKS_DIR / "frontier" / "prompts" / "discovery_mentions.md").read_text()
    _, front, text = raw.split("---", 2)
    import yaml
    p = parse({"front": yaml.safe_load(front), "text": text})
    assert p.role == "triage" and p.variables() == {"item"} and p.schema == "DiscoveryMentions"
