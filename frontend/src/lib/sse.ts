import { ApiError, authHeaders, failOnUnauthorized, toApiError } from "./api";
import type { Source } from "./types";

export interface SSEEvent {
  event: string;
  data: unknown;
}

/**
 * Incremental Server-Sent-Events parser. Network chunks can split an event anywhere, so the caller
 * keeps the returned `rest` and prepends it to the next chunk. Events end at a blank line.
 */
export function parseSSE(buffer: string): { events: SSEEvent[]; rest: string } {
  const normalized = buffer.replace(/\r\n/g, "\n");
  const blocks = normalized.split("\n\n");
  const rest = blocks.pop() ?? "";
  const events: SSEEvent[] = [];
  for (const block of blocks) {
    let event = "message";
    const dataLines: string[] = [];
    for (const line of block.split("\n")) {
      if (line.startsWith(":")) continue; // comment / keep-alive
      if (line.startsWith("event:")) event = line.slice(6).trim();
      else if (line.startsWith("data:")) dataLines.push(line.slice(5).replace(/^ /, ""));
    }
    if (!dataLines.length) continue;
    try {
      events.push({ event, data: JSON.parse(dataLines.join("\n")) });
    } catch { /* ignore a malformed frame rather than killing the stream */ }
  }
  return { events, rest };
}

export interface DoneInfo {
  message_id: string | null; // null when a human agent owns the conversation and the bot stays silent
  abstained: boolean;
  cited: number[];
  latency_ms: number;
  cached?: boolean;
  unsupported_numbers?: string[];
}

export interface ChatHandlers {
  onMeta: (conversationId: string) => void;
  onToken: (text: string) => void;
  onSources: (sources: Source[]) => void;
  onEscalated: (reason: string | null) => void;
  onDone: (info: DoneInfo) => void;
  onError: (message: string) => void;
}

export async function streamChat(
  body: { message: string; conversation_id: string | null },
  h: ChatHandlers,
  signal?: AbortSignal,
): Promise<void> {
  let res: Response;
  try {
    res = await fetch("/api/chat/stream", {
      method: "POST",
      headers: { "Content-Type": "application/json", ...authHeaders() },
      body: JSON.stringify(body),
      signal,
    });
  } catch (e) {
    if ((e as Error).name === "AbortError") throw e;
    throw new ApiError(0, "network", "Cannot reach the server. Check that the backend is running.");
  }
  if (!res.ok) {
    failOnUnauthorized(res);
    throw await toApiError(res);
  }
  if (!res.body) throw new ApiError(0, "no_stream", "The server did not return a stream.");

  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  const dispatch = (events: SSEEvent[]) => {
    for (const { event, data } of events) {
      const d = data as Record<string, any>; // eslint-disable-line @typescript-eslint/no-explicit-any
      if (event === "meta") h.onMeta(d.conversation_id);
      else if (event === "token") h.onToken(d.text);
      else if (event === "sources") h.onSources(d.sources);
      else if (event === "escalated") h.onEscalated(d.reason ?? null);
      else if (event === "done") h.onDone(d as DoneInfo);
      else if (event === "error") h.onError(d.message);
    }
  };
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const parsed = parseSSE(buffer);
    buffer = parsed.rest;
    dispatch(parsed.events);
  }
  buffer += decoder.decode();
  dispatch(parseSSE(buffer + "\n\n").events); // flush a final event lacking its trailing blank line
}
