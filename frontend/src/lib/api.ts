import type {
  AgentDraft, Topic, AgentDetail, AgentRow, ChatMessage, Conversation, ConversationDetail, ConversationStatus, DocumentInfo, Health, Rating,
  Role, Stats, TokenResponse, User,
} from "./types";

export class ApiError extends Error {
  constructor(public status: number, public code: string, message: string) {
    super(message);
  }
}

// The access token lives in sessionStorage: it disappears when the tab closes. Trade-off: JavaScript can read it,
// so an XSS bug would expose it (an httpOnly cookie would not, but needs CSRF protection). Answers are rendered as
// data, never as HTML, to keep that risk low.
const TOKEN_KEY = "verity.token";
export const getToken = (): string => {
  try { return sessionStorage.getItem(TOKEN_KEY) ?? ""; } catch { return ""; }
};
export const setToken = (value: string): void => {
  try { value ? sessionStorage.setItem(TOKEN_KEY, value) : sessionStorage.removeItem(TOKEN_KEY); } catch { /* storage blocked */ }
};

let onUnauthorized: (() => void) | null = null;
/** Called when an authenticated request comes back 401 (expired / revoked session). */
export const setUnauthorizedHandler = (fn: (() => void) | null): void => { onUnauthorized = fn; };

/** Turn any failed Response into an ApiError, understanding both our error envelope and FastAPI's 422 shape. */
export async function toApiError(res: Response): Promise<ApiError> {
  let code = "http_error";
  let message = `Request failed (${res.status}).`;
  try {
    const body = await res.json();
    if (body?.error) {
      code = body.error.code;
      message = body.error.message;
    } else if (Array.isArray(body?.detail)) {
      code = "validation_error";
      message = "The request was not valid.";
    }
  } catch { /* non-JSON body */ }
  return new ApiError(res.status, code, message);
}

export const authHeaders = (): Record<string, string> => {
  const t = getToken();
  return t ? { Authorization: `Bearer ${t}` } : {};
};

/** Shared failure handling for every request, including the streaming one. */
export function failOnUnauthorized(res: Response): void {
  if (res.status === 401 && getToken()) onUnauthorized?.();
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  for (const [k, v] of Object.entries(authHeaders())) headers.set(k, v);
  let res: Response;
  try {
    res = await fetch(`/api${path}`, { ...init, headers });
  } catch {
    throw new ApiError(0, "network", "Cannot reach the server. Check that the backend is running.");
  }
  if (!res.ok) {
    failOnUnauthorized(res);
    throw await toApiError(res);
  }
  return res.status === 204 ? (undefined as T) : ((await res.json()) as T);
}

const json = (method: string, body?: unknown): RequestInit => ({
  method,
  headers: { "Content-Type": "application/json" },
  body: body === undefined ? undefined : JSON.stringify(body),
});

export const api = {
  topics: () => request<Topic[]>("/topics"),
  health: () => request<Health>("/health"),
  // auth
  login: (email: string, password: string) => request<TokenResponse>("/auth/login", json("POST", { email, password })),
  register: (email: string, password: string) => request<TokenResponse>("/auth/register", json("POST", { email, password })),
  me: () => request<User>("/auth/me"),
  // customer
  conversations: () => request<Conversation[]>("/conversations"),
  conversation: (id: string) => request<ConversationDetail>(`/conversations/${id}`),
  deleteConversation: (id: string) => request<void>(`/conversations/${id}`, { method: "DELETE" }),
  escalate: (id: string) => request<Conversation>(`/conversations/${id}/escalate`, { method: "POST" }),
  rate: (messageId: string, rating: Rating) => request<{ rating: Rating }>(`/messages/${messageId}/feedback`, json("POST", { rating })),
  // admin: documents
  documents: () => request<DocumentInfo[]>("/documents"),
  uploadDocument: (file: File) => {
    const form = new FormData();
    form.append("file", file);
    return request<DocumentInfo>("/documents", { method: "POST", body: form });
  },
  deleteDocument: (id: string) => request<void>(`/documents/${id}`, { method: "DELETE" }),
  // agent
  agentQueue: (status: ConversationStatus | "all") => request<AgentRow[]>(`/agent/conversations?status=${status}`),
  agentConversation: (id: string) => request<AgentDetail>(`/agent/conversations/${id}`),
  agentDraft: (id: string) => request<AgentDraft>(`/agent/conversations/${id}/draft`, { method: "POST" }),
  agentReply: (id: string, content: string) => request<ChatMessage>(`/agent/conversations/${id}/reply`, json("POST", { content })),
  agentResolve: (id: string) => request<AgentRow>(`/agent/conversations/${id}/resolve`, { method: "POST" }),
  // admin: analytics + users
  stats: () => request<Stats>("/admin/stats"),
  users: () => request<User[]>("/admin/users"),
  updateUser: (id: string, patch: { role?: Role; is_active?: boolean }) => request<User>(`/admin/users/${id}`, json("PATCH", patch)),
};
