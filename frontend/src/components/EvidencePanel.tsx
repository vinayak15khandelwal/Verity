import { useEffect, useRef } from "react";
import { formatPages } from "../lib/richtext";
import type { ChatMessage } from "../lib/types";

interface Props {
  message: ChatMessage | null;
  focusN: number | null;
  open: boolean;
  onClose: () => void;
}

export default function EvidencePanel({ message, focusN, open, onClose }: Props) {
  const refs = useRef<Map<number, HTMLElement>>(new Map());
  useEffect(() => {
    if (focusN != null) refs.current.get(focusN)?.scrollIntoView({ block: "nearest" });
  }, [focusN, message?.id, open]);

  const sources = message?.sources ?? [];
  let body;
  if (!message || (message.pending && sources.length === 0)) {
    body = <p className="evidence__empty">Sources for an answer appear here, with the exact passages it was built from.</p>;
  } else if (message.abstained) {
    body = <p className="evidence__empty">No passage in the library was similar enough to this question, so Verity did not try to answer from general knowledge.</p>;
  } else if (sources.length === 0) {
    body = <p className="evidence__empty">This answer has no sources attached.</p>;
  } else {
    body = (
      <ol className="sources">
        {sources.map((s) => {
          const pages = formatPages(s.page_start, s.page_end);
          return (
            <li
              key={s.chunk_id}
              ref={(el) => { if (el) refs.current.set(s.n, el); else refs.current.delete(s.n); }}
              className={`source${s.cited ? " source--cited" : ""}${focusN === s.n ? " source--focus" : ""}`}
            >
              <div className="source__head">
                <span className="source__n">{s.n}</span>
                <span className="source__file">{s.filename}{pages && <span className="muted"> · {pages}</span>}</span>
              </div>
              <div className="meter" role="meter" aria-label="Similarity to the question" aria-valuemin={0} aria-valuemax={1} aria-valuenow={s.score}>
                <div className="meter__fill" style={{ width: `${Math.max(0, Math.min(1, s.score)) * 100}%` }} />
              </div>
              <div className="source__meta muted">{s.score.toFixed(2)} similarity · {s.cited ? "cited in the answer" : "retrieved, not cited"}</div>
              <blockquote className="source__text">{s.text}</blockquote>
            </li>
          );
        })}
      </ol>
    );
  }
  return (
    <aside className={`evidence${open ? " evidence--open" : ""}`} aria-label="Evidence">
      <div className="evidence__bar">
        <h2>Evidence</h2>
        <button className="btn btn--ghost evidence__close" onClick={onClose}>Close</button>
      </div>
      <div className="evidence__body">{body}</div>
    </aside>
  );
}
