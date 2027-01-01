import { useCallback, useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";
import { api } from "../lib/api";
import type { AgentDetail, AgentRow, Source } from "../lib/types";

const REASONS: Record<string, string> = {
  user_requested: "Asked for a human",
  frustration: "Frustration detected",
  repeated_unanswered: "Repeated unanswered questions",
};
type Tab = "escalated" | "resolved" | "all";
const POLL_MS = 8000;
const when = (iso: string | null) => (iso ? new Date(iso + (iso.endsWith("Z") || iso.includes("+") ? "" : "Z")).toLocaleString() : "");

export default function AgentInbox() {
  const [tab, setTab] = useState<Tab>("escalated");
  const [rows, setRows] = useState<AgentRow[] | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [detail, setDetail] = useState<AgentDetail | null>(null);
  const [reply, setReply] = useState("");
  const [sources, setSources] = useState<Source[]>([]);
  const [drafting, setDrafting] = useState(false);
  const active = useRef<string | null>(null);
  const request = useRef(0);

  function select(id: string | null) {
    if (active.current === id) return;
    active.current = id;
    request.current++;
    setSelected(id); setDetail(null); setReply(""); setSources([]); setError(null);
  }
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const loadRows = useCallback(async () => {
    try { setRows(await api.agentQueue(tab)); } catch (e) { setError((e as Error).message); setRows([]); }
  }, [tab]);
  const loadDetail = useCallback(async (id: string) => {
    if (id !== active.current) return;
    const version = ++request.current;
    try {
      const data = await api.agentConversation(id);
      if (version === request.current) setDetail(data);
    } catch (e) { if (version === request.current) setError((e as Error).message); }
  }, []);

  useEffect(() => { void loadRows(); const t = setInterval(() => void loadRows(), POLL_MS); return () => clearInterval(t); }, [loadRows]);
  useEffect(() => {
    if (!selected) { setDetail(null); return; }
    void loadDetail(selected);
    const t = setInterval(() => void loadDetail(selected), POLL_MS);
    return () => clearInterval(t);
  }, [selected, loadDetail]);

  const draft = async () => {
    if (!selected || busy || reply.trim()) return;
    setBusy(true); setDrafting(true); setError(null);
    try {
      const result = await api.agentDraft(selected);
      if (active.current === selected) {
        setReply(result.draft);
        setSources(result.sources);
      }
    } catch (e) { if (active.current === selected) setError((e as Error).message); }
    finally { setBusy(false); setDrafting(false); }
  };

  const send = async (e: FormEvent) => {
    e.preventDefault();
    if (!selected || !reply.trim()) return;
    setBusy(true); setError(null);
    try { await api.agentReply(selected, reply.trim()); setReply(""); setSources([]); await loadDetail(selected); await loadRows(); }
    catch (err) { setError((err as Error).message); }
    finally { setBusy(false); }
  };

  const resolve = async () => {
    if (!selected) return;
    setBusy(true); setError(null);
    try { await api.agentResolve(selected); await loadDetail(selected); await loadRows(); }
    catch (err) { setError((err as Error).message); }
    finally { setBusy(false); }
  };

  return (
    <div className="inbox">
      <section className="inbox__list" aria-label="Conversations">
        <h1>Agent inbox</h1>
        <div className="tabs" role="tablist">
          {(["escalated", "resolved", "all"] as Tab[]).map((t) => (
            <button key={t} role="tab" disabled={busy} aria-selected={tab === t} className={`tab${tab === t ? " tab--active" : ""}`} onClick={() => { setTab(t); select(null); }}>
              {t === "escalated" ? "Waiting" : t === "resolved" ? "Resolved" : "All"}
            </button>
          ))}
        </div>
        {rows === null && <p className="muted">Loading…</p>}
        {rows?.length === 0 && <p className="empty-inline">{tab === "escalated" ? "Nobody is waiting for a human right now." : "Nothing here."}</p>}
        <ul className="inboxlist">
          {rows?.map((r) => (
            <li key={r.id}>
              <button className={`inboxitem${selected === r.id ? " inboxitem--active" : ""}`} disabled={busy} onClick={() => select(r.id)}>
                <span className="inboxitem__title">{r.title}</span>
                <span className="muted inboxitem__meta">{r.user_email ?? "unknown user"} · {r.message_count} messages</span>
                {r.status === "escalated" && r.escalation_reason && <span className="pill pill--processing">{REASONS[r.escalation_reason] ?? r.escalation_reason}</span>}
                {r.status !== "escalated" && <span className="pill pill--ready">{r.status}</span>}
              </button>
            </li>
          ))}
        </ul>
      </section>

      <section className="inbox__detail" aria-label="Transcript">
        {error && <div className="banner banner--error" role="alert">{error}</div>}
        {!detail ? <p className="empty-inline">Select a conversation to read the transcript.</p> : (
          <>
            <header className="inbox__head">
              <div>
                <h2>{detail.title}</h2>
                <p className="muted">{detail.user_email} · {detail.status}{detail.escalation_reason ? ` · ${REASONS[detail.escalation_reason] ?? detail.escalation_reason}` : ""}{detail.escalated_at ? ` · since ${when(detail.escalated_at)}` : ""}</p>
              </div>
              {detail.status === "escalated" && <button className="btn btn--secondary" onClick={() => void resolve()} disabled={busy}>Mark resolved</button>}
            </header>
            {detail.status === "escalated" && (
              <section className="handoff" aria-label="Handoff summary">
                <h3>Handoff summary</h3>
                <p>{REASONS[detail.escalation_reason ?? ""] ?? "Waiting for support"}</p>
                <ul>{detail.summary.map((line, i) => <li key={i}>{line}</li>)}</ul>
                {detail.unanswered.length > 0 && (
                  <details>
                    <summary>Unanswered questions ({detail.unanswered.length})</summary>
                    <ul>{detail.unanswered.map((q, i) => <li key={i}>{q}</li>)}</ul>
                  </details>
                )}
              </section>
            )}
            <ol className="transcript">
              {detail.messages.map((m) => (
                <li key={m.id} className={`tmsg tmsg--${m.role}`}>
                  <span className="tmsg__who">{m.role === "user" ? "Customer" : m.role === "agent" ? "Agent" : m.kind === "handoff" ? "Verity (handoff)" : m.abstained ? "Verity (no answer)" : "Verity"}</span>
                  <p>{m.content}</p>
                </li>
              ))}
            </ol>
            {detail.status === "escalated" && (
              <div className="copilot">
                <button className="btn btn--secondary" type="button" disabled={busy || !!reply.trim()} onClick={() => void draft()}>
                  {drafting ? "Checking documents…" : "Draft reply from docs"}
                </button>
                {sources.length > 0 && (
                  <details>
                    <summary>Review sources before sending ({sources.length})</summary>
                    {sources.map((source) => <p key={source.n}><strong>[{source.n}] {source.filename}</strong> {source.text}</p>)}
                  </details>
                )}
              </div>
            )}
            <form className="replybox" onSubmit={send}>
              <label htmlFor="agentreply" className="sr-only">Reply to the customer</label>
              <textarea id="agentreply" rows={3} maxLength={4000} value={reply} disabled={busy || detail.status !== "escalated"}
                placeholder={detail.status === "escalated" ? "Write a reply to the customer" : "Only escalated conversations can be replied to"}
                onChange={(e) => { setReply(e.target.value); if (!e.target.value.trim()) setSources([]); }} />
              <button className="btn btn--primary" type="submit" disabled={busy || detail.status !== "escalated" || !reply.trim()}>Send reply</button>
            </form>
          </>
        )}
      </section>
    </div>
  );
}
