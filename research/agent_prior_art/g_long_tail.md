# G. Long tail: 34+ further repos (raw notes, 2026-11-12)

Mined from [LLMQuant/awesome-trading-agents](https://github.com/LLMQuant/awesome-trading-agents), [georgezouq/awesome-ai-in-finance](https://github.com/georgezouq/awesome-ai-in-finance), [wilsonfreitas/awesome-quant](https://github.com/wilsonfreitas/awesome-quant) (161 LLM/agent candidates), and the GitHub topics ai-hedge-fund, trading-agents, llm-trading and financial-agents. Stars and push dates come from the GitHub API. "Active" means pushed on or after about 2026-08-15. The search API hit its rate limit, so repos below about 20 stars are only partly covered. The survey reference is Ding et al., [arXiv 2408.06361](https://arxiv.org/abs/2408.06361).

| Repo | Stars | Status | What it does | Idea to borrow |
|---|---|---|---|---|
| [ZhuLinsen/daily_stock_analysis](https://github.com/ZhuLinsen/daily_stock_analysis) | 71k | active | Scheduled multi-market analysis with a pushed dashboard | Low-cost scheduled digest |
| [HKUDS/Vibe-Trading](https://github.com/HKUDS/Vibe-Trading) | 38.1k | active | Research → strategy code → backtest → shadow account | Rejects strategies whose output target shifts (look-ahead); treats truncated worker replies as incomplete |
| [xbtlin/ai-berkshire](https://github.com/xbtlin/ai-berkshire) | 17.1k | active | Persona value-investing agents run inside Claude Code/Codex | Coding-agent harness as the runtime |
| [OpenByteInc/QuantDinger](https://github.com/OpenByteInc/QuantDinger) | 13.7k | active | Agentic trading OS | One workspace for factors and execution |
| [NoFxAiOS/nofx](https://github.com/NoFxAiOS/nofx) | 13.3k | active | Multi-asset AI trading terminal | — |
| [LuckyOne7777/LLM-Trading-Lab](https://github.com/LuckyOne7777/LLM-Trading-Lab) | 7.6k | stale | ChatGPT runs a real-money micro-cap portfolio in public | Public forward test |
| [TraderAlice/OpenAlice](https://github.com/TraderAlice/OpenAlice) | 7.4k | active | Connects Claude Code/Codex to market data and accounts | **Git-backed research workspaces; a thesis becomes a recurring "Issue" with stated falsifiers** |
| [simonlin1212/TradingAgents-astock](https://github.com/simonlin1212/TradingAgents-astock) | 4.0k | active | TradingAgents for A-shares | Market-specific analyst roles |
| [Y-Research-SBU/QuantHarness](https://github.com/Y-Research-SBU/QuantHarness) | 2.9k | active | Agents trade from charts at high frequency | Vision on charts |
| [wquguru/nof0](https://github.com/wquguru/nof0) | 2.75k | stale | Open rebuild of Alpha Arena | Same capital and prompts across models |
| [TNT-Likely/PanWatch](https://github.com/TNT-Likely/PanWatch) | 2.5k | active | Portfolio monitoring and alerts built on TradingAgents | Alert layer on top of a debate engine |
| [chrisworsey55/atlas-gic](https://github.com/chrisworsey55/atlas-gic) | 2.4k | active | 25+ agents in 4 layers | **Prompts treated as weights with Sharpe as the loss; "Darwinian" agent weights** |
| [ginlix-ai/LangAlpha](https://github.com/ginlix-ai/LangAlpha) | 2.3k | active | "Claude Code for markets" | — |
| [Lumiwealth/lumibot](https://github.com/Lumiwealth/lumibot) | 2.2k | active | Agent trading framework with 12 brokers | Same agent code for backtest and live |
| [olaxbt/ai-market-maker](https://github.com/olaxbt/ai-market-maker) | 2.1k | active | Crypto desk agents on LangGraph | **Hard Risk Guard veto; data pinned with a sha256 manifest so reruns are reproducible** |
| [oficcejo/aiagents-stock](https://github.com/oficcejo/aiagents-stock) | 2.1k | active | A-share analyst team with sector-rotation alerts | Threaded batch analysis |
| [mnemox-ai/tradememory-protocol](https://github.com/mnemox-ai/tradememory-protocol) | 1.4k | active | MCP memory and "brake" | **Recall puts past losses first; tamper-evident decision audit** |
| [HammerGPT/Hyper-Alpha-Arena](https://github.com/HammerGPT/Hyper-Alpha-Arena) | 1.2k | active | Live futures arena across models | — |
| [ygwyg/MAHORAGA](https://github.com/ygwyg/MAHORAGA) | 871 | stale | Agent driven by social sentiment | — |
| [dragon1086/prism-insight](https://github.com/dragon1086/prism-insight) | 808 | active | Korean-market pipeline | — |
| [MingyuJ666/Stockagent](https://github.com/MingyuJ666/Stockagent) | 719 | stale | Simulated market (TIST) | Synthetic market avoids contamination |
| [TauricResearch/Trading-R1](https://github.com/TauricResearch/Trading-R1) | 662 | active | RL-trained reasoning model that writes trading theses | Rewards based on outcomes |
| [Miasyster/QuantGPT](https://github.com/Miasyster/QuantGPT) | 509 | active | Claude with 15 MCP tools for factor work | **`diagnose_factor` names the failure mode; anti-overfit battery** |
| [kweinmeister/agentic-trading](https://github.com/kweinmeister/agentic-trading) | 254 | active | ADK plus A2A demo | A2A protocol |
| [FreedomIntelligence/TwinMarket](https://github.com/FreedomIntelligence/TwinMarket) | 229 | stale | Investor-behaviour simulation (NeurIPS'25) | Digital twins of investors |
| [OnePunchMonk/AgentQuant](https://github.com/OnePunchMonk/AgentQuant) | 221 | active | Reproducible strategy research | Inspectable artifacts |
| [flash131307/multi-agent-investment](https://github.com/flash131307/multi-agent-investment) | 207 | stale | ReAct, FinBERT and planner agents | **Deterministic fusion instead of an LLM judge** |
| [Xtra-Computing/CryptoTrade](https://github.com/Xtra-Computing/CryptoTrade) | 166 | stale | Reflective crypto trading (EMNLP'24) | — |
| [qrak/LLM_trader](https://github.com/qrak/LLM_trader) | 141 | active | Chart and indicator paper trading | **Publishes prompt, memory and response every cycle; reports P&L net of inference cost** |
| [paperswithbacktest/pwb-alphaevolve](https://github.com/paperswithbacktest/pwb-alphaevolve) | 132 | stale | AlphaEvolve-style evolution of strategy code | Evolutionary search |
| [DVampire/FinWorld](https://github.com/DVampire/FinWorld) | 132 | stale | Benchmark platform for RL, ML and LLM methods | — |
| [chase-manning/ai-hedge-fund](https://github.com/chase-manning/ai-hedge-fund) | 97 | active | Claude proposes, a deterministic gate decides | **Forward-only shadow books with 4 rule-based baselines, scored on calibration and cost** |
| [alex-jb/orallexa-ai-trading-agent](https://github.com/alex-jb/orallexa-ai-trading-agent) | 72 | active | Fuses 8 signals; Bull/Bear/Judge | Self-tuning signal weights |
| [HephaestLab/TraderHarness](https://github.com/HephaestLab/TraderHarness) | 43 | active | Leakage-resistant backtester | **Point-in-time masking of all data paths; deterministic, fingerprinted runs exported as trajectories** |
| [BijectiveLabs/bitra](https://github.com/BijectiveLabs/bitra) | 47 | active | "Agents propose, system decides" | — |
| [Tomortec/CryptoTradingAgents](https://github.com/Tomortec/CryptoTradingAgents) | 287 | stale | Crypto fork of TradingAgents | — |
| [arteemg/AutoHypothesis](https://github.com/arteemg/AutoHypothesis) | 75 | stale | Agentic hypothesis research | — |

No official code was found for HedgeAgents, MarketSenseAI, TradExpert or FLAG-Trader.

## The 5 most interesting
1. **atlas-gic**: weekly, the worst agent by rolling Sharpe gets one prompt edit. The edit runs for 5 days, then is kept (git commit) or reverted (git reset). Agent weights range from 0.3 to 2.5 and are nudged ±5% each day. This gives online self-improvement without fine-tuning.
2. **chase-manning/ai-hedge-fund**: Claude outputs weights, probabilities, stops and a thesis. Pure-function code owns limits, sizing and orders, and fails closed. Evaluation is forward-only against shadow books and baselines, scored on calibration and cost.
3. **TraderHarness**: point-in-time masking with anonymised dates and names, one order path, and fingerprinted, replayable runs.
4. **tradememory-protocol**: memory used as a risk brake. Similar past losses are surfaced before a new action, and decisions go into an audit trail.
5. **QuantGPT**: diagnostic MCP tools (score, diagnose, anti-overfit, walk-forward) turn research into a closed loop.

Runners-up: OpenAlice (git workspaces plus recurring thesis reviews with falsifiers) and qrak/LLM_trader (radical transparency, P&L net of LLM cost).

## Caveats
Several high-star repos are retail products. Stars on newer repos may be inflated. All performance figures are self-reported.
