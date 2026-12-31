"""Paper-author resolution: a name search returns namesakes, so a person's arXiv paper is attributed only when the
matching author resolves as the registered person (cases taken from the real 90-day arXiv backfill)."""

from __future__ import annotations

import re

from db.platform_models import SourceItem
from services.kg import resolve
from services.kg.paper_authors import _labs_in, attributable, resolve_item

PATTERNS = [(re.compile(r"(?<![A-Za-z0-9])Nemotron(?![A-Za-z0-9])"), "lab:nvidia_research"),
            (re.compile(r"(?<![A-Za-z0-9])DeepSeek(?![A-Za-z0-9])"), "lab:deepseek"),
            (re.compile(r"(?<![A-Za-z0-9])MiniMax(?![A-Za-z0-9])"), "lab:minimax")]


def _paper(title, authors, text=""):
    return SourceItem(item_id="it1", connector_type="arxiv", title=title, text=text, authors=authors, meta={})


def _person(pid, name, lab):
    return resolve.PersonRecord(id=pid, name=name, orgs={lab})


def test_lab_named_in_paper_confirms_the_author():
    p = _paper("Nemotron 3.5 Super: Open, Efficient MoE", ["A. Author", "Bryan Catanzaro"])
    r = resolve_item(p, _person("person:bryan_catanzaro", "Bryan Catanzaro", "lab:nvidia_research"),
                     patterns=PATTERNS, registered_by_name={})
    assert r["decision"] == "same" and r["orgs_found"] == ["lab:nvidia_research"]


def test_namesake_without_lab_evidence_is_not_attributed():
    p = _paper("Rethinking KV Cache Eviction for Agentic LLM Serving", ["Mark Chen", "Li Wei"])
    r = resolve_item(p, _person("person:mark_chen", "Mark Chen", "lab:openai"), patterns=PATTERNS,
                     registered_by_name={})
    assert r["decision"] != "same"  # "chen" is ambiguous: never auto-merged without a strong anchor
    other = resolve_item(_paper("X", ["Xi Chen"]), _person("person:mark_chen", "Mark Chen", "lab:openai"),
                         patterns=PATTERNS, registered_by_name={})
    assert other["decision"] == "drop" and other["reason"] == "no matching author name"


def test_lab_matching_is_case_sensitive_and_allows_hyphenated_names():
    assert _labs_in("DeepSeek-V4.1-Flash: KV cache compression", PATTERNS) == {"lab:deepseek"}
    assert _labs_in("a minimax game-theoretic bound", PATTERNS) == set()


def test_swapped_romanised_name_order_resolves():
    p = _paper("DeepSeek Elastic Compute", ["Wenfeng Liang"])
    r = resolve_item(p, _person("person:liang_wenfeng", "Liang Wenfeng", "lab:deepseek"), patterns=PATTERNS,
                     registered_by_name={})
    assert r["decision"] == "same"


def test_only_resolved_papers_are_attributed_to_the_channel_person():
    p = _paper("t", ["Mark Chen"])
    p.meta = {"author_resolution": {"person": "person:mark_chen", "decision": "queue"}}
    assert not attributable(p, "person:mark_chen")
    p.meta = {"author_resolution": {"person": "person:mark_chen", "decision": "same"}}
    assert attributable(p, "person:mark_chen")
    assert attributable(SourceItem(connector_type="rss", meta={}), "lab:openai")  # other sources unchanged
