# deepagents: code-level deep dive (2026-11-13)

## 1. Facts
- **Repo:** langchain-ai/deepagents. About 31.3k stars. Very active: last commit 2026-11-12, and the SDK is at `deepagents==0.7.37`, released 2026-11-12.
- **Licence:** MIT (root and `libs/deepagents/LICENSE` checked).
- **Language:** Python. JS lives in a separate repo.
- **Main dependencies:** `langchain>=1.5,<2`, `langchain-core>=1.8`, `langchain-anthropic`, `langchain-google-genai`, `langsmith`, `wcmatch`. Extras: aws, quickjs, video.
- **Monorepo layout** (`libs/`):
  - `deepagents` (the SDK)
  - `code` (a CLI coding agent)
  - `acp`, `talon`, `partners`
  - `evals` (harbor and clbench adapters, a unified scorecard)
- **Examples:** `examples/deep_research`, `rubric_middleware`, `async-subagent-server`, `text-to-sql-agent`, and others.

## 2. Architecture map
`deepagents/graph.py::create_deep_agent(model, tools, system_prompt, middleware, subagents, skills, memory, permissions, backend, interrupt_on, response_format, state_schema, context_schema, checkpointer, store, …)` builds a **langchain `create_agent` with a middleware stack** and returns a `CompiledStateGraph` with `recursion_limit=9999`.

The main stack, in order (`graph.py:921-1004`):
1. `FilesystemMiddleware(backend, permissions)` provides the `ls`, `read_file`, `write_file`, `edit_file`, `glob`, `grep` and `execute` tools.
2. `SubAgentMiddleware(subagents)` provides the `task(description, subagent_type)` tool. A general-purpose subagent is inserted automatically.
3. `_ParentNotifierMiddleware`
4. `create_summarization_middleware(model, backend)`
5. `PatchToolCallsMiddleware`
6. Optional `AsyncSubAgentMiddleware` (remote LangSmith deployments).
7. *User middleware is spliced in here.*
8. Profile extras.
9. `SkillsMiddleware`
10. Prompt-caching middlewares (Anthropic, Bedrock, Fireworks).
11. `MemoryMiddleware`
12. `HumanInTheLoopMiddleware(interrupt_on)`
13. `UnsupportedContentMiddleware`
14. `ModelRefusalMiddleware`
15. `_ToolExclusionMiddleware`

Backends (`backends/`) implement `BackendProtocol` (`protocol.py`):

| Backend | What it stores | Default? |
|---|---|---|
| `StateBackend` | files in graph state, so they are checkpointed | yes, `graph.py:684` |
| `StoreBackend` | LangGraph `BaseStore`, cross-thread, namespaced | no |
| `FilesystemBackend` | real disk | no |
| `LocalShellBackend` / `sandbox.py` | adds `execute` | no |
| `CompositeBackend` | routes by path prefix | no |
| `ContextHub` / `LangSmith` | remote | no |

## 3. Components worth reusing

### A. Sub-agent spawning via the `task` tool (`middleware/subagents.py`)
- **Spec types:**
  - `SubAgent`, a TypedDict: `name`, `description`, `system_prompt`, `tools`, `model`, `middleware`, `interrupt_on`, `skills`, `permissions`, `response_format`, and `mode` (default isolated, or an experimental `"fork"`);
  - `CompiledSubAgent`, which wraps any compiled graph.
- **Isolation.** By default the child gets only the task description. These state keys are never passed down or back: `messages`, `todos`, `structured_response`, `skills_metadata` and `rubric` (`_EXCLUDED_STATE_KEYS`).
- **Return path** (`_return_command_with_state_update`):
  - other state keys merge back only if they changed;
  - the parent receives **one `ToolMessage`**: if the child set `response_format`, its `structured_response` is serialized to JSON; otherwise it is the last non-empty AI text, with a fix for Anthropic's trailing empty `end_turn` message;
  - `artifact={"checkpoint_ns": ...}` lets a UI load the child's history.
- **Maps to:**
  - **deep-dive agent:** a supervisor that delegates, for example, `filings-analyst`, `hiring-signals`, `papers-reader` and `exposure-mapper`, each with its own model and a `response_format=Insight[]`;
  - **digest agents:** a PM-digest and an AI-team-digest subagent.
- **Adopt:** as a dependency. `deepagents` runs on LangGraph and accepts our Postgres checkpointer and store. Use `CompiledSubAgent` to wrap any deterministic subgraph we already have. **S–M.**

### B. Virtual filesystem and context offload (`middleware/filesystem.py`, `backends/*`)
- **Offload.** A tool result above `tool_token_limit_before_evict=20000` tokens is written to `/large_tool_results/…`, and the model sees only a pointer plus a preview. Users' oversized HumanMessages are evicted the same way (`_message_eviction.py`).
- **Composite backend.** `CompositeBackend` routes by prefix, for example `/memories/` to `StoreBackend` (persistent, namespaced per user or lab) and everything else to `StateBackend`, which lives in the thread checkpoint.
- **Permissions.** `FilesystemPermission(operations, paths, mode=allow|deny|interrupt)` rules are evaluated first-match. `interrupt` auto-installs HITL for matching paths.
- **Maps to:** the deep-dive scratchpad (`/brief.md`, `/evidence/*.json`, `/draft.md`) and a persistent per-lab memory of past deep dives.
- **Adopt:** use as a dependency, with a `StoreBackend` on our Postgres store. **S.**

### C. Planning tool (todos): **no longer on by default**
- **Status.** Since `0.7.0` (2026-07-29, CHANGELOG #4929), `create_deep_agent` has **no `TodoListMiddleware`**: no `write_todos` tool, no `todos` channel and no planning prompt. You restore it with `middleware=[TodoListMiddleware()]` from `langchain.agents.middleware`. Only the Codex harness profile re-adds it.
- **Takeaway.** Most READMEs and blog posts are out of date on this point. For our deep dive, add it explicitly, or better, make the plan a deterministic node, such as a brief generated from the register.
- **Effort:** S.

### D. HITL interrupts
- **What it is.**
  - `interrupt_on={"tool_name": True | InterruptOnConfig}` installs langchain's `HumanInTheLoopMiddleware`. A checkpointer is required.
  - Each subagent can have its own `interrupt_on`.
  - Path-based `interrupt` permissions merge into the same config, and the user's explicit entries win.
- **Resume.** It uses the standard LangGraph `interrupt()` and `Command(resume=...)` flow.
- **Maps to:**
  - approval before the deep-dive agent publishes a memo or triggers a PM alert outside the deterministic route rules;
  - register-agent edits (new lab, person or identity) that need analyst approval;
  - all routed through our inbox notifications.
- **Adopt:** dependency. **S.**

### E. Prompt caching (`middleware/_prompt_caching.py`, `memory.py`)
- **What it is.**
  - `_LazyAnthropicPromptCachingMiddleware` delegates to `langchain_anthropic`'s `AnthropicPromptCachingMiddleware` **only if `request.model` is a `ChatAnthropic` instance**. Bedrock and Fireworks equivalents are added when their packages are installed.
  - The stack order is chosen to protect the cache: profile middleware goes *before* memory, because memory changes the system prompt and would invalidate the cached prefix.
  - Fork-mode subagents warn against rewriting the inherited system prompt.
- **Pitfall for us.** We route through OpenRouter (`ChatOpenRouter`/`ChatOpenAI`), so **none of these middlewares fires**. To get cache hits on Anthropic through OpenRouter we must add `cache_control` blocks ourselves, in a small custom `wrap_model_call` middleware. **S.**

### F. Summarization (`middleware/summarization.py`)
- **What it is.** Compaction triggers at `("fraction", 0.85)` of the context window and keeps `("fraction", 0.10)`. An earlier tier truncates old tool-call `args` first. The full history is offloaded to the backend, so the agent can read it back.
- **Maps to:** long analyst-chat threads.
- **Adopt:** dependency (default). **S.**

### G. Rubric middleware (`middleware/rubric.py`, new)
- **What it is.**
  - When the agent would finish, a separate **grader sub-agent** scores the transcript against a caller-supplied rubric. The verdict is one of `satisfied`, `needs_revision` or `failed`, and each failing criterion carries a `gap`.
  - If the verdict is `needs_revision`, the feedback is injected as a HumanMessage and the loop continues, up to `max_iterations=3`.
  - The grader prompt treats the transcript as untrusted, and says that any criterion it cannot positively confirm counts as failed.
  - The grader can use a different model.
- **Maps to:** our **cross-family judge** on deep-dive memos. The rubric would be: every claim cites an `ins-` key, every ticker is in the exposure map, there is a falsifier, and there is a probability.
- **Adopt:** dependency. Set the grader model to a different family. **S.**

## 4. How it would host our agents on ather
```python
deep_dive = create_deep_agent(
    model="openrouter:anthropic/claude-…", system_prompt=DEEP_DIVE_PROMPT,
    tools=[search_insights, get_story, get_exposure, mcp_registry_tools…],
    subagents=[{"name":"filings-analyst", "description":"…", "tools":[edgar_tools],
                "model":"openrouter:…cheap", "response_format": InsightList}, …],
    middleware=[TodoListMiddleware(), RubricMiddleware(model=judge, rubric=MEMO_RUBRIC), CostCapMiddleware(eur=2)],
    backend=CompositeBackend(default=StateBackend(), routes={"/memories/": StoreBackend(namespace=lab_ns)}),
    interrupt_on={"publish_memo": True},
    checkpointer=postgres_saver, store=postgres_store)
```
- The digest agent has the same shape with no subagents.
- Procrastinate cron jobs invoke the agent with `thread_id = run_id`.
- MLflow tracing goes through the langchain callback.
- `CostCapMiddleware` is ours to write, in `wrap_model_call` reading `usage`.

## 5. Pitfalls and anti-patterns
- **Fast-moving API.** There were 37 patch releases in 0.7.x, with breaking defaults (todos removed, `BASE_AGENT_PROMPT` deprecated, `model=None` deprecated). **Pin exactly.**
- **Recursion limit of 9999 and no budget middleware.** A runaway loop is bounded only by our own cost cap.
- **General-purpose subagent.** It is auto-added and inherits all tools. Disable or restrict it, because otherwise the model delegates vaguely.
- **Attribution headers.** The OpenRouter profile injects "Deep Agents" headers by default (`profiles/provider/_openrouter.py`). Set `OPENROUTER_APP_TITLE` and `OPENROUTER_APP_URL` explicitly.
- **`FilesystemBackend` and shell backends** give access to the host. Use only `StateBackend` or `StoreBackend` for us. `THREAT_MODEL.md` documents the trust boundaries.
- **Thin examples.** The `deep_research` example is a light ODR port: it writes `/final_report.md` and has no citation validation.

## 6. Licence compatibility
MIT. Use it as a pinned dependency. Small middleware files can be copied with the notice if needed.
