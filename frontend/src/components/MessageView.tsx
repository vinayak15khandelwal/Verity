import type { Inline } from "../lib/richtext";
import { parseBlocks } from "../lib/richtext";
import type { ChatMessage, Rating } from "../lib/types";

interface Props {
  message: ChatMessage;
  selected: boolean;
  onCite: (messageId: string, n: number) => void;
  onShowSources: (messageId: string) => void;
  onRate: (messageId: string, rating: Rating) => void;
}

function Inlines({ items, validN, onCite }: { items: Inline[]; validN: Set<number>; onCite: (n: number) => void }) {
  return (
    <>
      {items.map((it, i) => {
        if (it.type === "text") return <span key={i}>{it.text}</span>;
        if (it.type === "bold") return <strong key={i}>{it.text}</strong>;
        // Only link citations that point at a real source; anything else stays inert text.
        return validN.has(it.n) ? (
          <button key={i} className="cite" onClick={() => onCite(it.n)} aria-label={`Show source ${it.n}`}>{it.n}</button>
        ) : (
          <span key={i}>[{it.n}]</span>
        );
      })}
    </>
  );
}

function AnswerBody({ message, onCite }: { message: ChatMessage; onCite: (n: number) => void }) {
  const validN = new Set((message.sources ?? []).map((s) => s.n));
  return (
    <>
      {parseBlocks(message.content).map((b, i) => {
        if (b.type === "p") return <p key={i}><Inlines items={b.inlines} validN={validN} onCite={onCite} /></p>;
        const List = b.type;
        return (
          <List key={i}>
            {b.items.map((item, j) => <li key={j}><Inlines items={item} validN={validN} onCite={onCite} /></li>)}
          </List>
        );
      })}
    </>
  );
}

export default function MessageView({ message, selected, onCite, onShowSources, onRate }: Props) {
  if (message.role === "user") {
    return <div className="msg msg--user"><p>{message.content}</p></div>;
  }
  if (message.role === "agent") {
    return (
      <article className="msg msg--agent">
        <h3 className="msg__notice msg__notice--agent">Human agent</h3>
        <div className="answer"><AnswerBody message={message} onCite={() => undefined} /></div>
      </article>
    );
  }
  const cited = (message.sources ?? []).filter((s) => s.cited).length;
  const total = message.sources?.length ?? 0;
  const unverified = message.abstained ? [] : message.grounding_flags?.unsupported_numbers ?? [];
  const rateable = !message.pending && !message.error && message.kind === "rag" && Boolean(message.content);
  return (
    <article className={`msg msg--assistant${message.abstained ? " msg--abstained" : ""}${selected ? " msg--selected" : ""}`}>
      {message.abstained && <h3 className="msg__notice">Not in your documents</h3>}
      <div className="answer">
        {message.content ? <AnswerBody message={message} onCite={(n) => onCite(message.id, n)} /> : message.pending && <p className="thinking">Searching your documents…</p>}
        {message.pending && message.content && <span className="caret" aria-hidden="true" />}
      </div>
      {message.error && <p className="msg__error" role="alert">{message.error}</p>}
      {!message.pending && unverified.length > 0 && (
        <p className="msg__caution" role="note">
          Check before relying on this: {unverified.length === 1 ? "the figure" : "the figures"} <strong>{unverified.join(", ")}</strong> could not
          be found in the sources.
        </p>
      )}
      {!message.pending && (total > 0 || rateable) && (
        <div className="msg__footer">
          {!message.abstained && total > 0 && (
            <button className="linkbtn" onClick={() => onShowSources(message.id)}>
              {cited > 0 ? `${cited} cited · ${total} retrieved` : `${total} retrieved, none cited`}
            </button>
          )}
          {message.latency_ms != null && <span className="muted">{message.cached ? "instant (cached)" : `${(message.latency_ms / 1000).toFixed(1)}s`}</span>}
          {rateable && (
            <span className="rate" role="group" aria-label="Rate this answer">
              <button className="ratebtn" aria-pressed={message.my_feedback === "up"} onClick={() => onRate(message.id, "up")}>Helpful</button>
              <button className="ratebtn" aria-pressed={message.my_feedback === "down"} onClick={() => onRate(message.id, "down")}>Not helpful</button>
            </span>
          )}
        </div>
      )}
    </article>
  );
}
