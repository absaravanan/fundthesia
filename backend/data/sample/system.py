"""System / operator sample data: runs, schedules, tasks, ops, quality, filtered, register inbox.

Covers the pages under ``ui/src/pages/system`` (Runs, Run, Schedules, Tasks, Ops, Quality, Filtered, Register) and
``/api/intel/experiments``:

* workflow runs ``smp_run_01``..``smp_run_08`` are succeeded ``frontier.events`` runs (the intel area cites them from
  insights); ``smp_run_09``.. add a running, failed, interrupted, replay and cancelled run plus deep dives, morning
  notes, digests and reviews, each with a real step DAG (fan-out children), LLM calls, unit ledger and drops;
* schedules for the pack presets and connector syncs with 7-30 days of fire history, one failing, one paused,
  one missed fire; dead letters; background tasks with notifications;
* connections with health, connector runs, cursors and items (coverage), budgets and budget events, platform alerts,
  notifications, outbox, coverage gaps, repair requests;
* eval runs, scorecards, trials, gold labels, model benchmarks, experiment cards, suppression log;
* register candidates and the resolution queue.

Deliberately not written: ``ops_heartbeats`` (a seeded beat goes stale after 15 minutes and the watchdog would then
report a dead worker forever) and ``job_idempotency`` (no page reads it).
"""

from __future__ import annotations

import hashlib
import math
import random
import shutil
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import delete, select

from db.background_models import BackgroundTask, TaskNotification
from db.data_models import CoverageGap, ExperimentCard, ModelBenchmark, Outbox
from db.eval_models import EvalRun, GoldLabel, Scorecard, Trial
from db.insight_models import Insight, SuppressionLog
from db.kg_models import Candidate, ResolutionQueueItem
from db.llm_models import Budget, BudgetEvent, LLMCall
from db.platform_models import (
    Connection,
    ConnectorRun,
    DeadLetter,
    Notification,
    NotificationReceipt,
    PlatformAlert,
    RepairRequest,
    Schedule,
    ScheduleRun,
    SourceCursor,
    SourceItem,
)
from db.workflow_models import ItemStage, StepRun, WorkflowRun

SEED = 20261115
DEMO_USER = "demo-user"

# $ per million tokens (in, out): list prices used by the gateway's price table
PRICES = {
    "openai/gpt-5-mini": (0.25, 2.0),
    "openai/gpt-5-nano": (0.05, 0.4),
    "openai/gpt-5.2": (1.25, 10.0),
    "anthropic/claude-sonnet-5-5": (3.0, 15.0),
    "google/gemini-3-pro": (2.0, 12.0),
}
ROLE_MODEL = {"triage": "openai/gpt-5-mini", "extract": "anthropic/claude-sonnet-5-5",
              "writer": "anthropic/claude-sonnet-5-5", "orchestrator": "anthropic/claude-sonnet-5-5",
              "judge_a": "openai/gpt-5.2", "judge_b": "google/gemini-3-pro", "cheap": "openai/gpt-5-nano"}

PRESETS = {
    "events": "frontier/frontier.events@1",
    "deep_dive": "frontier/deep_dive@1",
    "morning": "frontier/frontier.morning_note@1",
    "digest_ai": "frontier/frontier.weekly_digest_ai@1",
    "digest_pm": "frontier/frontier.weekly_digest_pm@1",
    "reviews": "frontier/frontier.weekly_reviews@1",
}

HEADLINES = [
    "OpenAI previews a cheaper reasoning tier for the API",
    "Anthropic signs a multi-GW capacity agreement with a neocloud",
    "DeepSeek posts an open-weight MoE checkpoint under MIT licence",
    "Google DeepMind publishes a long-context retrieval benchmark",
    "Mistral raises a new round led by sovereign funds",
    "Qwen ships a 32B coder model with tool-use fine-tune",
    "xAI files for additional data-centre power in Memphis",
    "Meta AI releases a Llama safety eval harness on GitHub",
    "Thinking Machines Lab hires two senior post-training researchers",
    "SSI opens a Tel Aviv office, job posts show inference team",
    "Hugging Face trending: small reasoning distills dominate the week",
    "Microsoft AI expands in-house model training cluster",
    "NVIDIA Research paper on FP4 training stability",
    "Moonshot AI cuts API prices by 40% for long context",
    "Zhipu AI prepares a Hong Kong listing, prospectus filed",
    "Poolside announces a code model trained on synthetic RL data",
    "Reflection AI raises at a higher valuation, adds compute partner",
    "Black Forest Labs launches a video model API",
    "Amazon AGI team reorganised under a new lead",
    "Sakana AI publishes evolutionary model-merging results",
    "Anthropic updates its responsible scaling policy thresholds",
    "OpenAI changes rate limits for enterprise tier",
    "IREN discloses new contract terms in an 8-K",
    "Periodic Labs opens a materials-science lab partnership",
    "Baidu ERNIE pricing page drops input token price",
    "Cohere-style enterprise RAG product launched by a stealth team",
    "Tencent Hunyuan open-sources a 3D generation model",
    "ByteDance Seed paper on test-time scaling for agents",
    "MiniMax ships a speech model with voice cloning safeguards",
    "Aleph Alpha pivots towards sovereign deployment tooling",
]
NOISE_REASONS = [
    ("prefilter", "blocked keyword", {"keyword": "webinar"}),
    ("prefilter", "press-release aggregator domain", {"domain": "prnewswire.com"}),
    ("prefilter", "non-English post without translation", {"lang": "ko"}),
]
TRIAGE_DROPS = [("noise", "marketing recap of an older launch"), ("routine", "routine changelog entry, no capability change"),
                ("noise", "opinion thread without new facts"), ("routine", "minor SDK patch release")]
VERIFY_DROPS = [("t2_number_drift", "number not supported by evidence"),
                ("t2_quote_not_verbatim", "quote not found verbatim in the source"),
                ("t1_no_citation", "claim has no verified citation"),
                ("t2_future_date", "date in the future relative to the source")]
GATE_DROPS = [("gates:g3", "near-duplicate of a covered story"), ("gates:g1", "no verified citation"),
              ("gates:g2", "extraction abstained"), ("gates:g4", "outside the window")]
JUDGE_DROPS = [("t3_overclaim", "claim overstates what the filing says"),
               ("t3_unsupported_causality", "causal link not in the evidence")]
ALERT_CLAMPS = [("quiet_hours", "alert → held until 07:00"), ("daily_cap", "alert → digest (daily cap reached)"),
                ("risk_downgrade", "alert → digest (single social source)")]
FIXTURE_INSIGHTS = ["ins_a434acf2d9894b56", "ins_c816058128094c97", "ins_4e1eae59ad344251", "ins_1ad71b96c87f44bc",
                    "ins_523e2e6a27ff44ae"]

CONNECTIONS = [
    # id suffix, type, name, entity, status, enabled, last success (h ago), last item (h ago), quiet_after_h, items, share
    ("openai_news", "rss", "OpenAI news", "lab:openai", "healthy", True, 0.4, 20, 168, 26, 0.96,
     {"feeds": ["https://openai.com/news/rss.xml"]}),
    ("anthropic_news", "crawl", "Anthropic newsroom", "lab:anthropic", "healthy", True, 0.3, 30, 168, 22, 0.95,
     {"index_urls": ["https://www.anthropic.com/news"]}),
    ("deepmind_blog", "crawl", "Google DeepMind blog", "lab:google_deepmind", "healthy", True, 0.5, 52, 336, 18, 0.89,
     {"index_urls": ["https://deepmind.google/discover/blog/"]}),
    ("mistral_blog", "crawl", "Mistral AI news", "lab:mistral", "degraded", True, 2.5, 230, 168, 9, 0.88,
     {"index_urls": ["https://mistral.ai/news"]}),
    ("anthropic_pricing", "page_diff", "Anthropic pricing page", "lab:anthropic", "healthy", True, 1.2, 400, None, 4, 1.0,
     {"pages": [{"url": "https://www.anthropic.com/pricing", "label": "Anthropic pricing"}]}),
    ("arxiv", "arxiv", "arXiv cs.CL / cs.LG", "lab:openai", "healthy", True, 3.1, 5, 72, 48, 0.42,
     {"categories": ["cs.CL", "cs.LG"], "max_results": 200}),
    ("hf_orgs", "huggingface", "Hugging Face lab orgs", "lab:qwen", "healthy", True, 0.9, 7, 72, 30, 0.83,
     {"orgs": ["Qwen", "deepseek-ai", "mistralai", "meta-llama"]}),
    ("github", "github", "GitHub lab repos", "lab:meta_ai", "healthy", True, 1.6, 11, 168, 20, 0.75,
     {"repos": ["meta-llama/llama-models", "openai/openai-python", "anthropics/anthropic-sdk-python"]}),
    ("x_researchers", "x", "X: lab researchers list", "lab:xai", "failing", True, 31.0, 31, 48, 25, 0.64,
     {"list_id": "1700000000000000000"}),
    ("edgar", "edgar", "SEC EDGAR filings (holdings)", None, "healthy", True, 0.8, 14, None, 12, 0.58,
     {"ciks": ["0001878848", "0001045810"], "forms": ["8-K", "10-Q", "S-1"]}),
    ("jobs", "job_board", "Lab job boards", "lab:anthropic", "untested", False, None, None, 336, 0, 0.0,
     {"boards": ["greenhouse:anthropic", "ashby:openai"]}),
    ("bluesky", "bluesky", "Bluesky: HF and open-model accounts", "lab:hugging_face", "healthy", True, 0.2, 2, 48, 14, 0.71,
     {"handles": ["huggingface.bsky.social"]}),
]
ITEM_KIND = {"rss": "article", "crawl": "article", "page_diff": "page_change", "arxiv": "paper", "huggingface": "model",
             "github": "release", "x": "tweet", "edgar": "filing", "bluesky": "post", "job_board": "job_posted"}

# (tables, pk column) to clear; children first
_CLEAR = [
    (TaskNotification, TaskNotification.id), (BackgroundTask, BackgroundTask.id),
    (BudgetEvent, BudgetEvent.id), (Budget, Budget.id), (LLMCall, LLMCall.id),
    (SuppressionLog, SuppressionLog.id), (StepRun, StepRun.id), (ScheduleRun, ScheduleRun.run_id),
    (WorkflowRun, WorkflowRun.id), (Schedule, Schedule.schedule_id), (DeadLetter, DeadLetter.dead_letter_id),
    (ConnectorRun, ConnectorRun.run_id), (SourceCursor, SourceCursor.connection_id), (SourceItem, SourceItem.item_id),
    (Connection, Connection.connection_id), (PlatformAlert, PlatformAlert.alert_id),
    (NotificationReceipt, NotificationReceipt.notification_id), (Notification, Notification.notification_id),
    (Outbox, Outbox.id), (CoverageGap, CoverageGap.id), (RepairRequest, RepairRequest.request_id),
    (EvalRun, EvalRun.id), (Scorecard, Scorecard.id), (GoldLabel, GoldLabel.id), (Trial, Trial.id),
    (ExperimentCard, ExperimentCard.id), (ModelBenchmark, ModelBenchmark.id),
    (Candidate, Candidate.id), (ResolutionQueueItem, ResolutionQueueItem.id),
]


def _h(*parts: Any, n: int = 16) -> str:
    return hashlib.sha256("|".join(map(str, parts)).encode()).hexdigest()[:n]


def _task_root():
    from services.background.runner import data_root

    return data_root() / "tasks"


def clear(db) -> None:
    db.execute(delete(ItemStage).where(ItemStage.unit_id.like("smp%")))
    db.execute(delete(ItemStage).where(ItemStage.run_id.like("smp%")))
    for model, col in _CLEAR:
        db.execute(delete(model).where(col.like("smp%")))
    try:
        root = _task_root()
        if root.exists():
            for d in root.glob("smp_*"):
                shutil.rmtree(d, ignore_errors=True)
    except OSError:
        pass


class _Seeder:
    def __init__(self, db, now: datetime):
        self.db, self.now, self.rng = db, now, random.Random(SEED)
        self.runs: list[WorkflowRun] = []
        self.steps: list[StepRun] = []
        self.calls: list[LLMCall] = []
        self.stages: list[ItemStage] = []
        self.sups: list[SuppressionLog] = []
        self.n = {"step": 0, "llm": 0, "sup": 0}

    # -- helpers -------------------------------------------------------------------------------------------------
    def ago(self, days: float = 0, hours: float = 0, minutes: float = 0) -> datetime:
        return self.now - timedelta(days=days, hours=hours, minutes=minutes)

    def _id(self, kind: str) -> str:
        self.n[kind] += 1
        return f"smp_{kind}_{self.n[kind]:05d}"

    def call(self, *, ts: datetime, role: str, prompt: str, tin: int, tout: int, run: WorkflowRun | None = None,
             step: str | None = None, agent: str | None = None, source: str | None = None, model: str | None = None,
             outcome: str = "ok", error: str | None = None, latency: int | None = None, unit: str | None = None,
             cache: bool | None = None) -> LLMCall:
        r = self.rng
        model = model or ROLE_MODEL[role]
        cache = (r.random() < 0.14) if cache is None else cache
        pin, pout = PRICES[model]
        cost = 0.0 if (cache or outcome == "error") else round(tin * pin / 1e6 + tout * pout / 1e6, 6)
        c = LLMCall(id=self._id("llm"), ts=ts, role=role, model=model, family=model.split("/")[0], prompt_ref=prompt,
                    settings={"temperature": 0, "max_output_tokens": 3000 if role == "extract" else 1500},
                    input_tokens=tin, output_tokens=0 if outcome == "error" else tout,
                    cached_tokens=tin if cache else int(tin * r.uniform(0, 0.4)),
                    reasoning_tokens=int(tout * r.uniform(0.2, 1.2)) if "gpt-5" in model else 0,
                    cost_usd=cost, cost_source="price_table" if cost else "none",
                    latency_ms=latency if latency is not None else (r.randint(40, 120) if cache else r.randint(1800, 14000)),
                    cache_hit=cache, outcome=outcome, error=error,
                    workflow=run.preset if run else None, run_id=run.id if run else None, step=step, agent=agent,
                    source=source, unit_id=unit, trace_id=_h("trace", self.n["llm"], n=32),
                    cache_key=_h("ck", prompt, tin, n=32))
        self.calls.append(c)
        return c

    def step(self, run: WorkflowRun, name: str, kind: str, start: datetime, ms: int, *, status: str = "succeeded",
             i: int = 0, o: int = 0, abstained: int = 0, dropped: int = 0, cost: float = 0.0, error: str | None = None,
             detail: dict | None = None, fan: int | None = None, attempts: int = 1, open_end: bool = False) -> StepRun:
        s = StepRun(id=self._id("step"), run_id=run.id, step=name, kind=kind, fan_index=fan, status=status,
                    items_in=i, items_out=o, abstained=abstained, dropped=dropped, cost_usd=round(cost, 6),
                    attempts=attempts, error=error, trace_id=_h("st", run.id, name, fan, n=32),
                    detail={**(detail or {}), "ms": ms}, started_at=start,
                    ended_at=None if open_end else start + timedelta(milliseconds=ms))
        self.steps.append(s)
        return s

    def sup(self, run: WorkflowRun, at: datetime, unit_kind: str, unit_id: str, step: str, rule: str, reason: str,
            detail: dict | None = None, audience: str | None = None) -> None:
        rescued = self.rng.random() < 0.07
        self.sups.append(SuppressionLog(id=self._id("sup"), unit_kind=unit_kind, unit_id=unit_id, step=step, rule=rule,
                                        reason=reason, detail={**(detail or {}), "sample": True}, audience=audience,
                                        run_id=run.id, rescued_by=f"user:{DEMO_USER}" if rescued else None,
                                        rescued_at=at + timedelta(hours=self.rng.uniform(2, 30)) if rescued else None,
                                        created_at=at))

    def new_run(self, rid: str, preset: str, start: datetime, *, trigger: str, status: str, clock: dict | None = None,
                params: dict | None = None, triggered_by: str | None = None, schedule_run_id: str | None = None) -> WorkflowRun:
        window = {"events": 1, "deep_dive": 30, "morning": 1}.get(next(k for k, v in PRESETS.items() if v == preset), 7)
        r = WorkflowRun(
            id=rid, preset=preset, status=status, trigger=trigger, triggered_by=triggered_by,
            schedule_run_id=schedule_run_id, params=params or {},
            clock=clock or {"mode": "live", "as_of": start.isoformat(), "window_days": window},
            fingerprint=_h("fp", preset, rid), cost_usd=0.0, started_at=start, created_at=start - timedelta(seconds=2),
            pins={"config": {f"frontier/preset/{preset.split('/')[1].split('@')[0]}": 1, "frontier/rules/gates": 1,
                             "frontier/rules/materiality": 1, "frontier/rules/routing": 1,
                             "frontier/rules/prefilter": 1, "frontier/prompt/triage": 1,
                             "frontier/prompt/news_reader": 1, "_global/model_profile/extract": 2,
                             "_global/model_profile/triage": 2, "_global/model_profile/judge_a": 2},
                  "models": {"triage": ROLE_MODEL["triage"], "extract": ROLE_MODEL["extract"],
                             "judge": ROLE_MODEL["judge_a"], "writer": ROLE_MODEL["writer"]},
                  "code": "git:" + _h("code", n=12), "sample": True})
        self.runs.append(r)
        return r

    def close(self, run: WorkflowRun, end: datetime | None, error: str | None = None, output: dict | None = None) -> None:
        run.cost_usd = round(sum(s.cost_usd for s in self.steps if s.run_id == run.id and s.fan_index is None), 6)
        run.ended_at, run.error, run.output = end, error, output

    # -- frontier.events ---------------------------------------------------------------------------------------------
    def events_run(self, rid: str, start: datetime, *, status: str = "succeeded", trigger: str = "schedule",
                   stop: str | None = None, error: str | None = None, clock: dict | None = None,
                   params: dict | None = None, triggered_by: str | None = None, schedule_run_id: str | None = None,
                   ) -> WorkflowRun:
        r = self.rng
        run = self.new_run(rid, PRESETS["events"], start, trigger=trigger, status=status, clock=clock, params=params,
                           triggered_by=triggered_by, schedule_run_id=schedule_run_id)
        conns = [f"smp_conn_{c[0]}" for c in CONNECTIONS if c[5]]
        N = r.randint(40, 150)
        S = int(N * r.uniform(0.55, 0.75))
        P = int(S * r.uniform(0.6, 0.8))
        T = min(16, max(4, int(P * r.uniform(0.25, 0.45))))
        abst = 1 if r.random() < 0.3 else 0
        V = T - abst - r.choice([0, 0, 1, 1, 2])
        G = V - r.choice([0, 1, 1, 2])
        rn = int(rid.rsplit("_", 1)[1])
        sto = [f"smp_sto_{rn:02d}_{k:03d}" for k in range(P)]
        t = start + timedelta(seconds=1)

        def stop_here(name: str) -> bool:
            return stop == name

        def finish_bad(name: str, kind: str, i: int) -> None:
            nonlocal t
            if status == "failed":
                self.step(run, name, kind, t, r.randint(30000, 90000), status="failed", i=i, error=error, attempts=3)
            elif status == "cancelled":
                self.step(run, name, kind, t, r.randint(2000, 9000), status="skipped", i=i, error="cancelled by admin")
            elif status == "running":
                self.step(run, name, kind, t, 0, status="running", i=i, open_end=True)

        # sync
        if (params or {}).get("skip_sync"):
            self.step(run, "sync", "deterministic", t, 120, i=0, o=0, detail={"skipped": "replay: sources pinned"})
            t += timedelta(milliseconds=200)
        else:
            ms = r.randint(4000, 22000)
            self.step(run, "sync", "deterministic", t, ms, i=0, o=len(conns),
                      detail={"connections": len(conns), "new_raw": N + r.randint(0, 20),
                              "failed": ["smp_conn_x_researchers"] if start > self.ago(days=1.5) else []})
            t += timedelta(milliseconds=ms + 300)
        plan = [("normalise", N, N, {"new": N, "in_window": N + r.randint(0, 9)}, (2000, 7000)),
                ("cluster", N, S, {"joined": N - S, "new_stories": S}, (2500, 9000)),
                ("prefilter", S, P, {"kept": P, "dropped": S - P}, (200, 900))]
        for name, i, o, det, (lo, hi) in plan:
            if stop_here(name):
                finish_bad(name, "deterministic", i)
                return self._end(run, t, status, error)
            ms = r.randint(lo, hi)
            self.step(run, name, "deterministic", t, ms, i=i, o=o, dropped=i - o if name == "prefilter" else 0, detail=det)
            if name == "prefilter":
                for k in range(min(2, S - P)):
                    rule, reason, d = r.choice(NOISE_REASONS)
                    self.sup(run, t + timedelta(milliseconds=ms), "story", f"smp_sto_{rn:02d}_d{k}", "prefilter", rule,
                             reason, {**d, "title": r.choice(HEADLINES)})
            t += timedelta(milliseconds=ms + 250)
        # triage
        if stop_here("triage"):
            finish_bad("triage", "llm", P)
            return self._end(run, t, status, error)
        ms, cost, tin, tout = r.randint(9000, 30000), 0.0, 0, 0
        for b in range(math.ceil(P / 12)):
            c = self.call(ts=t + timedelta(milliseconds=ms * b / max(1, math.ceil(P / 12))), role="triage",
                          prompt="triage@1", tin=r.randint(2600, 4200), tout=r.randint(250, 520), run=run, step="triage")
            cost, tin, tout = cost + c.cost_usd, tin + c.input_tokens, tout + c.output_tokens
        self.step(run, "triage", "llm", t, ms, i=P, o=T, dropped=P - T, cost=cost,
                  detail={"kept": T, "dropped": P - T, "tokens_in": tin, "tokens_out": tout, "batches": math.ceil(P / 12)})
        for k, sid in enumerate(sto):
            kept = k < T
            self.stages.append(ItemStage(unit_kind="story", unit_id=sid, step="triage", version=1, version_key="triage@1",
                                         status="done" if kept else "dropped", attempts=1,
                                         drop_reason=None if kept else "triage:" + r.choice(TRIAGE_DROPS)[0],
                                         cost_usd=round(cost / max(P, 1), 6), run_id=run.id, updated_at=t))
        for k in range(min(2, P - T)):
            label, reason = r.choice(TRIAGE_DROPS)
            self.sup(run, t + timedelta(milliseconds=ms), "story", sto[T + k], "triage", f"triage:{label}", reason,
                     {"label": label, "p_material": round(r.uniform(0.02, 0.2), 2), "title": r.choice(HEADLINES)})
        t += timedelta(milliseconds=ms + 300)
        # extract (fan-out)
        fan_start, fan_cost, fan_end, kids = t, 0.0, t, []
        live = status in ("running", "interrupted") and stop == "extract"
        done_kids = r.randint(2, T - 2) if live else T
        for k in range(T):
            ks = fan_start + timedelta(milliseconds=r.randint(0, 2500) + 400 * k)
            kms = r.randint(6000, 21000)
            if k >= done_kids:
                st = "running" if status == "running" else "failed"
                self.step(run, "extract", "llm", ks, kms, status=st, i=1, fan=k, open_end=status == "running",
                          error=None if status == "running" else "interrupted: worker received SIGTERM during deploy",
                          detail={"story": sto[k]})
                continue
            ab = k < abst
            prompt = r.choice(["news_reader@1", "post_reader@1", "filing_reader@1", "page_reader@1"])
            c = self.call(ts=ks, role="extract", prompt=prompt, tin=r.randint(2400, 7200), tout=r.randint(280, 760),
                          run=run, step="extract", source=r.choice(conns), unit=sto[k],
                          outcome="abstain" if ab else ("repaired" if r.random() < 0.08 else "ok"), latency=kms - 200)
            fan_cost += c.cost_usd
            self.step(run, "extract", "llm", ks, kms, status="abstained" if ab else "succeeded", i=1, o=0 if ab else 1,
                      abstained=1 if ab else 0, cost=c.cost_usd, fan=k,
                      detail={"story": sto[k], "reader": prompt.split("@")[0], "tokens_in": c.input_tokens,
                              "tokens_out": c.output_tokens, **({"abstain": "insufficient evidence in source"} if ab else {})})
            kids.append(k)
            fan_end = max(fan_end, ks + timedelta(milliseconds=kms))
        if live:
            if status == "running":
                self.step(run, "extract", "llm", fan_start, 0, status="running", i=T, o=done_kids, cost=fan_cost,
                          detail={"fan_rows": T, "done": done_kids}, open_end=True)
            else:
                self.step(run, "extract", "llm", fan_start, int((fan_end - fan_start).total_seconds() * 1000),
                          status="failed", i=T, o=done_kids, cost=fan_cost, detail={"fan_rows": T, "done": done_kids},
                          error="interrupted: worker received SIGTERM during deploy")
            return self._end(run, fan_end, status, error)
        ems = int((fan_end - fan_start).total_seconds() * 1000)
        self.step(run, "extract", "llm", fan_start, ems, i=T, o=T - abst, abstained=abst, cost=fan_cost,
                  detail={"fan_rows": T})
        t = fan_end + timedelta(milliseconds=300)
        # verify
        ms = r.randint(900, 3200)
        rate = round(r.uniform(0.978, 1.0), 4)
        self.step(run, "verify", "deterministic", t, ms, i=T, o=V, dropped=T - V,
                  detail={"dropped": T - V, "quotes_checked": T * 3 + r.randint(0, 6), "quote_verification_rate": rate})
        for k in range(T):
            ok = abst <= k < abst + V
            rule = r.choice(VERIFY_DROPS)
            self.stages.append(ItemStage(unit_kind="story", unit_id=sto[k], step="verify", version=1, version_key="v1",
                                         status="done" if ok else "dropped", attempts=1,
                                         drop_reason=None if ok else rule[0], run_id=run.id, updated_at=t))
            if not ok and k >= abst:
                self.sup(run, t + timedelta(milliseconds=ms), "claim", sto[k], "verify", rule[0], rule[1],
                         {"title": r.choice(HEADLINES), "claim_excerpt": "revenue run-rate of $X bn"})
        t += timedelta(milliseconds=ms + 200)
        ms = r.randint(1500, 5000)
        self.step(run, "features", "deterministic", t, ms, i=V, o=V, detail={"novelty_mean": round(r.uniform(0.3, 0.6), 2)})
        t += timedelta(milliseconds=ms + 200)
        ms = r.randint(200, 700)
        tiers = {"critical": r.randint(0, 1), "high": r.randint(1, 3)}
        tiers["medium"] = max(0, G - tiers["critical"] - tiers["high"] - 1)
        tiers["low"] = G - sum(tiers.values())
        self.step(run, "gates_tier", "deterministic", t, ms, i=V, o=G, dropped=V - G, detail={"dropped": V - G, "tiers": tiers})
        for k in range(V - G):
            rule, reason = r.choice(GATE_DROPS)
            self.sup(run, t + timedelta(milliseconds=ms), "story", sto[abst + G + k], "gates_tier", rule, reason,
                     {"title": r.choice(HEADLINES), "features": {"duplicate": rule.endswith("g3")}})
        t += timedelta(milliseconds=ms + 200)
        # judge
        if stop_here("judge"):
            for k in range(min(G, 3)):
                self.call(ts=t + timedelta(seconds=10 * k), role="judge_a", prompt="judge@1", tin=r.randint(1800, 3200),
                          tout=0, run=run, step="judge", outcome="error", cache=False,
                          error="ProviderError: 529 overloaded", latency=r.randint(20000, 30000))
            finish_bad("judge", "llm", G)
            return self._end(run, t + timedelta(seconds=90), status, error)
        ms, cost, tin, tout, issues = r.randint(18000, 55000), 0.0, 0, 0, 0
        for k in range(G):
            jb = r.random() < 0.15
            c = self.call(ts=t + timedelta(milliseconds=ms * k / max(G, 1)), role="judge_b" if jb else "judge_a",
                          prompt="judge@1", tin=r.randint(1800, 3400), tout=r.randint(180, 420), run=run, step="judge",
                          unit=sto[abst + k])
            cost, tin, tout = cost + c.cost_usd, tin + c.input_tokens, tout + c.output_tokens
            issues += r.random() < 0.25
        self.step(run, "judge", "llm", t, ms, i=G, o=G, cost=cost,
                  detail={"judged": G, "issues": issues, "tokens_in": tin, "tokens_out": tout})
        if r.random() < 0.4:
            rule, reason = r.choice(JUDGE_DROPS)
            self.sup(run, t + timedelta(milliseconds=ms), "story", sto[abst], "judge", rule, reason,
                     {"title": r.choice(HEADLINES), "issues": [{"type": rule[3:], "note": reason}]})
        t += timedelta(milliseconds=ms + 300)
        A = max(1, tiers["critical"] + tiers["high"])
        R = 2 * G
        for name, i, o, det, (lo, hi) in [
            ("revise", G, G, {"revised": issues}, (3000, 14000)),
            ("publish_gate", G, G, {"blocked_forecasts": r.randint(0, 2)}, (300, 900)),
            ("post", G, G, {"debate_triggers": r.randint(0, 1)}, (700, 2500)),
            ("route", G, R, {"alert": A, "digest": G - 1, "suppress": R - A - (G - 1)}, (300, 800)),
            ("alert", R, A, {"held": r.randint(0, 1)}, (300, 900)),
            ("send", A, A, {"channels": {"inbox": A, "email": max(0, A - 1)}}, (1500, 5000)),
            ("decision_log", A, A, {"rows": A}, (200, 600)),
        ]:
            ms = r.randint(lo, hi)
            self.step(run, name, "deterministic", t, ms, i=i, o=o, detail=det)
            if name == "route":
                for _k in range(r.randint(1, 2)):
                    self.sup(run, t + timedelta(milliseconds=ms), "insight", r.choice(FIXTURE_INSIGHTS), "route",
                             "routing:r99", "below the audience's bar", {"tier": "low"},
                             audience=r.choice(["ai_team", "investment"]))
            if name == "alert" and r.random() < 0.6:
                rule, reason = r.choice(ALERT_CLAMPS)
                self.sup(run, t + timedelta(milliseconds=ms), "alert", r.choice(FIXTURE_INSIGHTS), "alert", rule, reason,
                         {"rule": rule}, audience="investment")
            t += timedelta(milliseconds=ms + 150)
        return self._end(run, t, status, error, output={"insights": G, "alerts": A, "stories": S})

    def _end(self, run: WorkflowRun, t: datetime, status: str, error: str | None, output: dict | None = None) -> WorkflowRun:
        self.close(run, None if status == "running" else t, error, output)
        return run

    # -- other presets -------------------------------------------------------------------------------------------------
    def simple_run(self, rid: str, key: str, start: datetime, steps: list[dict], *, status: str = "succeeded",
                   trigger: str = "schedule", params: dict | None = None, triggered_by: str | None = None,
                   schedule_run_id: str | None = None, error: str | None = None, output: dict | None = None) -> WorkflowRun:
        r = self.rng
        run = self.new_run(rid, PRESETS[key], start, trigger=trigger, status=status, params=params,
                           triggered_by=triggered_by, schedule_run_id=schedule_run_id)
        t = start + timedelta(seconds=1)
        for sp in steps:
            fans = sp.get("fans") or [None]
            st0, end = t, t
            total = 0.0
            for fi, fan in enumerate(fans):
                ft = st0 + timedelta(milliseconds=r.randint(0, 1500))
                ms = r.randint(*sp["ms"])
                st = sp.get("status", "succeeded")
                if fan is not None and sp.get("fail_fan") == fi:
                    st = "failed"
                cost, tin, tout = 0.0, 0, 0
                n_calls = 0 if st == "skipped" else (sp.get("calls", 0) if st != "running" else max(1, sp.get("calls", 0) // 2))
                for k in range(n_calls):
                    c = self.call(ts=ft + timedelta(milliseconds=ms * k / max(1, sp["calls"])), role=sp["role"],
                                  prompt=sp["prompt"], tin=r.randint(*sp["tin"]), tout=r.randint(*sp["tout"]), run=run,
                                  step=sp["id"], agent=(fan or {}).get("agent") or sp.get("agent"))
                    cost, tin, tout = cost + c.cost_usd, tin + c.input_tokens, tout + c.output_tokens
                for k in range(sp.get("grader", 0) if st not in ("skipped", "running") else 0):
                    c = self.call(ts=ft + timedelta(milliseconds=ms * (k + 0.5) / max(1, sp["grader"])), role="judge_a",
                                  prompt="grader@1", tin=r.randint(3000, 6000), tout=r.randint(150, 400), run=run,
                                  step=sp["id"], agent="grader")
                    cost, tin, tout = cost + c.cost_usd, tin + c.input_tokens, tout + c.output_tokens
                det = {**sp.get("detail", {}), **(fan or {}), "tokens_in": tin, "tokens_out": tout}
                if fan is not None:
                    self.step(run, sp["id"], sp["kind"], ft, ms, status=st, i=1, o=0 if st == "failed" else 1, cost=cost,
                              fan=fi, detail=det, error=sp.get("error") if st == "failed" else None,
                              open_end=st == "running")
                    total += cost
                    end = max(end, ft + timedelta(milliseconds=ms))
                else:
                    self.step(run, sp["id"], sp["kind"], st0, ms, status=st, i=sp.get("i", 1),
                              o=0 if st in ("failed", "running") else sp.get("o", 1), cost=cost, detail=det,
                              error=sp.get("error") if st == "failed" else None, attempts=3 if st == "failed" else 1,
                              open_end=st == "running")
                    end = st0 + timedelta(milliseconds=ms)
            if sp.get("fans"):
                pst = sp.get("status", "succeeded")
                self.step(run, sp["id"], sp["kind"], st0, int((end - st0).total_seconds() * 1000), status=pst,
                          i=len(fans), o=len(fans) - (1 if sp.get("fail_fan") is not None else 0), cost=total,
                          detail={"fan_rows": len(fans)}, open_end=pst == "running")
            t = end + timedelta(milliseconds=400)
            if sp.get("status") in ("failed", "running", "skipped"):
                break
        self.close(run, None if status == "running" else t, error, output if status == "succeeded" else None)
        return run


# ---------------------------------------------------------------------------------------------------------------------


def _fires(cron: str, since: datetime, until: datetime) -> list[datetime]:
    from infra.scheduler.cron import next_fire

    out, t = [], since
    while True:
        t = next_fire(cron, "UTC", t)
        if t > until:
            return out
        out.append(t)


DD_QUESTIONS = [
    ("How exposed is IREN to Anthropic's compute demand if the S-1 growth slowdown persists?", "lab:anthropic"),
    ("Is DeepSeek's latest open-weight release a credible trial candidate against our stack?", "lab:deepseek"),
    ("What does Jan Leike's departure mean for Anthropic's safety roadmap and hiring?", "person:jan_leike"),
    ("Mistral's financing and EU sovereign-compute deals: what changes for the theme?", "lab:mistral"),
    ("xAI capex versus revenue runway: how long before another raise?", "lab:xai"),
]


def _dd_steps(status: str = "succeeded", fail_at: str | None = None) -> list[dict]:
    analysts = [{"agent": "market_analyst"}, {"agent": "fundamentals_analyst"}, {"agent": "exposure_analyst"}]
    steps = [
        {"id": "scope", "kind": "llm", "role": "orchestrator", "prompt": "planner@1", "calls": 1, "tin": (3000, 5000),
         "tout": (400, 900), "ms": (6000, 15000), "detail": {"questions": 3, "analysts": 3}, "agent": "planner"},
        {"id": "analysts", "kind": "agent", "role": "orchestrator", "prompt": "analyst@1", "calls": 5,
         "tin": (5000, 14000), "tout": (600, 1600), "ms": (60000, 180000), "fans": analysts,
         "detail": {"tool_calls": 9}},
        {"id": "debate", "kind": "agent", "role": "writer", "prompt": "debate@1", "calls": 3, "tin": (6000, 12000),
         "tout": (800, 1800), "ms": (40000, 90000), "agent": "debate_judge",
         "detail": {"bull": "moderate", "bear": "strong", "winner": "bear", "shadow": True}},
        {"id": "memo", "kind": "llm", "role": "writer", "prompt": "memo_writer@1", "calls": 2, "tin": (9000, 16000),
         "tout": (1500, 3200), "ms": (50000, 120000), "grader": 2, "agent": "memo_writer",
         "detail": {"grader_rounds": 2, "grader_score": 0.86, "words": 1180, "footnotes": 21}},
    ]
    if status == "running":
        steps[1]["status"] = "running"
    if fail_at == "memo":
        steps[3].update(status="failed", grader=1,
                        error="BudgetExceeded: block budget $1.50 reached during grader round 2 (spent $1.53)")
    return steps


def _note_steps(fail: bool = False) -> list[dict]:
    base = {"kind": "llm", "role": "writer", "prompt": "note_writer@1", "calls": 2, "tin": (7000, 12000),
            "tout": (700, 1300), "ms": (25000, 60000)}
    inv = {**base, "id": "investment", "detail": {"audience": "investment", "words": 420, "footnotes": 9, "lint": "pass"}}
    ai = {**base, "id": "ai_team", "detail": {"audience": "ai_team", "words": 380, "footnotes": 7, "lint": "pass"}}
    if fail:
        ai.update(status="failed", detail={"audience": "ai_team", "lint": "fail"},
                  error="LintError: 2 numbers without a footnote (uncited_number) after 2 rewrites")
    return [inv, ai]


def _digest_steps(key: str) -> list[dict]:
    base = {"kind": "llm", "role": "writer", "calls": 3, "tin": (14000, 26000), "tout": (1800, 3500),
            "ms": (60000, 150000)}
    if key == "digest_ai":
        return [{**base, "id": "ai_team", "prompt": "digest_writer@1",
                 "detail": {"audience": "ai_team", "adopt": 1, "trial": 2, "ignore": 5, "language": "en"}}]
    if key == "digest_pm":
        return [{**base, "id": "pm_en", "prompt": "digest_writer@1", "detail": {"language": "en", "footnotes": 24}},
                {**base, "id": "pm_de", "prompt": "digest_writer@1", "calls": 2, "detail": {"language": "de", "footnotes": 24}}]
    return [{**base, "id": "book", "prompt": "book_review@1", "detail": {"positions": 14, "movers": 3}},
            {**base, "id": "theses", "prompt": "thesis_review@1", "detail": {"theses": 14, "changed": 2}}]


def seed(db, now: datetime) -> dict:
    S = _Seeder(db, now)
    r = S.rng
    out: dict[str, int] = {}

    # -- connections, items, connector runs, cursors ---------------------------------------------------------------
    conns, items, cruns, cursors = [], [], [], []
    for (key, ctype, name, ent, status, enabled, succ_h, item_h, quiet, n_items, share, cfg) in CONNECTIONS:
        cid = f"smp_conn_{key}"
        conns.append(Connection(
            connection_id=cid, connector_type=ctype, category="source", name=name, slug=f"smp-{key.replace('_', '-')}",
            description=f"{name} (sample)", config=cfg, is_enabled=enabled, status=status,
            last_check_at=S.ago(hours=0.2) if enabled else None, last_check_ok=status != "failing" if enabled else None,
            last_check_message={"failing": "401 Unauthorized: bearer token expired",
                                "degraded": "index page layout changed; 0 links matched link_pattern"}.get(status, "ok"),
            last_sync_at=S.ago(hours=min(succ_h or 0, 0.5)) if enabled else None,
            last_success_at=S.ago(hours=succ_h) if succ_h is not None else None,
            last_item_at=S.ago(hours=item_h) if item_h is not None else None,
            consecutive_failures=4 if status == "failing" else (1 if status == "degraded" else 0),
            quiet_after_hours=quiet, tags=["frontier", ctype], meta={"entity": ent, "sample": True} if ent else {"sample": True},
            created_at=S.ago(days=95), updated_at=S.ago(hours=1)))
        for k in range(n_items):
            pub = S.ago(days=r.uniform(2, 85))
            title = r.choice(HEADLINES)
            iid = f"smp_item_{key}_{k:03d}"
            items.append(SourceItem(
                item_id=iid, connection_id=cid, connector_type=ctype, stream="default", external_id=f"{key}-{k:04d}",
                kind=ITEM_KIND[ctype], url=f"https://example.org/{key}/{k}", canonical_url=f"https://example.org/{key}/{k}",
                title=title, text=f"{title}. (sample item)", authors=[], published_at=pub, fetched_at=pub + timedelta(minutes=20),
                first_seen_at=pub + timedelta(minutes=20), available_at=pub + timedelta(minutes=20),
                entities=[ent] if ent and r.random() < share else [], updated_at=pub + timedelta(minutes=20),
                content_hash=_h("item", iid, n=32), meta={"sample": True}))
        if not enabled:
            continue
        for k in range(8):
            st = S.ago(hours=(succ_h or 0) + k * r.uniform(2, 6))
            failed = status == "failing" and k < 4
            partial = not failed and r.random() < 0.12
            cruns.append(ConnectorRun(
                run_id=f"smp_crun_{key}_{k:02d}", connection_id=cid, trigger="backfill" if k == 7 else ("manual" if k == 5 else "schedule"),
                status="failed" if failed else ("partial" if partial else "succeeded"), started_at=st,
                finished_at=st + timedelta(seconds=r.randint(4, 90)),
                stats={} if failed else {"records": r.randint(5, 80), "new": r.randint(0, 12), "updated": r.randint(0, 4),
                                         "skipped_robots": r.randint(0, 2) if ctype == "crawl" else 0},
                error="401 Unauthorized: bearer token expired" if failed else (
                    "3 of 40 records failed schema validation (sent to DLQ)" if partial else None)))
        cursors.append(SourceCursor(connection_id=cid, stream="default",
                                    cursor={"etag": _h("etag", cid, n=12), "last_external_id": f"{key}-{n_items:04d}"},
                                    watermark_at=S.ago(hours=item_h or 1), updated_at=S.ago(hours=succ_h or 1)))
    db.add_all(conns)
    db.flush()
    db.add_all(items + cruns + cursors)
    out.update(connections=len(conns), items=len(items), connector_runs=len(cruns), source_cursors=len(cursors))

    # -- schedules + schedule runs ---------------------------------------------------------------------------------
    sched_defs = [
        ("events", "Frontier events pipeline", "*/30 * * * *", "pipeline", "workflow.preset",
         {"pack": "frontier", "preset": "frontier.events"}, True, 7),
        ("morning", "Morning notes (PM and AI team)", "0 6 * * 1-5", "pipeline", "workflow.preset",
         {"pack": "frontier", "preset": "frontier.morning_note"}, True, 21),
        ("digest_ai", "AI-team weekly digest", "0 15 * * 5", "pipeline", "workflow.preset",
         {"pack": "frontier", "preset": "frontier.weekly_digest_ai"}, True, 35),
        ("digest_pm", "PM weekly digest", "0 7 * * 1", "pipeline", "workflow.preset",
         {"pack": "frontier", "preset": "frontier.weekly_digest_pm"}, True, 35),
        ("reviews", "Book and thesis review", "0 7 * * 1", "pipeline", "workflow.preset",
         {"pack": "frontier", "preset": "frontier.weekly_reviews"}, True, 35),
        ("funds13f", "13F quarterly review", "0 8 15 2,5,8,11 *", "pipeline", "workflow.preset",
         {"pack": "funds13f", "preset": "funds13f.quarterly_review"}, False, 0),
        ("sync_openai", "sync OpenAI news", "*/30 * * * *", "connector", "smp_conn_openai_news", {}, True, 2),
        ("sync_arxiv", "sync arXiv cs.CL / cs.LG", "0 */6 * * *", "connector", "smp_conn_arxiv", {}, True, 7),
        ("sync_x", "sync X: lab researchers list", "0 */2 * * *", "connector", "smp_conn_x_researchers", {}, True, 3),
        ("sync_edgar", "sync SEC EDGAR filings", "0 */4 * * *", "connector", "smp_conn_edgar", {}, True, 7),
        ("sync_jobs", "sync lab job boards", "0 5 * * *", "connector", "smp_conn_jobs", {}, False, 0),
    ]
    scheds: dict[str, Schedule] = {}
    sruns: dict[str, list[ScheduleRun]] = {}
    for key, name, cron, kind, target, args, active, days in sched_defs:
        from infra.scheduler.cron import next_fire

        sid = f"smp_sch_{key}"
        fires = _fires(cron, S.ago(days=days), now) if days else []
        rows = []
        for k, f in enumerate(fires):
            failing = key == "sync_x" and k >= len(fires) - 4
            bad = failing or (key != "events" and r.random() < 0.03)
            last = k == len(fires) - 1
            running = key == "events" and last
            dur = r.randint(150_000, 520_000) if kind == "pipeline" else r.randint(4000, 60000)
            if key in ("digest_ai", "digest_pm", "reviews"):
                dur = r.randint(90_000, 260_000)
            cost = round(r.uniform(0.25, 0.6), 4) if key == "events" else (
                round(r.uniform(0.08, 0.4), 4) if kind == "pipeline" else 0.0)
            st = "running" if running else ("failed" if bad else "succeeded")
            rows.append(ScheduleRun(
                run_id=f"smp_srun_{key}_{k:03d}", schedule_id=sid, trigger="cron", scheduled_for=f, status=st,
                attempt=(3 if bad else 1), started_at=f + timedelta(seconds=r.randint(1, 20)),
                finished_at=None if running else f + timedelta(milliseconds=dur),
                duration_ms=None if running else dur,
                tokens_in=None if kind == "connector" else r.randint(40_000, 160_000),
                tokens_out=None if kind == "connector" else r.randint(4_000, 18_000),
                cost_usd=None if running else cost,
                trace=[{"event": "pipeline.start" if kind == "pipeline" else "connector.sync", "at": f.isoformat()}],
                result=None if (running or bad) else {"summary": f"{args.get('preset', target)}: succeeded"},
                error=("401 Unauthorized: bearer token expired" if failing else
                       ("TimeoutError: run exceeded 900s" if bad else None)),
                created_at=f))
        sruns[key] = rows
        last_done = next((x for x in reversed(rows) if x.status != "running"), None)
        last_ok = next((x for x in reversed(rows) if x.status == "succeeded"), None)
        nxt = next_fire(cron, "UTC", now) if active else None
        if key == "sync_edgar":
            nxt = S.ago(hours=3)  # missed fire: the scheduler fell behind
        scheds[key] = Schedule(
            schedule_id=sid, name=name, slug=f"smp-{key.replace('_', '-')}", description=f"{name} (sample)", cron=cron,
            timezone="UTC", target_kind=kind, target=target, target_args=args, catchup="once",
            timeout_s=1800 if kind == "pipeline" else 600, retry_max=3, notify={"on_failure": ["ops"]},
            is_active=active, next_run_at=nxt, last_fire_at=rows[-1].scheduled_for if rows else S.ago(days=40),
            last_run_at=rows[-1].started_at if rows else S.ago(days=40),
            last_success_at=last_ok.finished_at if last_ok else S.ago(days=40),
            last_status=(rows[-1].status if rows else "succeeded"),
            consecutive_failures=4 if key == "sync_x" else 0, owner_user_id="admin",
            created_at=S.ago(days=95), updated_at=S.ago(hours=1),
            meta={"sample": True, **({"paused_reason": "board API migration pending"} if not active else {})})
        if last_done is None and not rows:
            scheds[key].last_status = "succeeded"
    db.add_all(scheds.values())
    db.flush()

    # -- workflow runs -----------------------------------------------------------------------------------------------
    ev = sruns["events"]

    def link(run: WorkflowRun, sr: ScheduleRun) -> None:
        sr.workflow_run_id = run.id
        sr.cost_usd = round(run.cost_usd, 4)
        if run.ended_at:
            sr.duration_ms = int((run.ended_at - sr.started_at).total_seconds() * 1000)
            sr.finished_at = run.ended_at

    for i, d in enumerate([62, 47, 33, 19], start=1):
        f = S.ago(days=d).replace(minute=0, second=0, microsecond=0)
        S.events_run(f"smp_run_{i:02d}", f + timedelta(seconds=4))
    for rid, idx in (("smp_run_05", -290), ("smp_run_06", -145), ("smp_run_07", -49), ("smp_run_08", -2)):
        sr = ev[idx]
        sr.status = "succeeded"
        link(S.events_run(rid, sr.started_at, schedule_run_id=sr.run_id), sr)
    sr = ev[-1]
    link(S.events_run("smp_run_09", sr.started_at, status="running", stop="extract", schedule_run_id=sr.run_id), sr)
    sr = ev[-77]
    err529 = ("ProviderError: openai/gpt-5.2 returned 529 overloaded after 3 attempts; fallback google/gemini-3-pro "
              "timed out")
    sr.status, sr.error, sr.attempt, sr.result = "failed", f"workflow run smp_run_10 failed: {err529}", 3, None
    link(S.events_run("smp_run_10", sr.started_at, status="failed", stop="judge", error=err529,
                      schedule_run_id=sr.run_id), sr)
    sr = ev[-180]
    sr.status, sr.error, sr.attempt, sr.result = "dead", "workflow run failed 3 times: DataError: source snapshots differ", 3, None
    S.events_run("smp_run_11", S.ago(days=9, hours=4), status="interrupted", stop="extract",
                 error="interrupted: worker restarted during deploy; resume from the last checkpoint")
    as_of = S.ago(days=20).replace(hour=12, minute=0, second=0, microsecond=0)
    S.events_run("smp_run_12", S.ago(days=13, hours=2), trigger="replay", triggered_by="user:admin",
                 clock={"mode": "replay", "as_of": as_of.isoformat(), "window_days": 10}, params={"skip_sync": True})
    S.events_run("smp_run_13", S.ago(days=4, hours=7), status="cancelled", stop="triage", trigger="ui",
                 triggered_by="user:admin", error="cancelled by admin")
    n = 14

    def nid() -> str:
        nonlocal n
        n += 1
        return f"smp_run_{n - 1:02d}"

    for idx in (-10, -25, -200, -250, -320):
        sr = ev[idx]
        if sr.status == "succeeded":
            link(S.events_run(nid(), sr.started_at, schedule_run_id=sr.run_id), sr)
    # deep dives (UI / agent), each spawned by a background task
    dd_runs = []
    for q_i, (days, status) in enumerate([(4.2, "succeeded"), (0.004, "running"), (9.5, "failed"), (17, "succeeded"),
                                          (26, "cancelled")]):
        q, ent = DD_QUESTIONS[q_i]
        st = S.ago(days=days)
        if status == "cancelled":
            run = S.simple_run(nid(), "deep_dive", st, [{**_dd_steps()[0]}, {**_dd_steps()[1], "status": "skipped"}],
                               status="cancelled", trigger="ui", triggered_by=f"user:{DEMO_USER}",
                               params={"question": q, "entity": ent}, error="cancelled by user")
        else:
            run = S.simple_run(nid(), "deep_dive", st, _dd_steps(status, "memo" if status == "failed" else None),
                               status=status, trigger="agent" if q_i == 3 else "ui", triggered_by=f"user:{DEMO_USER}",
                               params={"question": q, "entity": ent},
                               error="BudgetExceeded: block budget $1.50 reached during grader round 2" if status == "failed" else None,
                               output={"memo": f"Deep dive: {q}", "words": 1180, "footnotes": 21})
        dd_runs.append(run)
    # scheduled product runs, linked to their schedule runs
    for key in ("morning", "digest_ai", "digest_pm", "reviews"):
        for sr in sruns[key]:
            fail = sr.status == "failed" or (key == "morning" and sr is sruns[key][-4])
            steps = _note_steps(fail) if key == "morning" else _digest_steps(key)
            if fail and key != "morning":
                steps[-1].update(status="failed", error="TimeoutError: products.digest exceeded 900s")
            err = (steps[-1].get("error") if fail else None)
            run = S.simple_run(nid(), key, sr.started_at, steps, status="failed" if fail else "succeeded",
                               schedule_run_id=sr.run_id, triggered_by=f"smp_sch_{key}", error=err,
                               output={"product": key, "words": 900})
            if fail:
                sr.status, sr.error, sr.result = "failed", f"workflow run {run.id} failed: {err}", None
            link(run, sr)
    db.add_all(S.runs)
    db.flush()
    db.add_all(S.steps)
    for key, rows in sruns.items():
        db.add_all(rows)
        sch = scheds[key]
        if rows:
            sch.last_status = rows[-1].status
    db.flush()
    db.add_all(S.stages)
    db.add_all(S.sups)
    out.update(workflow_runs=len(S.runs), step_runs=len(S.steps), item_stages=len(S.stages),
               schedules=len(scheds), schedule_runs=sum(len(v) for v in sruns.values()))

    # -- agent LLM calls outside runs (register agent, ops agent, ask) -----------------------------------------------
    for _k in range(70):
        agent, role, prompt = r.choice([("register_agent", "judge_a", "register_agent@2"),
                                        ("register_agent", "orchestrator", "register_agent@2"),
                                        ("ops_operator", "orchestrator", "ops_operator@1"),
                                        ("frontier_analyst", "orchestrator", "frontier_analyst@3"),
                                        ("frontier_analyst", "cheap", "query_rewrite@1")])
        S.call(ts=S.ago(days=r.uniform(0.05, 30)), role=role, prompt=prompt, tin=r.randint(2500, 9000),
               tout=r.randint(200, 900), agent=agent, outcome="abstain" if r.random() < 0.05 else "ok")
    db.add_all(S.calls)
    out.update(llm_calls=len(S.calls), suppression_log=len(S.sups))

    # -- budgets + budget events ---------------------------------------------------------------------------------------
    from services.llm.budget import period_start

    def spent(col: str, key: str, period: str) -> float:
        start = period_start(period, now)
        return sum(c.cost_usd for c in S.calls if getattr(c, col) == key and (start is None or c.ts >= start))

    dd_week = spent("workflow", PRESETS["deep_dive"], "week")
    budgets = [
        Budget(id="smp_bud_month", scope="global", scope_key="*", period="month", cap_usd=150.0, action="degrade",
               degrade_to="cheap", updated_at=S.ago(days=30)),
        Budget(id="smp_bud_events", scope="workflow", scope_key=PRESETS["events"], period="day", cap_usd=3.0,
               action="skip_llm", updated_at=S.ago(days=30)),
        Budget(id="smp_bud_dd", scope="workflow", scope_key=PRESETS["deep_dive"], period="week",
               cap_usd=round(dd_week / 0.84, 2) if dd_week > 0.05 else 5.0, action="hold", updated_at=S.ago(days=12)),
        Budget(id="smp_bud_reg", scope="agent", scope_key="register_agent", period="month", cap_usd=4.0,
               action="skip_llm", updated_at=S.ago(days=20)),
        Budget(id="smp_bud_x", scope="source", scope_key="smp_conn_x_researchers", period="day", cap_usd=0.5,
               action="skip_llm", updated_at=S.ago(days=20)),
    ]
    bevs = []
    for k, (bud, ago_h, act, sp, cap, ref) in enumerate([
        (budgets[2], 0.6, "hold", 1.31, 1.5, {"workflow": PRESETS["deep_dive"], "run_id": dd_runs[1].id, "step": "analysts"}),
        (budgets[2], 9.5 * 24, "hold", 1.53, 1.5, {"workflow": PRESETS["deep_dive"], "run_id": dd_runs[2].id, "step": "memo"}),
        (budgets[1], 6 * 24, "skip_llm", 3.02, 3.0, {"workflow": PRESETS["events"], "step": "judge"}),
        (budgets[4], 2 * 24, "skip_llm", 0.51, 0.5, {"source": "smp_conn_x_researchers", "step": "extract"}),
        (budgets[0], 21 * 24, "degrade", 151.2, 150.0, {"workflow": PRESETS["events"], "step": "extract"}),
    ]):
        bevs.append(BudgetEvent(id=f"smp_bev_{k:02d}", ts=S.ago(hours=ago_h), budget_id=bud.id, scope=bud.scope,
                                scope_key=bud.scope_key, action=act, spent_usd=sp, cap_usd=cap, ref=ref))
    db.add_all(budgets + bevs)
    out.update(budgets=len(budgets), budget_events=len(bevs))

    # -- dead letters, platform alerts -----------------------------------------------------------------------------
    dls = [
        ("job", "workflow.preset", None, None, "DataError", "source snapshots differ from the pinned replay manifest", 3, "open", 3.75),
        ("connector_sync", "smp_conn_x_researchers", "default", None, "HTTPStatusError", "401 Unauthorized: bearer token expired", 4, "open", 0.1),
        ("connector_record", "smp_conn_edgar", "filings", "0001193125-26-245881", "PdfParseError", "exhibit 99.1: no text layer, OCR disabled for this source", 1, "open", 1.8),
        ("connector_record", "smp_conn_arxiv", "default", "2611.04417", "ValidationError", "malformed Atom entry: missing <published>", 2, "resolved", 11),
        ("job", "products.digest", None, None, "TimeoutError", "pm_de translation exceeded 900s", 3, "retried", 13),
        ("connector_sync", "smp_conn_hf_orgs", "default", None, "HTTPStatusError", "429 Too Many Requests (retry-after 3600)", 5, "discarded", 22),
        ("job", "insights.send", None, None, "WebhookGone", "410 Gone from the ops channel webhook", 3, "resolved", 27),
    ]
    dead = [DeadLetter(dead_letter_id=f"smp_dlq_{k:02d}", source_kind=sk, source_ref=ref, stream=stream, external_id=ext,
                       payload={"sample": True}, error_class=ec, error_message=msg, attempts=att, status=st,
                       first_failed_at=S.ago(days=d + 0.2), last_failed_at=S.ago(days=d),
                       resolved_at=S.ago(days=d - 0.5) if st in ("resolved", "discarded") else None)
            for k, (sk, ref, stream, ext, ec, msg, att, st, d) in enumerate(dls)]
    alerts = [
        ("schedule_failing", "smp_sch_sync_x", "critical", "sync X: lab researchers list failed 4 times in a row", None, 0.1),
        ("connection_failing", "smp_conn_x_researchers", "critical", "X: lab researchers list: 401 Unauthorized", None, 0.2),
        ("source_quiet", "smp_conn_mistral_blog", "warning", "Mistral AI news: no new item for 9 days (quiet after 7)", None, 2.0),
        ("source_quiet", "smp_conn_deepmind_blog", "warning", "Google DeepMind blog quiet for 15 days", 12, 16),
        ("schedule_failing", "smp_sch_morning", "warning", "Morning notes failed lint twice", 5, 6),
        ("budget_trip", "workflow:frontier/deep_dive@1", "warning", "deep_dive weekly budget held a run at 84%", None, 0.6),
    ]
    palerts = [PlatformAlert(alert_id=f"smp_pal_{k:02d}", kind=kind, ref=ref, severity=sev, message=msg,
                             details={"sample": True}, created_at=S.ago(days=d),
                             resolved_at=S.ago(days=res) if res is not None else None)
               for k, (kind, ref, sev, msg, res, d) in enumerate(alerts)]
    db.add_all(dead + palerts)
    out.update(dead_letters=len(dead), platform_alerts=len(palerts))

    # -- background tasks + task notifications -----------------------------------------------------------------------
    tasks_def = [
        ("workflow", "frontier/deep_dive", dd_runs[1], "running", None, DEMO_USER, 0.004),
        ("workflow", "frontier/deep_dive", dd_runs[0], "succeeded", "Deep dive ready: IREN exposure to Anthropic demand (1,180 words, 21 footnotes)", DEMO_USER, 4.2),
        ("workflow", "frontier/deep_dive", dd_runs[2], "failed", "failed: BudgetExceeded: block budget $1.50 reached during grader round 2", DEMO_USER, 9.5),
        ("workflow", "frontier/deep_dive", dd_runs[4], "cancelled", "cancelled", DEMO_USER, 26),
        ("workflow", "frontier/deep_dive", dd_runs[3], "succeeded", "Deep dive ready: Mistral financing and EU sovereign compute", DEMO_USER, 17),
        ("tool", "price_performance_snapshot", None, "succeeded", "Frontier on swe_bench_verified: 3 models beat the stack incumbent at lower $/Mtok", DEMO_USER, 1.3),
        ("tool", "evidence_search", None, "succeeded", "14 evidence rows for 'IREN contract MW pricing' (3 filings, 11 news)", DEMO_USER, 2.1),
        ("agent", "frontier_analyst", None, "succeeded", "Compared Q4 open-weight releases: DeepSeek and Qwen lead on cost; Llama behind on coding", DEMO_USER, 3.4),
        ("agent", "frontier_analyst", None, "queued", None, DEMO_USER, 0.002),
        ("cmd", "eval: frontier_ai_team_v1", None, "succeeded", "L1-L4 passed; ndcg@10 0.81, quote verification 99.2%", DEMO_USER, 5.1),
        ("cmd", "backfill arxiv 30d", None, "timed_out", "timed out after 3600s", DEMO_USER, 8.7),
        ("tool", "register_lookup", None, "failed", "failed: KeyError: unknown entity 'lab:cohere'", DEMO_USER, 6.0),
        ("agent", "register_agent", None, "succeeded", "Resolution sweep: 6 pairs judged, 2 merged, 4 queued for review", "admin", 1.9),
        ("cmd", "reindex embeddings", None, "running", None, "admin", 0.01),
    ]
    tasks, tnotes = [], []
    root = None
    try:
        root = _task_root()
    except Exception:  # noqa: BLE001
        root = None
    for k, (kind, target, run, st, summary, user, d) in enumerate(tasks_def):
        tid = f"smp_bg_{k:02d}"
        created = S.ago(days=d)
        ended = None if st in ("queued", "running") else created + timedelta(minutes=r.randint(2, 40))
        cost = round(run.cost_usd, 4) if run is not None else (round(r.uniform(0.01, 0.4), 4) if ended else 0.0)
        result = {"run_id": run.id, "status": run.status} if run is not None and ended else (
            {"rows": r.randint(5, 40)} if ended and st == "succeeded" else None)
        tasks.append(BackgroundTask(
            id=tid, kind=kind, target=target, args={"question": run.params.get("question")} if run is not None else {},
            thread_id=f"smp_thread_{k % 5:02d}", spawned_by=f"agent:frontier_analyst@user:{user}" if kind != "cmd" else f"user:{user}",
            user_id=user, status=st,
            progress={"step": "analysts", "done": 1, "of": 3} if st == "running" and run is not None else (
                {"pct": 40} if st == "running" else {}),
            summary=summary, output_ref=f"/data/tasks/{tid}/summary.json" if ended else None, result=result,
            error=(summary or "")[8:] if st == "failed" else ("timeout" if st == "timed_out" else None),
            cost_usd=cost, timeout_s=3600, workflow_run_id=run.id if run is not None else None,
            created_at=created, started_at=None if st == "queued" else created + timedelta(seconds=3), ended_at=ended))
        if ended:
            tnotes.append(TaskNotification(id=f"smp_tn_{k:02d}", task_id=tid, thread_id=f"smp_thread_{k % 5:02d}",
                                           status=st, summary=summary or st, created_at=ended,
                                           delivered_at=None if k == 1 else ended + timedelta(seconds=r.randint(1, 600)),
                                           delivered_via=None if k == 1 else r.choice(["mid_turn", "wake_up"]),
                                           wakeups=0 if k == 1 else r.randint(0, 1)))
            if root is not None:
                try:
                    import json

                    p = root / tid
                    p.mkdir(parents=True, exist_ok=True)
                    (p / "summary.json").write_text(json.dumps(
                        {"task_id": tid, "kind": kind, "target": target, "status": st, "summary": summary,
                         "result": result, "error": tasks[-1].error, "sample": True}, indent=2))
                except OSError:
                    pass
    db.add_all(tasks + tnotes)
    out.update(background_tasks=len(tasks), task_notifications=len(tnotes))

    # -- notifications -----------------------------------------------------------------------------------------------
    notes_def = [
        ("alert", "critical", "IREN: Anthropic contract terms imply ~$22m per MW", "investment", "pipeline", 0.3, True),
        ("insight", "warning", "DeepSeek open-weight release is a TRIAL candidate for the AI team", "ai_team", "pipeline", 1.1, True),
        ("digest", "info", "AI-team weekly digest is ready", "ai_team", "schedule", 2.0, True),
        ("digest", "info", "PM weekly digest (EN + DE) is ready", "investment", "schedule", 6.0, True),
        ("report", "success", "Deep dive ready: IREN exposure to Anthropic demand", None, "agent", 4.2, True),
        ("failure", "critical", "[ops] consecutive_failures: sync X: lab researchers list", "ops", "system", 0.1, False),
        ("failure", "warning", "[ops] silent_source: Mistral AI news quiet since 9 days", "ops", "system", 2.0, False),
        ("failure", "critical", "Deep dive failed: block budget reached during grader round 2", None, "agent", 9.5, True),
        ("message", "info", "Register agent queued 4 identity pairs for review", "ops", "agent", 1.9, False),
        ("alert", "warning", "Morning note (AI team) failed lint, PM note shipped", "ops", "schedule", 5.0, True),
        ("message", "info", "Price-performance frontier moved: 3 models beat the incumbent", "ai_team", "pipeline", 3.3, False),
        ("report", "success", "Book and thesis review published", "investment", "schedule", 6.0, True),
    ]
    notes, receipts = [], []
    for k, (kind, sev, title, aud, src, d, read) in enumerate(notes_def):
        nidn = f"smp_ntf_{k:02d}"
        notes.append(Notification(
            notification_id=nidn, kind=kind, severity=sev, title=title,
            body=f"{title}. Open the linked page for the evidence and the run trace. *(sample)*",
            data={"sample": True, "links": [{"label": "Runs", "href": "/system/runs"}]}, source_kind=src,
            source_ref="smp_sch_events" if src == "schedule" else None, source_name=src,
            user_id=DEMO_USER if aud is None else None, audience=aud, dedupe_key=f"smp:{nidn}",
            channels={"inbox": "delivered", **({"email": "sent"} if sev == "critical" else {})}, created_at=S.ago(days=d)))
        if read:
            receipts.append(NotificationReceipt(notification_id=nidn, user_id=DEMO_USER,
                                                read_at=S.ago(days=d) + timedelta(hours=2), pinned=k == 0))
    db.add_all(notes)
    db.flush()
    db.add_all(receipts)
    out.update(notifications=len(notes), notification_receipts=len(receipts))

    # -- outbox, coverage gaps, repair requests -----------------------------------------------------------------------
    ob = [
        ("unregistered_name", "Inception Labs", {"name": "Inception Labs", "seen_in": "smp_item_arxiv_004"}, True, None),
        ("unregistered_name", "Noam Brown", {"name": "Noam Brown", "seen_in": "smp_item_x_researchers_002"}, True, None),
        ("new_card_pdf", "lab:qwen", {"url": "https://example.org/qwen/model-card.pdf"}, True, None),
        ("identity_changed", "person:andrej_karpathy", {"platform": "x", "old": "karpathy", "new": "karpathy"}, True, None),
        ("channel_broken", "smp_conn_mistral_blog", {"reason": "link_pattern matched 0 links"}, True, None),
        ("channel_broken", "smp_conn_x_researchers", {"reason": "401 Unauthorized"}, False, None),
        ("unregistered_name", "Physical Intelligence", {"name": "Physical Intelligence"}, False, None),
        ("new_card_pdf", "lab:deepseek", {"url": "https://example.org/deepseek/report.pdf"}, False,
         "PdfParseError: no text layer"),
        ("insight_published", "ins_523e2e6a27ff44ae", {"type": "open_model"}, True, None),
        ("insight_published", "ins_c816058128094c97", {"type": "compute_deal"}, True, None),
        ("identity_changed", "person:liam_fedus", {"platform": "github", "old": "liamfedus", "new": "lfedus"}, False, None),
        ("unregistered_name", "World Labs", {"name": "World Labs"}, True, None),
    ]
    outbox = [Outbox(id=f"smp_obx_{k:02d}", topic=topic, key=key, payload={**pl, "sample": True},
                     created_at=S.ago(days=r.uniform(0.05, 20)), processed_at=None if not done else S.ago(days=r.uniform(0, 0.04)),
                     handler={"unregistered_name": "register.discovery", "new_card_pdf": "register.cards",
                              "identity_changed": "register.identity", "channel_broken": "ops.repair",
                              "insight_published": "products.notify"}[topic] if done or err else None,
                     attempts=(3 if err else (1 if done else 0)), error=err)
              for k, (topic, key, pl, done, err) in enumerate(ob)]
    gaps = [
        ("smp_conn_x_researchers", "default", "lab:xai", 1.3, 0, "X API token expired; posts in this window not seen", "unavailable", None),
        ("smp_conn_mistral_blog", "default", "lab:mistral", 9, 0, "newsroom layout changed; no items parsed", "no_data", None),
        ("smp_conn_jobs", "default", "lab:anthropic", 30, 0, "job boards connector disabled (API migration)", "not_configured", None),
        ("prices:polygon", "daily", "IREN", 3, 2, "price provider returned no bar for the holiday session", "no_data", 1.5),
        ("smp_conn_edgar", "filings", "lab:anthropic", 12, 11, "EDGAR full-text search rate-limited for 6h", "unavailable", 10.5),
        ("smp_conn_hf_orgs", "default", "lab:qwen", 22, 21, "Hugging Face 429; one day of model uploads missing", "unavailable", 20),
        ("smp_conn_arxiv", "default", "lab:openai", 90, 0, "OpenAI rarely posts to arXiv; absence of papers is not evidence", "no_data", None),
    ]
    cov = [CoverageGap(id=f"smp_gap_{k:02d}", source=src, stream=stream, subject=subj, window_start=S.ago(days=a),
                       window_end=S.ago(days=b), reason=reason, kind=kind, created_at=S.ago(days=b),
                       resolved_at=S.ago(days=res) if res is not None else None)
           for k, (src, stream, subj, a, b, reason, kind, res) in enumerate(gaps)]
    reps = [
        ("channel", "smp_conn_mistral_blog", "index page layout changed; link_pattern matched 0 links", "open", 2.0),
        ("connection", "smp_conn_x_researchers", "401 Unauthorized for 4 runs; token rotation needed", "open", 0.2),
        ("channel", "smp_conn_deepmind_blog", "redirected to /discover/blog/ with new slugs", "in_progress", 1.0),
        ("source", "smp_conn_edgar", "exhibit PDFs without text layer; OCR not enabled", "open", 1.8),
        ("channel", "smp_conn_hf_orgs", "org renamed: mistralai → mistral-ai", "done", 15),
        ("channel", "smp_conn_bluesky", "handle silent for 10 days", "open", 0.8),
        ("connection", "smp_conn_jobs", "board API migration (Greenhouse v1 → v2)", "dismissed", 30),
    ]
    repairs = [RepairRequest(request_id=f"smp_rep_{k:02d}", kind=kind, ref=ref, connection_id=ref if ref.startswith("smp_conn") else None,
                             reason=reason, details={"sample": True, "attempts": r.randint(1, 4)}, status=st,
                             created_at=S.ago(days=d), resolved_at=S.ago(days=d - 0.5) if st in ("done", "dismissed") else None)
               for k, (kind, ref, reason, st, d) in enumerate(reps)]
    db.add_all(outbox + cov + repairs)
    out.update(outbox=len(outbox), coverage_gaps=len(cov), repair_requests=len(repairs))

    # -- quality: evals, scorecards, trials, gold labels -----------------------------------------------------------------
    sens = [{"table": "materiality", "row": "m6", "column": "novelty", "from": ">= 0.4", "to": ">= 0.3", "kendall_tau": 0.93, "sensitive": False},
            {"table": "materiality", "row": "m6", "column": "novelty", "from": ">= 0.4", "to": ">= 0.5", "kendall_tau": 0.71, "sensitive": True},
            {"table": "materiality", "row": "m7", "column": "novelty", "from": ">= 0.4", "to": ">= 0.5", "kendall_tau": 0.88, "sensitive": False},
            {"table": "materiality", "row": "m10", "column": "novelty", "from": ">= 0.3", "to": ">= 0.4", "kendall_tau": 0.79, "sensitive": True},
            {"table": "materiality", "row": "m4", "column": "corroboration", "from": ">= 2", "to": ">= 2.1", "kendall_tau": 1.0, "sensitive": False}]
    evals_def = [
        ("full", "L1-L4", 0.08, True, {"ndcg_at_10": 0.81, "precision_at_10": 0.7, "quote_verification_rate": 0.992, "er_f1": 0.94, "gate_recall": 0.9, "trial_count": 8, "sensitivity": sens}),
        ("gate", "gate", 1.1, True, {"gate_recall": 0.91, "false_drop_rate": 0.04, "cases": 120}),
        ("L5", "L5", 2.0, None, {"forward_hit_rate": 0.58, "settled": 31, "pending": 12}),
        ("L3", "L3", 3.0, False, {"judge_agreement": 0.71, "kappa": 0.48, "threshold": 0.6}),
        ("L2", "L2", 5.2, True, {"extract_f1": 0.88, "abstain_rate": 0.06, "cases": 80}),
        ("L1", "L1", 7.0, True, {"schema_valid": 1.0, "quote_verbatim": 0.995, "cases": 200}),
        ("full", "L1-L4", 9.0, False, {"ndcg_at_10": 0.74, "precision_at_10": 0.6, "quote_verification_rate": 0.981, "er_f1": 0.93, "gate_recall": 0.84}),
        ("gate", "gate", 14, True, {"gate_recall": 0.88, "false_drop_rate": 0.05, "cases": 110}),
        ("L4", "L4", 16, True, {"event_study_car_1d": 0.012, "tier_vs_proxy_spearman": 0.34, "p_value": 0.03}),
        ("full", "L1-L4", 23, True, {"ndcg_at_10": 0.79, "precision_at_10": 0.7, "quote_verification_rate": 0.989, "er_f1": 0.94, "gate_recall": 0.87}),
    ]
    evals = [EvalRun(id=f"smp_eval_{k:02d}", suite=suite, level=level, fingerprint=_h("eval", k),
                     card={"models": {"triage": ROLE_MODEL["triage"], "extract": ROLE_MODEL["extract"], "judge": ROLE_MODEL["judge_a"]},
                           "prompts": {"triage": "triage@1", "news_reader": "news_reader@1"}, "cutoff_overlap": False,
                           "dataset": "golden_replay_2026q4", "sample": True},
                     metrics=m, passed=passed, trial_id=f"smp_trial_{k % 8:02d}" if k in (1, 4) else None,
                     created_at=S.ago(days=d))
             for k, (suite, level, d, passed, m) in enumerate(evals_def)]
    period = now.strftime("%Y-%m")
    sc_def = [("source", "smp_conn_openai_news", 46, 0.14, 0.72, 1.0, 1.1), ("source", "smp_conn_anthropic_news", 39, 0.16, 0.69, 1.0, 1.0),
              ("source", "smp_conn_x_researchers", 34, 0.27, 0.48, 1.0, 0.7), ("source", "smp_conn_edgar", 22, 0.12, 0.77, 1.0, 1.2),
              ("source", "smp_conn_arxiv", 18, 0.24, 0.5, 0.8, 0.8), ("source", "smp_conn_hf_orgs", 31, 0.19, 0.61, 1.0, 1.0),
              ("type", "compute_deal", 28, 0.15, 0.71, 1.0, 1.1), ("type", "financing", 33, 0.18, 0.66, 1.0, 1.0),
              ("type", "talent_move", 25, 0.22, 0.56, 1.0, 0.9), ("type", "open_model", 41, 0.17, 0.68, 1.0, 1.0),
              ("type", "pricing", 19, 0.13, 0.79, 1.0, 1.15), ("type", "safety_event", 7, 0.29, 0.43, 1.0, None),
              ("agent", "news_reader", 120, 0.16, 0.7, 1.0, 1.0), ("agent", "filing_reader", 44, 0.11, 0.8, 1.0, 1.1),
              ("agent", "post_reader", 63, 0.25, 0.52, 1.0, 0.85), ("agent", "bull_analyst", 15, 0.31, 0.4, 0.5, 0.4),
              ("agent", "bear_analyst", 15, 0.2, 0.6, 0.5, 0.6),
              ("prompt", "triage@1", 300, 0.14, 0.74, 1.0, 1.0), ("prompt", "news_reader@1", 120, 0.16, 0.7, 1.0, 1.0),
              ("prompt", "judge@1", 88, 0.18, 0.66, 1.0, None)]
    cards = [Scorecard(id=f"smp_sc_{k:02d}", dimension=dim, key=key, period=period, n=n_, brier=b, hit_rate=h,
                       rank_ic=round(r.uniform(-0.05, 0.2), 3), pm_cost=round(r.uniform(0, 0.4), 3),
                       t_stat=round(r.uniform(0.2, 2.8), 2), weight=w, proposed_weight=pw, detail={"sample": True},
                       created_at=S.ago(days=0.3))
             for k, (dim, key, n_, b, h, w, pw) in enumerate(sc_def)]
    trials_def = [
        ("Lowering the m6 novelty bar to 0.3 lifts recall for capability releases without hurting precision",
         {"rules/materiality": {"m6.novelty": ">= 0.3"}}, "ndcg_at_10", (0.79, 0.81), "promoted", "challenger beats champion beyond the CI (+0.02, n=120)", 3),
        ("Triage batch of 20 instead of 12 keeps recall and halves triage cost",
         {"blocks/insights.triage": {"batch": 20}}, "gate_recall", (0.9, 0.86), "rejected", "recall dropped 4 points; outside tolerance", 6),
        ("gpt-5-mini as extract fallback instead of gpt-5.2", {"model_profile/extract": {"fallback_models": ["openai/gpt-5-mini"]}},
         "extract_f1", (0.88, 0.83), "rejected", "F1 −0.05 on L2 cases", 9),
        ("Second judge (gemini-3-pro) only on critical tier", {"blocks/insights.judge": {"jury": "critical_only"}},
         "judge_agreement", (0.71, 0.72), "promoted", "no loss in agreement, −38% judge cost", 12),
        ("Route talent moves for tier-2 people to digest, not alert", {"rules/routing": {"r3.person_tier": "<= 1"}},
         "precision_at_10", (0.7, 0.7), "open", None, 1),
        ("news_reader@2 prompt with explicit abstain criteria", {"prompt/news_reader": 2}, "abstain_rate",
         (0.06, 0.04), "open", None, 0.5),
        ("Prefilter: drop aggregator domains before clustering", {"rules/prefilter": {"aggregators": "drop"}},
         "gate_recall", (0.88, 0.89), "promoted", "+1 point recall, −11% stories to triage", 20),
        ("Cluster join threshold 0.82 → 0.78", {"blocks/insights.cluster": {"join": 0.78}}, "duplicate_rate",
         (0.05, 0.08), "rejected", "duplicate alerts up 3 points", 25),
    ]
    trials = [Trial(id=f"smp_trial_{k:02d}", hypothesis=h, config=cfg, config_hash=_h("trial", k, n=12),
                    author=r.choice(["user:admin", "agent:calibration_researcher"]), metric=metric,
                    champion={"value": a, "ci": [round(a - 0.03, 3), round(a + 0.03, 3)]},
                    challenger={"value": b, "ci": [round(b - 0.03, 3), round(b + 0.03, 3)]}, decision=dec,
                    decided_by="code", reason=reason, created_at=S.ago(days=d + 1),
                    decided_at=S.ago(days=d) if dec != "open" else None)
              for k, (h, cfg, metric, (a, b), dec, reason, d) in enumerate(trials_def)]
    labels = ["critical", "high", "medium", "low", "irrelevant"]
    gold = [GoldLabel(id=f"smp_gold_{k:03d}", pack="frontier", story_id=None, item_key=f"smp_gold_item_{k // 2:03d}",
                      audience="investment" if k % 4 < 2 else "ai_team", label=r.choices(labels, [1, 3, 4, 4, 2])[0],
                      rater="user:admin" if k % 2 == 0 else "jury:openai/gpt-5.2",
                      split=r.choice(["validation", "validation", "held_out", "calibration"]),
                      note=f"{r.choice(HEADLINES)} (sample)", created_at=S.ago(days=r.uniform(1, 60)))
            for k in range(48)]
    db.add_all(evals + cards + trials + gold)
    out.update(eval_runs=len(evals), scorecards=len(cards), trials=len(trials), gold_labels=len(gold))

    # -- model benchmarks + experiment cards ---------------------------------------------------------------------------
    proto = {"benchmark_version": "swe_bench_verified@2026-09", "evaluation_protocol": "lab-reported, pass@1",
             "context_tokens": 128000, "score_unit": "percent", "price_basis": "list price, USD per Mtok"}
    mb_def = [
        ("deepseek/deepseek-v4", "lab:deepseek", 74.2, 0.28, 1.1, "MIT", 1.1),
        ("qwen/qwen3.5-coder-32b", "lab:qwen", 69.8, 0.2, 0.8, "Apache-2.0", 3.3),
        ("mistralai/devstral-2", "lab:mistral", 66.5, 0.4, 2.0, "Apache-2.0", 12),
        ("openai/gpt-5.2", "lab:openai", 80.1, 1.25, 10.0, "proprietary", 40),
        ("google/gemini-3-pro", "lab:google_deepmind", 78.4, 2.0, 12.0, "proprietary", 30),
        ("xai/grok-5", "lab:xai", 75.0, 3.0, 15.0, "proprietary", 8),
        ("moonshot/kimi-k3", "lab:moonshot", 71.3, 0.6, 2.5, "modified-MIT", 5),
        ("meta/llama-5-70b", "lab:meta_ai", 61.0, 0.35, 0.4, "llama-community", 19),
        ("zhipu/glm-5", "lab:zhipu", 70.4, 0.5, 2.2, "MIT", 7),
    ]
    mbs = []
    for k, (model, lab, score, pin, pout, lic, d) in enumerate(mb_def):
        blended = round((3 * pin + pout) / 4, 4)
        common = dict(model=model, lab=lab, licence=lic, available_at=S.ago(days=d), created_at=S.ago(days=d))
        if hasattr(ModelBenchmark, "protocol"):
            common["protocol"] = proto
        mbs.append(ModelBenchmark(id=f"smp_mb_{k:02d}a", benchmark="swe_bench_verified", score=score, usd_in=pin,
                                  usd_out=pout, usd_per_mtok=blended, source=f"item:smp_item_hf_orgs_{k:03d}", **common))
        mbs.append(ModelBenchmark(id=f"smp_mb_{k:02d}b", benchmark="_price", score=None, usd_in=pin, usd_out=pout,
                                  usd_per_mtok=blended, source="openrouter:sample", **common))
    db.add_all(mbs)
    out["model_benchmarks"] = len(mbs)
    db.flush()

    taken = set(db.execute(select(ExperimentCard.insight_id)).scalars())
    cands = [i for i in db.execute(select(Insight).order_by(Insight.available_at.desc())).scalars()
             if i.id not in taken and (((i.audience_takes or {}).get("ai_team") or {}).get("adopt") == "trial"
                                       or i.type in ("open_model", "release", "capability", "pricing"))][:6]
    exps = []
    statuses = [("running", None), ("proposed", None), ("passed", {"score": 79.4, "usd_per_mtok": 0.48, "notes": "beat incumbent by +2.4 at 1/8 the price"}),
                ("failed", {"score": 74.9, "usd_per_mtok": 1.9, "notes": "regressed on tool-use subset"}),
                ("abandoned", {"notes": "licence review blocked use on client data"}), ("proposed", None)]
    for k, ins in enumerate(cands):
        st, outc = statuses[k % len(statuses)]
        model = (((ins.features or {}).get("type_fields") or {}).get("model")) or mb_def[k % len(mb_def)][0]
        exps.append(ExperimentCard(
            id=f"smp_exp_{k:02d}", insight_id=ins.id, model=model,
            hypothesis=f"{model} vs anthropic/claude-sonnet-5-5: at least +2 on swe_bench_verified on our eval at no higher blended $/Mtok.",
            eval_suite="frontier_ai_team_v1", dataset="golden_replay_2026q4", expected_cost_usd=round(25 * r.uniform(0.3, 2.0), 2),
            success_threshold={"benchmark": "swe_bench_verified", "min_score": 79.0, "max_usd_per_mtok": 6.0,
                               "incumbent": "anthropic/claude-sonnet-5-5"},
            time_box_days=5, status=st, outcome={**outc, "sample": True} if outc else None, owner=DEMO_USER,
            evidence_ids=list(ins.evidence_ids or [])[:3], created_at=S.ago(days=2 + 3 * k),
            decided_at=S.ago(days=1 + 3 * k) if st in ("passed", "failed", "abandoned") else None))
    db.add_all(exps)
    out["experiment_cards"] = len(exps)

    # -- register: candidates + resolution queue -------------------------------------------------------------------
    cand_def = [
        ("lab", "inception labs", "Inception Labs", ["arxiv_affiliations", "hf_trending"], 0.86, "open"),
        ("lab", "physical intelligence", "Physical Intelligence", ["news_mentions", "funding_rounds"], 0.81, "open"),
        ("lab", "world labs", "World Labs", ["news_mentions", "x_follow_graph"], 0.77, "open"),
        ("lab", "liquid ai", "Liquid AI", ["hf_trending", "arxiv_affiliations"], 0.69, "open"),
        ("person", "noam brown", "Noam Brown", ["x_follow_graph", "card_contributors"], 0.83, "open"),
        ("person", "lilian weng", "Lilian Weng", ["x_follow_graph", "talent_moves"], 0.79, "open"),
        ("person", "jason wei", "Jason Wei", ["card_contributors", "arxiv_authorship"], 0.72, "open"),
        ("stealth", "ex-gemini london", "Stealth lab (ex-Gemini post-training team, London)", ["job_posts", "talent_moves"], 0.66, "open"),
        ("channel", "mistral docs changelog", "Mistral docs changelog", ["site_map_diff"], 0.62, "open"),
        ("identity", "bsky karpathy", "@karpathy.bsky.social → person:andrej_karpathy", ["declared_link"], 0.58, "open"),
        ("lab", "magic dev", "Magic", ["funding_rounds"], 0.55, "rejected"),
        ("lab", "reka ai", "Reka AI", ["hf_trending"], 0.6, "expired"),
        ("identity", "github karpathy", "github:karpathy → person:andrej_karpathy", ["declared_link"], 0.9, "promoted"),
    ]
    cands_rows = [Candidate(id=f"smp_cand_{k:02d}", kind=kind, key=key, name=name, sources=srcs,
                            evidence=[{"item": f"smp_item_arxiv_{k:03d}", "note": "mentioned with a registered lab (sample)"}],
                            features={"mentions_30d": r.randint(3, 40), "registered_coauthors": r.randint(0, 6),
                                      "funding_usd_m": r.choice([None, 50, 300, 1000])},
                            score=score, status=st, linked_entity="person:andrej_karpathy" if st == "promoted" else None,
                            first_seen=S.ago(days=r.uniform(5, 60)), last_evidence_at=S.ago(days=r.uniform(0.2, 5)),
                            decided_at=S.ago(days=2) if st != "open" else None)
                  for k, (kind, key, name, srcs, score, st) in enumerate(cand_def)]
    rq_def = [
        ("person:jan_leike", "s2:author/2108435", 0.84, "low_confidence", "open"),
        ("person:liam_fedus", "github:lfedus", 0.79, "id_remap", "open"),
        ("person:mark_chen", "s2:author/1453890", 0.61, "ambiguous_surname", "open"),
        ("person:yang_zhilin", "openalex:A5023388110", 0.73, "low_confidence", "open"),
        ("person:misha_laskin", "x:mishalaskin", 0.68, "low_confidence", "open"),
        ("person:chris_olah", "orcid:0000-0002-5711-2817", 0.52, "ambiguous_surname", "open"),
        ("person:jared_kaplan", "s2:author/2053807", 0.91, "low_confidence", "judged"),
        ("person:mira_murati", "linkedin:mira-murati-x", 0.44, "low_confidence", "dismissed"),
    ]
    rq = [ResolutionQueueItem(id=f"smp_rq_{k:02d}", a=a, b=b, probability=p, weight=round(r.uniform(2, 9), 2),
                              evidence=[{"signal": "coauthor_overlap", "value": r.randint(1, 9)},
                                        {"signal": "affiliation_match", "value": r.choice([True, False])},
                                        {"signal": "name_jaro_winkler", "value": round(r.uniform(0.85, 1.0), 3)}],
                              reason=reason, status=st, verdict="same" if st == "judged" else None,
                              created_at=S.ago(days=r.uniform(0.5, 14)), decided_at=S.ago(days=0.4) if st != "open" else None)
          for k, (a, b, p, reason, st) in enumerate(rq_def)]
    db.add_all(cands_rows + rq)
    out.update(register_candidates=len(cands_rows), resolution_queue=len(rq))
    db.flush()
    return out
