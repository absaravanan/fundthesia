# D. Quant, alpha-mining, allocation and risk agents (raw notes, 2026-11-12)

Repo stats come from the GitHub API on 2026-11-12. MASS, Alpha-GPT and the FinGPT-Forecaster numbers come from search. All results are self-reported and none has been independently replicated.

## Tier 1: hypothesis → code → backtest loops

| Repo | Stars / push / licence | Loop | Validation | Reported result | Weakness |
|---|---|---|---|---|---|
| [microsoft/RD-Agent](https://github.com/microsoft/RD-Agent) + [Qlib](https://github.com/microsoft/qlib) ([R&D-Agent(Q), arXiv 2505.15155](https://arxiv.org/abs/2505.15155), NeurIPS 2025) | 15.4k + 50.2k / 2026-10/11 / MIT | **Research: hypothesis from feedback history; a bandit picks factor work or model work. Development: the Co-STEER code agent writes code, Qlib backtests it, and an analysis agent writes feedback to a knowledge base** | Fixed train/valid/test split. IC/ICIR/ARR/MDD. Correlation dedup against the factor library. No multiple-testing correction | About 2× ARR with 70% fewer factors, for under $10 of LLM spend | Test window reused across iterations (snooping). A-share focus |
| [AlphaAgent](https://github.com/RndmVariableQ/AlphaAgent) ([KDD 2025, arXiv 2502.16789](https://arxiv.org/abs/2502.16789)) | 432 / 2026-07 / none | Idea → Factor → Eval | **Anti-decay controls: an AST originality penalty, LLM-judged hypothesis↔factor alignment, and a complexity penalty** | Better hit ratio and slower decay than GP, RL and RD-Agent | README rewritten into a "FactorZoo" DSL |
| [QuantaAlpha](https://github.com/QuantaAlpha/QuantaAlpha) | 1.7k / 2026-06 / none | Built on RD-Agent. Diversified planning, trajectory-level mutation and crossover | Test period 2022–25, IC reported per year | CSI300 IC 0.047, IR 0.65 (GPT-5.2). Zero-shot transfer to S&P500 +19% | A fork claims to fix test leakage (red flag). Successor QuantaAlpha-claw adds lineage and stricter walk-forward |
| [Miasyster/QuantGPT](https://github.com/Miasyster/QuantGPT) | 509 / 2026-11 / MIT | Claude plus 15 MCP tools | 4-test anti-overfit battery, walk-forward, self-correlation dedup, OOS live tracking | 3 WorldQuant BRAIN factors at Sharpe 1.6–1.8 | — |
| [Argithun/AlphaSpire](https://github.com/Argithun/AlphaSpire) | 134 / 2026-10 | Forum post → hypothesis via 6 LangGraph specialists. **Blind, weighted peer review (evidence, economic logic, feasibility), then deterministic ranking** | BRAIN simulation | — | Too many simulations can lock the BRAIN account |
| [khakhasshi/LLM_QUANT_FACTORY](https://github.com/khakhasshi/LLM_QUANT_FACTORY) | 72 / PolyForm-NC | Factor factory | **The most rigorous: rolling OOS, DSR, PBO, FDR, parameter-neighbourhood stability, cost and capacity gates. Hidden test details never enter the LLM context. Rewards marginal portfolio contribution** | — | — |
| [mirror29/inalpha](https://github.com/mirror29/inalpha) | 53 / 2026-11 / AGPL | 79 factors with lineage. **"Decay watch" and factor timing by rolling Rank IC. Economic-story gate** | Multiple-testing checks. Risk engine enforced at the HTTP boundary. LLM changes are diffs judged on frozen data. Nothing is auto-promoted | — | — |
| [CosmosAlpha](https://github.com/wzhmtldswz/CosmosAlpha) | 10 / MIT | Chain, MCTS and graph search over factor expressions | — | — | — |
| [imbue-bit/AlphaGPT](https://github.com/imbue-bit/AlphaGPT) | 3.2k / Apache | RL factor factory (not an LLM) | — | — | — |
| [AlphaForge](https://github.com/DulyHao/AlphaForge) (AAAI 2025) | 444 / stale 2024-09 | Generative-predictive alpha mining with **factor weights re-learned each period** | — | — | — |
| Alpha-GPT ([arXiv 2308.00016](https://arxiv.org/abs/2308.00016)) | No official repo (community: parthmodi152/alpha-gpt) | Human-in-the-loop alpha mining | — | — | — |

## Tier 2: multi-agent decision systems
- **[TradingAgents-CN](https://github.com/hsliuping/TradingAgents-CN)** (32.9k, 2026-09, open core plus a proprietary app). Fork of TradingAgents for A-shares and HK, using Tushare/AkShare and DeepSeek/Qwen/GLM, with FastAPI + Vue + Mongo. No rigorous backtest.
- **[HuaYaoAI/FinGenius](https://github.com/HuaYaoAI/FinGenius)** (2.7k, stale 2025-08, GPL). "Research–Battle" design: 6 MCP agents (sentiment, hot-money/龙虎榜, risk/policy, technical, chip concentration, big-order flow) debate and then vote. No evaluation.
- **[ValueCell](https://github.com/ValueCell-ai/valuecell)** (11k, 2026-03, Apache). DeepResearch, Strategy and News agents connected over A2A. Stalled, no evaluation.
- **[QuantAgent → QuantHarness](https://github.com/Y-Research-SBU/QuantAgent)** (2.9k, MIT, [arXiv 2509.09995](https://arxiv.org/abs/2509.09995)). Indicator, pattern (vision), trend and decision agents trading price-only at high frequency. Validated only by short-window directional accuracy.
- **QuantDinger** (13.7k) and **[AutoHedge](https://github.com/The-Swarm-Corporation/AutoHedge)** (6.7k, MIT). Trading-OS projects with little validation.

## Tier 3: allocation, risk and foundation models
- **[FinRL](https://github.com/AI4Finance-Foundation/FinRL)** (17k). Its **FinRL_DeepSeek** add-on ([arXiv 2502.07393](https://arxiv.org/abs/2502.07393)) has an LLM score news for recommendation and risk, and those scores modulate PPO / CVaR-PPO. Gains are modest and appear only in bear regimes.
- **[MASS](https://github.com/gta0804/MASS)** ([arXiv 2505.10278](https://arxiv.org/abs/2505.10278)). Up to 512 heterogeneous investor agents whose aggregate decisions build the portfolio. The agent mix is learned, and excess return grows with agent count. Risk of overfitting the agent mix.
- **[SilvioBaratto/optimizer](https://github.com/SilvioBaratto/optimizer)** (177, 2026-11). **"The LLM chooses, the optimizer computes."** A deepagents/LangGraph layer sits on top of skfolio (HRP, HERC, NCO, Black-Litterman views). Paper trades need human approval, and import-boundary tests enforce the separation.
- **[Kronos](https://github.com/shiyu-coder/Kronos)** (47.7k, AAAI 2026). Foundation model on tokenised OHLCV data (4M–499M params). Useful as a baseline or feature, not as an agent.

## Common weaknesses
Test windows are reused across LLM iterations. Pretrained knowledge leaks future information. Results are gross single-run IC with no deflation. Strong China/Qlib bias. **Almost no event- or text-driven factors: nearly everything is price/volume formulas.**

## Lessons for an AI-lab-events → scored-signals system
1. RD-Agent loop: hypothesis with an economic story → executable signal spec → deterministic backtest → feedback stored in a knowledge base.
2. Each signal states its mechanism ("model launch → capex beneficiaries re-rate within 5 days"), and an LLM judge checks that the mechanism matches the code (AlphaAgent, inalpha).
3. Originality penalty plus marginal-contribution reward, not stand-alone IC.
4. A sealed holdout that never enters the LLM's context, plus walk-forward testing.
5. Log every trial and apply DSR, PBO and FDR across the full hypothesis count.
6. Point-in-time: stamp each event with its first-public timestamp and replay as of that time.
7. Decay tracking: lineage, rolling Rank IC and half-life, and automatic retirement.
8. **Event studies, not formulas:** abnormal returns over 1/5/20 days against sector or AI-basket benchmarks, with cost gates.
9. Debate panels for qualitative scoring, with a quantitative layer underneath.
10. LLM proposes, code decides: risk lives at the boundary, and promotion needs human approval.
