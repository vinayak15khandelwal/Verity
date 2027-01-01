// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { MemoryRouter } from "react-router-dom";
import { api } from "../lib/api";
import { streamChat } from "../lib/sse";
import ChatView from "./ChatView";
import AgentInbox from "./AgentInbox";

vi.mock("../lib/sse", () => ({ streamChat: vi.fn() }));
let root: Root;
let host: HTMLDivElement;
beforeEach(() => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  Element.prototype.scrollIntoView = vi.fn();
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
});
afterEach(() => {
  act(() => root.unmount());
  host.remove();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

it("sends the suggested question through the chat stream from the empty screen", async () => {
  vi.spyOn(api, "health").mockRejectedValue(new Error());
  vi.spyOn(api, "topics").mockResolvedValue([{title: "Shipping", summary: "Delivery times", prompt: "What about shipping?"}]);
  await act(async () => root.render(<MemoryRouter><ChatView onChanged={() => {}} /></MemoryRouter>));
  const button = host.querySelector<HTMLButtonElement>(".starters button")!;
  expect(button.textContent).toBe("Shipping");
  await act(async () => button.click());
  expect(vi.mocked(streamChat).mock.calls[0][0]).toEqual({message: "What about shipping?", conversation_id: null});
  expect(host.querySelector(".starters")).toBeNull();
});

it("shows an editable preview without sending or carrying it to another customer", async () => {
  const row = {id: "a", title: "Returns", status: "escalated" as const, user_email: null, assigned_agent_email: null,
    escalation_reason: "repeated_unanswered", escalated_at: null, updated_at: "", message_count: 2};
  vi.spyOn(api, "agentQueue").mockResolvedValue([row, {...row, id: "b"}]);
  vi.spyOn(api, "agentConversation").mockImplementation(async id => ({...row, id, messages: [],
    summary: ["Return window", "Customer is waiting"], unanswered: ["How long?"]}));
  vi.spyOn(api, "agentDraft").mockResolvedValue({draft: "30 days [1]", sources: []});
  const send = vi.spyOn(api, "agentReply");
  await act(async () => root.render(<AgentInbox />));
  const customers = host.querySelectorAll<HTMLButtonElement>(".inboxitem");
  await act(async () => customers[0].click());
  expect(host.querySelector(".handoff")?.textContent).toContain("How long?");
  await act(async () => host.querySelector<HTMLButtonElement>(".copilot button")!.click());
  const input = host.querySelector("textarea")!;
  expect(input.value).toBe("30 days [1]");
  expect(input.disabled).toBe(false);
  expect(send).not.toHaveBeenCalled();
  await act(async () => customers[1].click());
  expect(host.querySelector("textarea")!.value).toBe("");
});
