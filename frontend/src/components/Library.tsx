import { useCallback, useEffect, useRef, useState } from "react";
import type { DragEvent } from "react";
import { api } from "../lib/api";
import { formatBytes } from "../lib/richtext";
import type { DocumentInfo } from "../lib/types";

const ACCEPT = ".pdf,.txt,.md";

export default function Library() {
  const [docs, setDocs] = useState<DocumentInfo[] | null>(null);
  const [errors, setErrors] = useState<string[]>([]);
  const [uploading, setUploading] = useState(0);
  const [dragging, setDragging] = useState(false);
  const input = useRef<HTMLInputElement>(null);

  const load = useCallback(async () => {
    try { setDocs(await api.documents()); } catch (e) { setErrors([(e as Error).message]); setDocs([]); }
  }, []);

  useEffect(() => { void load(); }, [load]);

  // Poll while anything is still being processed in the background.
  const anyProcessing = docs?.some((d) => d.status === "processing") ?? false;
  useEffect(() => {
    if (!anyProcessing) return;
    const t = setInterval(() => void load(), 1500);
    return () => clearInterval(t);
  }, [anyProcessing, load]);

  const upload = async (files: FileList | File[]) => {
    const list = Array.from(files);
    setErrors([]);
    for (const file of list) {
      setUploading((n) => n + 1);
      try { await api.uploadDocument(file); }
      catch (e) { setErrors((prev) => [...prev, `${file.name}: ${(e as Error).message}`]); }
      finally { setUploading((n) => n - 1); }
    }
    await load();
  };

  const remove = async (d: DocumentInfo) => {
    if (!window.confirm(`Delete “${d.filename}”? Its passages will no longer be used to answer questions.`)) return;
    try { await api.deleteDocument(d.id); await load(); } catch (e) { setErrors([(e as Error).message]); }
  };

  const onDrop = (e: DragEvent) => { e.preventDefault(); setDragging(false); if (e.dataTransfer.files.length) void upload(e.dataTransfer.files); };

  return (
    <div className="page">
      <h1>Library</h1>
      <p className="page__lead">Verity answers only from these documents. PDF, text and Markdown files up to the server’s size limit are accepted. Cached answers are refreshed automatically when this list changes.</p>
      <div
        className={`drop${dragging ? " drop--active" : ""}`}
        onDragOver={(e) => { e.preventDefault(); setDragging(true); }}
        onDragLeave={() => setDragging(false)}
        onDrop={onDrop}
      >
        <p>Drop files here, or</p>
        <button className="btn btn--primary" onClick={() => input.current?.click()} disabled={uploading > 0}>
          {uploading > 0 ? "Uploading…" : "Choose files"}
        </button>
        <input ref={input} type="file" accept={ACCEPT} multiple hidden onChange={(e) => { if (e.target.files) void upload(e.target.files); e.target.value = ""; }} />
      </div>
      {errors.map((m, i) => <div key={i} className="banner banner--error" role="alert">{m}</div>)}

      {docs === null ? <p className="muted">Loading documents…</p> : docs.length === 0 ? (
        <p className="empty-inline">No documents yet. Upload one to start asking questions.</p>
      ) : (
        <ul className="doclist">
          {docs.map((d) => (
            <li key={d.id} className="doc">
              <div className="doc__main">
                <span className="doc__name">{d.filename}</span>
                <span className="muted">
                  {formatBytes(d.size_bytes)}
                  {d.status === "ready" && ` · ${d.page_count > 0 ? `${d.page_count} pages · ` : ""}${d.chunk_count} passages`}
                </span>
                {d.status === "failed" && d.error && <span className="doc__error">{d.error}</span>}
              </div>
              <span className={`pill pill--${d.status}`}>{d.status === "processing" ? "Indexing" : d.status === "ready" ? "Ready" : "Failed"}</span>
              <button className="btn btn--ghost" onClick={() => void remove(d)} aria-label={`Delete ${d.filename}`}>Delete</button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
