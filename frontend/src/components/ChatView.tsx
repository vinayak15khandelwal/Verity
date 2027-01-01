import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useMatch, useNavigate } from "react-router-dom";
import { api } from "../lib/api";
import { streamChat } from "../lib/sse";
import type { ChatMessage, ConversationStatus, Health, Rating } from "../lib/types";
import StarterTopics from "./StarterTopics";
import Composer from "./Composer";
import EvidencePanel from "./EvidencePanel";
import MessageView from "./MessageView";

const POLL_MS = 5000;

export default function ChatView({ onChanged }: { onChanged: () => void }) {
  const routeId = useMatch("/c/:id")?.params.id ?? null;
  const navigate = useNavigate();
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [status, setStatus] = useState<ConversationStatus>("open");
  const [loading, setLoading] = useState(false);
  const [streaming, setStreaming] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [focusN, setFocusN] = useState<number | null>(null);
  const [drawer, setDrawer] = useState(false);
  const [health, setHealth] = useState<Health | null>(null);
  const activeConv = useRef<string | null>(null); // the conversation this component currently "owns"
  const abortRef = useRef<AbortController | null>(null);
  const endRef = useRef<HTMLDivElement>(null);

  useEffect(() => { api.health().then(setHealth).catch(() => setHealth(null)); }, []);
  useEffect(() => () => abortRef.current?.abort(), []);

  // Load history when the URL points at a conversation we don't already hold in memory.
  useEffect(() => {
    if (routeId === activeConv.current) return;
    abortRef.current?.abort();
    activeConv.current = routeId;
    setError(null); setSelectedId(null); setFocusN(null); setDrawer(false); setStatus("open");
    if (!routeId) { setLoading(false); setMessages([]); return; }
    let cancelled = false;
    setLoading(true);
    api.conversation(routeId)
      .then((d) => {
        if (cancelled) return;
        setMessages(d.messages);
        setStatus(d.status);
        setSelectedId([...d.messages].reverse().find((m) => m.role === "assistant")?.id ?? null);
      })
      .catch((e: Error) => { if (!cancelled) setError(e.message); })
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, [routeId]);

  useEffect(() => { endRef.current?.scrollIntoView({ block: "end" }); }, [messages]);

  // While a human agent owns the conversation, poll for their replies (simple and proxy-friendly; see DECISIONS D19).
  useEffect(() => {
    if (status !== "escalated" || streaming) return;
    const id = activeConv.current;
    if (!id) return;
    const timer = setInterval(async () => {
      try {
        const d = await api.conversation(id);
        if (activeConv.current !== id) return;
        setStatus(d.status);
        setMessages((prev) => (prev.length === d.messages.length ? prev : d.messages));
        if (d.status !== "escalated") onChanged();
      } catch { /* transient; try again next tick */ }
    }, POLL_MS);
    return () => clearInterval(timer);
  }, [status, streaming, onChanged]);

  const send = useCallback(async (text: string) => {
    setError(null);
    if (status === "resolved") setStatus("open"); // the server reopens it for the bot when the customer writes again
    const pendingId = `pending-${crypto.randomUUID()}`;
    setMessages((m) => [
      ...m,
      { id: `user-${crypto.randomUUID()}`, role: "user", content: text, sources: null, abstained: false, latency_ms: null },
      { id: pendingId, role: "assistant", content: "", sources: null, abstained: false, latency_ms: null, pending: true },
    ]);
    setSelectedId(pendingId); setFocusN(null); setStreaming(true);
    const ctrl = new AbortController();
    abortRef.current = ctrl;
    const startedOnNewRoute = routeId === null;
    let convId = activeConv.current;
    let currentId = pendingId;
    const patch = (fn: (m: ChatMessage) => ChatMessage) =>
      setMessages((ms) => ms.map((m) => (m.id === currentId ? fn(m) : m)));
    try {
      await streamChat({ message: text, conversation_id: convId }, {
        onMeta: (id) => { convId = id; activeConv.current = id; },
        onToken: (t) => patch((m) => ({ ...m, content: m.content + t })),
        onSources: (s) => patch((m) => ({ ...m, sources: s, kind: "rag" })),
        onEscalated: () => setStatus("escalated"),
        onDone: (d) => {
          const old = currentId;
          if (d.message_id === null) {
            // An agent owns this conversation: the bot said nothing, so drop the empty placeholder bubble.
            setMessages((ms) => ms.filter((m) => m.id !== old));
            setSelectedId(null);
            return;
          }
          currentId = d.message_id;
          setMessages((ms) => ms.map((m) => m.id === old
            ? { ...m, id: d.message_id as string, pending: false, abstained: d.abstained, latency_ms: d.latency_ms, cached: d.cached,
              grounding_flags: d.unsupported_numbers?.length ? { unsupported_numbers: d.unsupported_numbers } : null } : m));
          setSelectedId((s) => (s === old ? d.message_id : s));
        },
        onError: (msg) => patch((m) => ({ ...m, pending: false, error: msg })),
      }, ctrl.signal);
    } catch (e) {
      const stopped = (e as Error).name === "AbortError";
      patch((m) => ({ ...m, pending: false, error: stopped ? "Stopped before the answer finished." : (e as Error).message }));
    } finally {
      setStreaming(false);
      abortRef.current = null;
      onChanged();
      if (startedOnNewRoute && convId && activeConv.current === convId) navigate(`/c/${convId}`);
    }
  }, [routeId, status, navigate, onChanged]);

  const rate = async (messageId: string, rating: Rating) => {
    const before = messages.find((m) => m.id === messageId)?.my_feedback ?? null;
    setMessages((ms) => ms.map((m) => (m.id === messageId ? { ...m, my_feedback: rating } : m))); // optimistic
    try {
      await api.rate(messageId, rating);
    } catch (e) {
      setMessages((ms) => ms.map((m) => (m.id === messageId ? { ...m, my_feedback: before } : m)));
      setError((e as Error).message);
    }
  };

  const talkToHuman = async () => {
    const id = activeConv.current;
    if (!id) return;
    try {
      await api.escalate(id);
      const d = await api.conversation(id);
      setMessages(d.messages);
      setStatus(d.status);
      onChanged();
    } catch (e) {
      setError((e as Error).message);
    }
  };

  const selected = messages.find((m) => m.id === selectedId && m.role === "assistant") ?? null;
  const showSources = (id: string, n: number | null) => { setSelectedId(id); setFocusN(n); setDrawer(true); };
  const empty = messages.length === 0 && !loading;
  const canEscalate = status === "open" && activeConv.current !== null && !streaming && messages.length > 0;

  return (
    <div className="chat">
      <section className="chat__main">
        {health?.status === "degraded" && (
          <div className="banner banner--warn" role="status">
            The language model isn’t configured on the server, so questions will fail. Add an API key to the backend <code>.env</code> and restart.
          </div>
        )}
        {status === "escalated" && (
          <div className="banner banner--handoff" role="status">
            <strong>A human agent has been notified.</strong> Their replies will appear here. You can keep adding details below.
          </div>
        )}
        {status === "resolved" && (
          <div className="banner banner--info" role="status">An agent marked this conversation as resolved. Send a message to continue with the assistant.</div>
        )}
        <div className="chat__scroll" role="log" aria-busy={streaming}>
          <div className="chat__column">
            {loading && <p className="muted">Loading conversation…</p>}
            {empty && (
              <div className="empty">
                <h1>Ask your documents</h1>
                {health && health.documents_ready === 0 ? (
                  <p>The library is empty, so there is nothing to answer from yet. An administrator needs to upload documents first.</p>
                ) : (
                  <p>Answers are written only from {health ? `the ${health.documents_ready} indexed document${health.documents_ready === 1 ? "" : "s"}` : "the indexed documents"}, with the supporting passages shown beside each reply. If the documents don’t cover a question, Verity says so, and you can ask for a human at any time.</p>
                )}
                {status === "open" && !routeId && <StarterTopics onAsk={send} />}
                {health?.documents_ready === 0 && <p className="muted"><Link to="/library">Library</Link> (administrators only)</p>}
              </div>
            )}
            {messages.map((m) => (
              <MessageView key={m.id} message={m} selected={m.id === selected?.id}
                onCite={(id, n) => showSources(id, n)} onShowSources={(id) => showSources(id, null)} onRate={rate} />
            ))}
            {error && <div className="banner banner--error" role="alert">{error}</div>}
            <div ref={endRef} />
          </div>
        </div>
        <div className="chat__tools">
          {canEscalate && <button className="linkbtn" onClick={() => void talkToHuman()}>Talk to a human</button>}
        </div>
        <Composer streaming={streaming} onSend={send} onStop={() => abortRef.current?.abort()}
          placeholder={status === "escalated" ? "Message the support team" : undefined} />
      </section>
      <EvidencePanel message={selected} focusN={focusN} open={drawer} onClose={() => setDrawer(false)} />
    </div>
  );
}
