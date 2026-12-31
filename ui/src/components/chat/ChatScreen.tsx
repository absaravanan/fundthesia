import { InvestigationProgress } from "./InvestigationProgress";
import { researchSelection, type ResearchContext } from "../intel/ResearchAction";
import { PromptBar, type PendingFile, type AttachmentInput } from "./PromptBar";
import { uploadChatFile } from "./attachments";
import { downloadAsset } from "./download";
import { hasInProgressUploads, canAutoSendQueuedSubmission } from "./chatComposerSubmission";
import { PortfolioProgress, type PortfolioChatContext, type PortfolioStep } from "./PortfolioProgress";
import { GoalChip, GOAL_HELP, parseGoalCommand, type ChatGoal } from "./GoalChip";
import { RunLink } from "../../components/RunLink";
import { apiUrl, audienceInfo } from "../../workspace";
import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router";
import { fetchEventSource } from "@microsoft/fetch-event-source";
import { Check, Copy, ThumbsDown, ThumbsUp } from "lucide-react";
import { api, friendly, token } from "../../api";
import { useApp } from "../../context";
import { createWatch } from "../intel/actions";
import { CitationChip } from "../intel/CitationChip";
import { ConfirmCard } from "../intel/FeedbackBar";
import { Markdown } from "../intel/Markdown";
import { ToolSteps, type ToolStepT } from "../intel/RunTrace";
import { Button } from "../ui/button";
import { Interrupt } from "./Interrupt";
import { PublishInsight } from "../intel/PublishInsight";

export interface ChatSummary { id: string; title: string; audience: string; as_of: string | null }
interface Result { automatic?: string; plan_status?: string; answer?: string; ev_ids?: string[]; run_id?: string; interrupt?: unknown[]; steps?: ToolStepT[]; abstained?: boolean; stopped?: string; attachments?: { attachment_id: string; filename: string }[] }
interface Message { id: string; role: string; content: string; result: Result; feedback?: { rating?: string } }
interface Chat extends ChatSummary { research_context_unavailable?: boolean; research_context?: ResearchContext | null; portfolio_context?: PortfolioChatContext | null; messages: Message[]; active_turn: string | null; goal?: ChatGoal | null }
type Progress = PortfolioStep;
function responseText(message: Message) {
  if (message.result.stopped && message.content.startsWith("[partial answer:")) return "This investigation stopped before producing a complete answer. Retained evidence and execution history are available in Details. Continue with a focused question; a completed result is not yet available.";
  return message.result.abstained && message.content.includes("cache_miss")
    ? "A saved response is not available for this question. Live research is disabled in this preview." : message.content;
}
const WATCH = /^(tell|alert|notify|ping) me (when|if)|^let me know (when|if)|^watch for/i;

export default function ChatScreen() {
  const { chatId } = useParams();
  const navigate = useNavigate();
  const [search] = useSearchParams();
  const [investigation, setInvestigation] = useState<ResearchContext | null>(null);
  const [contextError, setContextError] = useState("");
  const [question, setQuestion] = useState("");
  const { audience, asOf, readOnly, tokenValue, toast, configuration, workspaceChange } = useApp();
  const researchUnavailable = Boolean(workspaceChange || configuration?.workspace.status === "archived");
  const [chat, setChat] = useState<Chat | null>(null);
  const [portfolioContext, setPortfolioContext] = useState<PortfolioChatContext | null>(null);
  const [input, setInput] = useState("");
  const [files, setFiles] = useState<PendingFile[]>([]);
  const [queuedSubmit, setQueuedSubmit] = useState(false);
  const fileRefs = useRef<PendingFile[]>([]);
  fileRefs.current = files;
  useEffect(() => () => { fileRefs.current.forEach(file => { if (file.previewUrl) URL.revokeObjectURL(file.previewUrl); }); }, []);
  const [error, setError] = useState("");
  const [pending, setPending] = useState(false);
  const [steps, setSteps] = useState<Progress[]>([]);
  const [turn, setTurn] = useState<string | null>(null);
  const [prompts, setPrompts] = useState<{ id: string; text: string }[]>([]);
  const [copied, setCopied] = useState("");
  const [resolved, setResolved] = useState<Set<string>>(new Set());
  const end = useRef<HTMLDivElement>(null);
  const generation = useRef(0);
  const submitting = useRef(false);
  const busy = pending || Boolean(turn);
  const changed = () => window.dispatchEvent(new Event("fi:conversations"));

  const refresh = useCallback(async (id: string) => {
    const result = await api.get<Chat>(`/conversations/${encodeURIComponent(id)}`);
    return result;
  }, []);

  useEffect(() => {
    const gen = ++generation.current;
    setFiles(old => { old.forEach(file => { if (file.previewUrl) URL.revokeObjectURL(file.previewUrl); }); return []; }); setQueuedSubmit(false);
    setChat(null); setContextError(""); setInvestigation(null); setQuestion(""); setPortfolioContext(null); setTurn(null); setSteps([]); setError(""); setResolved(new Set());
    if (chatId) refresh(chatId).then((c) => {
      if (generation.current === gen) { setChat(c); setContextError(c.research_context_unavailable ? "Access to the selected subject or supporting evidence changed. Clear the context before continuing with permitted inputs." : ""); setInvestigation(c.research_context ?? null); setQuestion(c.research_context?.question ?? ""); setPortfolioContext(c.portfolio_context ?? null); setTurn(c.active_turn); }
    }).catch((e) => { if (generation.current === gen) setError(friendly(e)); });
  }, [chatId, tokenValue, refresh]);
  useEffect(() => {
    const reset = () => { if (!chatId) { generation.current++; setInput(""); setChat(null); setTurn(null); setError(""); setSteps([]); } };
    window.addEventListener("fi:new-chat", reset);
    return () => window.removeEventListener("fi:new-chat", reset);
  }, [chatId]);
  const originType = search.get("origin_type"), originId = search.get("origin_id"), originFund = search.get("fund_id"), originSnapshot = search.get("snapshot_id"), originCutoff = asOf || search.get("as_of");
  useEffect(() => {
    if (chatId) return;
    let current = true; setInvestigation(null); setQuestion(""); setContextError("");
    if (originType && originId) api.post<ResearchContext>(`/research-context/preview${originCutoff ? `?as_of=${encodeURIComponent(originCutoff)}` : ""}`, { origin_type: originType, origin_id: originId, fund_id: originFund, snapshot_id: originSnapshot }).then(value => { if (current) { setInvestigation(value); setQuestion(value.question ?? ""); } }).catch(error => { if (current) setContextError(friendly(error)); });
    return () => { current = false; };
  }, [chatId, originType, originId, originFund, originSnapshot, originCutoff, tokenValue]);
  useEffect(() => { api.get<{ id: string; text: string }[]>("/quick-prompts").then(setPrompts).catch(() => {}); }, [tokenValue]);
  useEffect(() => { end.current?.scrollIntoView?.({ block: "end" }); }, [chat?.messages.length, steps.length]);

  useEffect(() => {
    if (!turn || !chatId) return;
    const controller = new AbortController();
    const gen = generation.current;
    let finished = false;
    fetchEventSource(apiUrl(`/conversations/${encodeURIComponent(chatId)}/turns/${turn}/events`), {
      headers: { Authorization: `Bearer ${token()}` }, signal: controller.signal, openWhenHidden: true,
      async onopen(response) {
        if (!response.ok || !response.headers.get("content-type")?.includes("text/event-stream")) {
          throw new Error(`Could not connect to response (${response.status}).`);
        }
      },
      onmessage(event) {
        if (gen !== generation.current) return;
        if (!event.data.trim()) return; // SSE heartbeat/comment frames contain no JSON.
        const data = JSON.parse(event.data);
        if (event.event === "PROGRESS") setSteps((old) => [...old.filter((s) => s.id !== data.id), data]);
        if (event.event === "PROGRESS" && data.goal) setChat(c => c?.goal ? { ...c, goal: { ...c.goal, ...data.goal } } : c);
        if (event.event === "END") { finished = true; setError(""); }
      },
      async onclose() {
        if (controller.signal.aborted) return;
        const latest = await refresh(chatId);
        if (gen !== generation.current) return;
        setChat(latest); setTurn(latest.active_turn); changed();
        if (!finished && latest.active_turn) throw new Error("Reconnecting to response…");
      },
      onerror(err) {
        if (controller.signal.aborted) throw err;
        if (gen === generation.current) setError(`${friendly(err)} Reconnecting…`);
        return 2000;
      },
    }).catch((e) => { if (!controller.signal.aborted && gen === generation.current) setError(friendly(e)); });
    return () => controller.abort();
  }, [turn, chatId, refresh, tokenValue]);

  async function send(text: string, resume?: unknown, sourceId?: string, attached: PendingFile[] = [], goalObjective?: string) {
    if (researchUnavailable || contextError || (!chatId && originType && originId && !investigation)) return;
    if (busy || submitting.current || (!text.trim() && resume === undefined && !attached.length)) return;
    submitting.current = true;
    const gen = generation.current;
    setPending(true); setError(""); setSteps([]);
    try {
      let id = chatId;
      if (!id) {
        const c = await api.post<ChatSummary>("/conversations", { audience, as_of: originCutoff, title: investigation ? `Investigate: ${investigation.title}`.slice(0, 160) : "New chat", ...(investigation ? { research_context: researchSelection({ ...investigation, question }) } : {}), ...(portfolioContext ? { portfolio_context: { fund_id: portfolioContext.fund_id, snapshot_id: portfolioContext.snapshot_id ?? null } } : {}) });
        id = c.id;
      }
      if (goalObjective) await api.put(`/conversations/${id}/goal`, { objective: goalObjective });
      if (chatId && investigation && question !== (investigation.question ?? "")) {
        const updated = await api.put<ResearchContext>(`/conversations/${chatId}/research-context`, researchSelection({ ...investigation, question }));
        setInvestigation(updated);
      }
      const response = await api.post<{ turn_id: string }>(`/conversations/${id}/messages`, {
        request_id: crypto.randomUUID(), ...(resume === undefined ? { message: text.trim() || "Review the attached files.", attachment_ids: attached.map(file => file.uploadResult?.meta.attachment_id) } : { resume }),
      });
      const latest = await refresh(id);
      if (generation.current !== gen) return;
      if (sourceId) setResolved((s) => new Set([...s, sourceId]));
      if (attached.length) { attached.forEach(file => { if (file.previewUrl) URL.revokeObjectURL(file.previewUrl); }); setFiles([]); }
      setInput(""); setChat(latest); setTurn(response.turn_id); changed();
      if (!chatId) navigate(`/intel/ask/${id}`, { replace: true });
    } catch (e) { if (generation.current === gen) setError(friendly(e)); }
    finally { submitting.current = false; setPending(false); }
  }

  async function attachFiles(selected: AttachmentInput) {
    if (!selected || researchUnavailable || busy) return;
    const additions: PendingFile[] = Array.from(selected).slice(0, Math.max(0, 20 - files.length)).map(file => ({ id: crypto.randomUUID(), file, isImage: file.type.startsWith("image/"), previewUrl: file.type.startsWith("image/") ? URL.createObjectURL(file) : undefined, uploadStatus: "uploading" }));
    setFiles(old => [...old, ...additions]);
    const gen = generation.current;
    await Promise.all(additions.map(async item => {
      try {
        const result = await uploadChatFile(item.file);
        if (gen !== generation.current) return;
        setFiles(old => old.map(file => file.id === item.id ? {...file, uploadStatus: "done", uploadResult: { name: item.file.name, type: item.file.type, size: item.file.size, meta: result.data.meta, url: result.data.download_url }} : file));
      } catch (e) { if (gen === generation.current) { setFiles(old => old.map(file => file.id === item.id ? {...file, uploadStatus: "error"} : file)); setError(friendly(e)); } }
    }));
  }
  async function goalCommand(command: NonNullable<ReturnType<typeof parseGoalCommand>>) {
    if (command.action === "set") { void send(command.objective!, undefined, undefined, files, command.objective); return; }
    if (command.action === "show") { if (!chat?.goal) toast(`No goal yet. ${GOAL_HELP}`, "ok"); setInput(""); return; }
    if (!chatId || !chat?.goal) { toast(`No goal yet. ${GOAL_HELP}`, "error"); return; }
    try {
      const out = await api.post<{ goal: ChatGoal }>(`/conversations/${chatId}/goal`, { action: command.action });
      setChat(c => c ? { ...c, goal: out.goal } : c); setInput("");
      if (command.action === "resume") void send("Continue toward the goal.");
    } catch (e) { setError(friendly(e)); }
  }
  function submitComposer() {
    const command = parseGoalCommand(input);
    if (command) { void goalCommand(command); return; }
    if (hasInProgressUploads(files)) { setQueuedSubmit(true); return; }
    if (!canAutoSendQueuedSubmission(files)) { setError("Remove failed attachments before sending."); return; }
    void send(input, undefined, undefined, files);
  }
  useEffect(() => {
    if (!queuedSubmit || hasInProgressUploads(files)) return;
    setQueuedSubmit(false);
    if (canAutoSendQueuedSubmission(files)) void send(input, undefined, undefined, files);
    // Ather queues submission until all selected uploads finish.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [files, queuedSubmit]);

  async function feedback(message: Message, rating: string) {
    try {
      await api.put(`/conversations/${chatId}/messages/${message.id}/feedback`, { rating: message.feedback?.rating === rating ? null : rating });
      setChat(await refresh(chatId!));
    } catch (e) { toast(friendly(e), "error"); }
  }
  async function stop() {
    try { await api.post(`/conversations/${chatId}/turns/${turn}/cancel`, {}); const latest = await refresh(chatId!); setChat(latest); setTurn(latest.active_turn); setError(""); changed(); }
    catch (e) { toast(friendly(e), "error"); }
  }
  const [publishing, setPublishing] = useState<Message | null>(null);
  const messages = (chat?.messages ?? []).filter(message => message.role !== "context");
  const userMessageCount = messages.filter(message => message.role === "user").length;
  const lastAssistant = messages.filter((m) => m.role === "assistant").at(-1)?.id;

  return <div className={`chat-screen ${chatId ? "has-conversation" : ""}`}>
    <div className="chat-controls">
    {contextError && <div className="error-box" role="alert">Investigation context is unavailable: {contextError}. <Link to="/intel/ask">Start a new investigation</Link>{chatId && <button disabled={busy || readOnly} onClick={async () => { try { await api.put(`/conversations/${chatId}/research-context`, null); setInvestigation(null); setContextError(""); } catch (error) { toast(friendly(error), "error"); } }}>Clear unavailable context</button>}</div>}
    {investigation && <section className="panel stack" aria-label="Investigation context"><div className="row between"><h2>Investigation context <span className="badge">Private</span></h2><Link to={investigation.origin_url}>Back to subject</Link></div><details open={!chatId}><summary>{investigation.title}</summary><div className="stack"><p>{investigation.summary}</p><p className="small muted">{investigation.privacy}</p><label>Question or focus<textarea value={question} maxLength={2000} disabled={busy || researchUnavailable || readOnly} onChange={event => setQuestion(event.target.value)} /></label>{chatId && <Button variant="outline" disabled={busy || readOnly || question === investigation.question} onClick={async () => { try { const value = await api.put<ResearchContext>(`/conversations/${chatId}/research-context`, researchSelection({ ...investigation, question })); setInvestigation(value); } catch (error) { toast(friendly(error), "error"); } }}>Save investigation focus</Button>}</div></details></section>}

    {portfolioContext?.fund_name && <p className="small muted">Fund: {portfolioContext.fund_name}</p>}
    {chatId && chat?.goal && chat.goal.status !== "abandoned" && <GoalChip key={chat.goal.id} conversationId={chatId} goal={chat.goal} disabled={readOnly}
      onChange={goal => setChat(c => c ? { ...c, goal } : c)} onResume={() => void send("Continue toward the goal.")} />}
    </div>
    {messages.length === 0 && !chatId ? <div className="chat-empty">
      <div><div className="muted small mb-3">Fundthesia</div><h1>{investigation ? "Continue this investigation" : "What would you like to explore?"}</h1>
        <p className="muted mt-2">Research with evidence. Follow every step.</p></div>
      <div className="starter-grid">{(investigation ? [{ id: "selected-evidence", text: "Explain only this selected evidence and identify what is missing." }, { id: "selected-follow-up", text: "Suggest one useful follow-up based on this selected evidence, without making changes." }] : prompts).map((p) => <Button key={p.id} variant="outline" className="whitespace-normal h-auto text-left justify-start" onClick={() => send(p.text)} disabled={busy}>{p.text}</Button>)}</div>
    </div> : <div className="chat-messages" aria-label="Conversation">
      {chat && <div className="small muted mb-3">Private conversation · {audienceInfo(configuration, chat.audience).name}</div>}
      {chat?.as_of && <div className="banner replay">Conversation uses evidence as of {new Date(chat.as_of).toLocaleString()}.</div>}
      {chatId && !chat && !error && <div role="status">Loading conversation…</div>}
      {messages.map((m, i) => <div key={m.id} className={`msg ${m.role}`}>
        <div className="label mb-1">{m.role === "user" ? "You" : m.role === "error" ? "Response status" : m.result.automatic === "goal" ? "Analyst · goal turn" : "Analyst"}</div>
        <div className={m.role === "error" ? "error-box" : "bubble"}>
          {m.role === "assistant" ? <><details><summary>Details</summary><ToolSteps steps={m.result.steps} /></details><Markdown text={responseText(m)} /><PortfolioProgress steps={(m.result.steps ?? []) as PortfolioStep[]} />
            <details><summary>Evidence and execution</summary><div className="row small muted mt-2">
              {m.result.ev_ids?.map((ev) => <CitationChip key={ev} ev={ev} />)}
              {m.result.run_id && <RunLink id={m.result.run_id} />}
              {m.result.abstained && <span className="badge warn">Abstained</span>}
              {m.result.stopped && <span>{m.result.stopped}</span>}
            </div></details>
            {m.result.stopped && <span className="badge warn">Partial result</span>}
            {m.id === messages.at(-1)?.id && !resolved.has(m.id) && m.result.interrupt?.map((v, k) => <Interrupt key={k} value={v} disabled={busy} onResume={(v) => send("", v, m.id)} />)}
            {!readOnly && m.id === lastAssistant && !resolved.has(m.id) && WATCH.test(messages[i - 1]?.content ?? "") && <ConfirmCard title="Create a personal monitor?" detail={{ text: messages[i - 1].content }}
              onConfirm={async () => { try { await createWatch(messages[i - 1].content, "rule"); setResolved((s) => new Set([...s, m.id])); toast("Personal monitor created", "ok"); } catch (e) { toast(friendly(e), "error"); } }}
              onCancel={() => setResolved((s) => new Set([...s, m.id]))} />}
            {m.id === lastAssistant && userMessageCount <= 1 && !busy && !m.result.interrupt?.length && !m.result.stopped && !m.result.abstained && <div className="row chat-follow-up-suggestions" aria-label="Suggested next steps">{prompts.slice(0, 3).map(prompt => <Button key={prompt.id} variant="outline" size="sm" className="whitespace-normal h-auto text-left" onClick={() => send(prompt.text)}>{prompt.text}</Button>)}</div>}
            <div className="chat-message-actions">
              <Button variant="ghost" size="icon" aria-label="Copy response" onClick={async () => { try { await navigator.clipboard.writeText(responseText(m)); setCopied(m.id); } catch { toast("Could not copy response", "error"); } }}>{copied === m.id ? <Check size={14} /> : <Copy size={14} />}</Button>
              {!readOnly && <><Button variant="ghost" size="sm" onClick={() => setPublishing(m)} disabled={busy}>Save to Drafts</Button><Button variant="ghost" size="icon" aria-label="Helpful response" aria-pressed={m.feedback?.rating === "up"} onClick={() => feedback(m, "up")}><ThumbsUp size={14} /></Button>
              <Button variant="ghost" size="icon" aria-label="Unhelpful response" aria-pressed={m.feedback?.rating === "down"} onClick={() => feedback(m, "down")}><ThumbsDown size={14} /></Button></>}
            </div></> : <>{m.content}{m.result.attachments?.map(file => <Button key={file.attachment_id} variant="outline" size="sm" onClick={() => downloadAsset(apiUrl(`/chat-attachments/${encodeURIComponent(file.attachment_id)}`), file.filename).catch(e => toast(friendly(e), "error"))}>{file.filename}</Button>)}</>}
        </div>
      </div>)}
      {busy && <PortfolioProgress steps={steps} />}{busy && <div role="status" className="stack"><span className="small muted">Analyst is working…</span><details><summary>Execution details</summary>{steps.map((s) => <div key={s.id} className="chat-status">{s.status === "running" ? "◌" : s.status === "failed" ? "×" : s.status === "awaiting_input" ? "?" : "✓"} {s.tool} · {s.status}</div>)}</details></div>}
      {chatId && <InvestigationProgress conversationId={chatId} />}
      <div ref={end} />
    </div>}
    {error && <div className="error-box" role="alert">{error}</div>}
    <div className="chat-composer"><PromptBar isActive onClick={() => {}} promptText={input} setPromptText={setInput} handleImageUpload={attachFiles} uploadedImages={files} removeImage={id => { setQueuedSubmit(false); setFiles(old => old.filter(file => { if (file.id !== id) return true; if (file.previewUrl) URL.revokeObjectURL(file.previewUrl); return false; })); }} onSubmit={submitComposer} isResponding={busy} onStop={stop} setGalleryIsFromMessage={() => {}} disabled={researchUnavailable || busy || Boolean(contextError) || Boolean(!chatId && originType && originId && !investigation) || Boolean(chatId && !chat)} uploadsInProgress={hasInProgressUploads(files)} hasQueuedSubmit={queuedSubmit} /></div>
    <p className="text-center text-xs text-muted-foreground pb-3">{readOnly ? "Read-only access. Action tools are disabled." : "Check cited evidence before acting."} Shift + Enter for a new line. Type /goal to set a goal the analyst keeps working toward.</p>
    {publishing && chatId && <PublishInsight conversationId={chatId} messageId={publishing.id} initialClaim={publishing.content} evidenceIds={publishing.result.ev_ids ?? []} onClose={() => setPublishing(null)} />}
  </div>;
}
