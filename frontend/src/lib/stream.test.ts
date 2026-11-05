import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError, setToken, setUnauthorizedHandler } from "./api";
import { streamChat } from "./sse";
import type { ChatHandlers } from "./sse";

const enc = new TextEncoder();
const frame = (event: string, data: object) => `event: ${event}\ndata: ${JSON.stringify(data)}\n\n`;

function streamOf(chunks: string[]): Response {
  const body = new ReadableStream<Uint8Array>({
    start(controller) {
      for (const c of chunks) controller.enqueue(enc.encode(c));
      controller.close();
    },
  });
  return new Response(body, { status: 200, headers: { "Content-Type": "text/event-stream" } });
}

function handlers(log: string[]): ChatHandlers {
  return {
    onMeta: (id) => log.push(`meta:${id}`),
    onToken: (t) => log.push(`token:${t}`),
    onSources: (s) => log.push(`sources:${s.length}`),
    onEscalated: (r) => log.push(`escalated:${r}`),
    onDone: (d) => log.push(`done:${d.message_id}`),
    onError: (m) => log.push(`error:${m}`),
  };
}

const store = new Map<string, string>();
beforeEach(() => {
  store.clear();
  vi.stubGlobal("sessionStorage", {
    getItem: (k: string) => store.get(k) ?? null,
    setItem: (k: string, v: string) => void store.set(k, v),
    removeItem: (k: string) => void store.delete(k),
  });
});
afterEach(() => {
  vi.unstubAllGlobals();
  setUnauthorizedHandler(null);
});

describe("streamChat", () => {
  it("dispatches every event type in order, even when network chunks split events", async () => {
    const full = frame("meta", { conversation_id: "c1" }) + frame("token", { text: "Hi " }) +
      frame("escalated", { reason: "user_requested", waiting: true }) + frame("done", { message_id: null, abstained: false, cited: [], latency_ms: 5 });
    const cut = [7, 61, 140]; // arbitrary uneven boundaries, including mid-line
    const chunks = [full.slice(0, cut[0]), full.slice(cut[0], cut[1]), full.slice(cut[1], cut[2]), full.slice(cut[2])];
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(streamOf(chunks)));
    const log: string[] = [];
    await streamChat({ message: "x", conversation_id: null }, handlers(log));
    expect(log).toEqual(["meta:c1", "token:Hi ", "escalated:user_requested", "done:null"]);
  });

  it("flushes a final event that lacks its terminating blank line", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(streamOf([frame("meta", { conversation_id: "c9" }).trimEnd()])));
    const log: string[] = [];
    await streamChat({ message: "x", conversation_id: null }, handlers(log));
    expect(log).toEqual(["meta:c9"]);
  });

  it("sends the bearer token", async () => {
    setToken("tok-123");
    const fetchMock = vi.fn().mockResolvedValue(streamOf([frame("done", { message_id: "m1", abstained: false, cited: [], latency_ms: 1 })]));
    vi.stubGlobal("fetch", fetchMock);
    await streamChat({ message: "x", conversation_id: null }, handlers([]));
    expect(fetchMock.mock.calls[0][1].headers.Authorization).toBe("Bearer tok-123");
  });

  it("signs the user out on 401 when a token was in use, and surfaces the server message", async () => {
    setToken("expired");
    const onUnauthorized = vi.fn();
    setUnauthorizedHandler(onUnauthorized);
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ error: { code: "unauthorized", message: "Your session has expired." } }), { status: 401 })));
    const err = await streamChat({ message: "x", conversation_id: null }, handlers([])).catch((e) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect(err.status).toBe(401);
    expect(err.message).toBe("Your session has expired.");
    expect(onUnauthorized).toHaveBeenCalledOnce();
  });

  it("does not trigger sign-out for a 401 when no token was sent", async () => {
    const onUnauthorized = vi.fn();
    setUnauthorizedHandler(onUnauthorized);
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response("{}", { status: 401 })));
    await streamChat({ message: "x", conversation_id: null }, handlers([])).catch(() => undefined);
    expect(onUnauthorized).not.toHaveBeenCalled();
  });

  it("maps a network failure to a friendly error", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("failed to fetch")));
    const err = await streamChat({ message: "x", conversation_id: null }, handlers([])).catch((e) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect(err.code).toBe("network");
  });
});
