export interface Source {
  n: number;
  chunk_id: string;
  document_id: string;
  filename: string;
  page_start: number | null;
  page_end: number | null;
  score: number;
  text: string;
  cited: boolean;
}

export type Role = "user" | "agent" | "admin";
export type Rating = "up" | "down";
export type ConversationStatus = "open" | "escalated" | "resolved";

export interface User {
  id: string;
  email: string;
  role: Role;
  is_active: boolean;
  created_at: string;
}

export interface TokenResponse {
  access_token: string;
  token_type: string;
  user: User;
}

export interface ChatMessage {
  id: string;
  role: "user" | "assistant" | "agent";
  content: string;
  sources: Source[] | null;
  abstained: boolean;
  latency_ms: number | null;
  kind?: string | null;
  cached?: boolean;
  my_feedback?: Rating | null;
  grounding_flags?: { unsupported_numbers?: string[] } | null;
  created_at?: string;
  pending?: boolean;
  error?: string;
}

export interface Conversation {
  id: string;
  title: string;
  created_at: string;
  updated_at: string;
  status: ConversationStatus;
  escalation_reason: string | null;
}

export interface AgentRow {
  id: string;
  title: string;
  status: ConversationStatus;
  escalation_reason: string | null;
  user_email: string | null;
  assigned_agent_email: string | null;
  escalated_at: string | null;
  updated_at: string;
  message_count: number;
}

export interface Topic {
  title: string;
  summary: string;
  prompt: string;
}

export interface AgentDraft {
  draft: string;
  sources: Source[];
}

export interface AgentDetail extends AgentRow {
  summary: string[];
  unanswered: string[];
  messages: ChatMessage[];
}

export interface Stats {
  totals: { users: number; conversations: number; user_messages: number; documents_ready: number; cache_entries: number };
  answers: { rag_total: number; abstained: number; abstain_rate: number | null; cached: number; cache_hit_rate: number | null; avg_latency_ms: number | null; flagged_numbers: number };
  conversations_by_status: Record<string, number>;
  escalations_by_reason: Record<string, number>;
  intents: Record<string, number>;
  feedback: { up: number; down: number };
  messages_per_day: Array<{ date: string; count: number }>;
  top_unanswered: Array<{ question: string; count: number; last_asked: string }>;
  recent_negative_feedback: Array<{ question: string | null; comment: string | null; created_at: string }>;
}

export interface ConversationDetail extends Conversation {
  messages: ChatMessage[];
}

export interface DocumentInfo {
  id: string;
  filename: string;
  size_bytes: number;
  status: "processing" | "ready" | "failed";
  error: string | null;
  page_count: number;
  chunk_count: number;
  created_at: string;
}

export interface Health {
  status: "ok" | "degraded";
  embedding_model: string;
  vector_count: number;
  documents_ready: number;
  llm_provider: string;
}
