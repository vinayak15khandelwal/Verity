import { describe, expect, it } from "vitest";
import { parseSSE } from "./sse";

const frame = (event: string, data: object) => `event: ${event}\ndata: ${JSON.stringify(data)}\n\n`;

describe("parseSSE", () => {
  it("parses several complete events from one chunk", () => {
    const { events, rest } = parseSSE(frame("meta", { conversation_id: "c1" }) + frame("token", { text: "Hi" }));
    expect(events).toEqual([
      { event: "meta", data: { conversation_id: "c1" } },
      { event: "token", data: { text: "Hi" } },
    ]);
    expect(rest).toBe("");
  });

  it("keeps an incomplete trailing event in `rest` until the next chunk completes it", () => {
    const full = frame("token", { text: "split me" });
    const first = parseSSE(full.slice(0, 20));
    expect(first.events).toEqual([]);
    const second = parseSSE(first.rest + full.slice(20));
    expect(second.events).toEqual([{ event: "token", data: { text: "split me" } }]);
  });

  it("survives a chunk boundary between the two newlines that end an event", () => {
    const full = frame("done", { abstained: false });
    const a = parseSSE(full.slice(0, -1));
    expect(a.events).toEqual([]);
    expect(parseSSE(a.rest + "\n").events).toHaveLength(1);
  });

  it("handles CRLF line endings, comments and non-ASCII text", () => {
    const raw = ": keep-alive\r\nevent: token\r\ndata: {\"text\":\"café ✓\"}\r\n\r\n";
    expect(parseSSE(raw).events).toEqual([{ event: "token", data: { text: "café ✓" } }]);
  });

  it("skips malformed JSON frames without throwing", () => {
    const { events } = parseSSE("event: token\ndata: {not json\n\n" + frame("token", { text: "ok" }));
    expect(events).toEqual([{ event: "token", data: { text: "ok" } }]);
  });
});
