import { useRef, useState } from "react";
import type { FormEvent, KeyboardEvent } from "react";

const MAX_CHARS = 2000; // mirrors the backend default (MAX_QUESTION_CHARS); the server is the authority

interface Props {
  streaming: boolean;
  placeholder?: string;
  onSend: (text: string) => void;
  onStop: () => void;
}

export default function Composer({ streaming, placeholder = "Ask a question about your documents", onSend, onStop }: Props) {
  const [text, setText] = useState("");
  const ref = useRef<HTMLTextAreaElement>(null);

  const submit = (e?: FormEvent) => {
    e?.preventDefault();
    const value = text.trim();
    if (!value || streaming) return;
    onSend(value);
    setText("");
    if (ref.current) ref.current.style.height = "auto";
  };

  const onKeyDown = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault();
      submit();
    }
  };

  const autosize = () => {
    const el = ref.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 200)}px`;
  };

  return (
    <form className="composer" onSubmit={submit}>
      <label htmlFor="question" className="sr-only">Ask a question about your documents</label>
      <textarea
        id="question"
        ref={ref}
        rows={1}
        maxLength={MAX_CHARS}
        value={text}
        placeholder={placeholder}
        onChange={(e) => { setText(e.target.value); autosize(); }}
        onKeyDown={onKeyDown}
      />
      {text.length > MAX_CHARS * 0.9 && <span className="composer__count">{text.length}/{MAX_CHARS}</span>}
      {streaming ? (
        <button type="button" className="btn btn--secondary" onClick={onStop}>Stop</button>
      ) : (
        <button type="submit" className="btn btn--primary" disabled={!text.trim()}>Send</button>
      )}
    </form>
  );
}
