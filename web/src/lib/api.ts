/** Types for the API's responses, and one small client. */

const BASE = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

export type Status = "open" | "waiting_customer" | "with_specialist" | "solved";
export type Outcome = "answered" | "action_taken" | "asked_customer" | "abstained" | "escalated" | "refused";

export interface Case {
  reason: string;
  queue: string;
  priority: "normal" | "urgent";
  summary: string;
  recommended_action: string;
  refund: { order_id: string; amount: number; reason: string } | null;
  due_at: string | null;
  response_time: string;
}

export interface Conversation {
  id: string;
  email: string;
  subject: string;
  status: Status;
  ticket_id: string | null;
  open_case: Case | null;
  created_at: string;
  updated_at: string;
  preview?: string;
  last_run_id?: string;
}

export interface Message {
  id: string;
  role: "customer" | "assistant" | "specialist";
  body: string;
  author: string | null;
  run_id: string | null;
  citations: string[];
  created_at: string;
}

export interface Approval {
  id: string;
  conversation_id: string;
  run_id: string;
  status: "pending" | "deciding" | "decided";
  case: Case;
  proposed_reply: string | null;
  created_at: string;
}

export interface Customer {
  email: string;
  name: string | null;
  since: string | null;
  loyalty: { tier: string; points: number; reward_value_available: number; spend_last_12_months: number } | null;
  orders: { order_id: string; placed_at: string; status: string; total: number; items: string[] }[];
  notes: { created_at: string; author: string; body: string }[];
  memory: { facts: { kind: string; text: string }[]; past_conversations: { summary: string; outcome: string; created_at: string }[] };
}

export interface ConversationView {
  conversation: Conversation;
  messages: Message[];
  runs: { id: string; turn: number; status: string; started_at: string }[];
  approval: Approval | null;
  customer: Customer;
}

export interface RunRow {
  id: string;
  conversation_id: string;
  turn: number;
  status: string;
  started_at: string;
  message: string;
  outcome: Outcome | null;
  duration_ms: number | null;
  cost_usd: number | null;
}

export interface RunEvent {
  seq: number;
  ts: string;
  type: string;
  step?: string;
  // Payloads differ by type; the trace reads the fields it knows.
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  [key: string]: any;
}

export interface Metric {
  value: number;
  low?: number;
  high?: number;
  n: number;
}

export interface Turn {
  message: string;
  reply: string;
  outcome: Outcome;
  intents: string[];
  retrieved: string[];
  citations: string[];
  escalation: { reason: string; queue: string; priority: string; summary: string } | null;
  revisions: number;
  blocked: string[];
  tools: { tool: string; args: Record<string, unknown>; ok: boolean; error: string | null }[];
}

export interface Trial {
  trial: number;
  passed: boolean;
  cost_usd: number;
  failures?: string[];
  facts?: { fact: string; wanted: boolean; holds: boolean; reason: string }[];
  claims?: { claim: string; reason: string; supported: boolean }[] | null;
  turns?: Turn[];
}

export interface EvalCase {
  id: string;
  category: string;
  split: "dev" | "test";
  say: string[];
  trials: Trial[];
}

export interface EvalRun {
  id: string;
  created_at: string;
  git_sha: string;
  mode: "live" | "replay" | "stub";
  variant: "team" | "single";
  agent_model: string;
  judge_model: string | null;
  trials: number;
  n_cases: number;
  metrics: Record<string, Metric>;
  by_split?: Record<string, Metric>;
  by_category: Record<string, Metric>;
  spent_usd: number;
  cases: EvalCase[];
}

export interface RetrievalResult {
  created_at: string;
  queries: number;
  arms: { name: string; note: string; hit_1: number; hit_3: number; hit_5: number; mrr: number; p50_ms: number }[];
}

export interface Health {
  mode: string;
  model: string;
  spent_usd: number;
  budget_usd: number;
}

export interface Stats {
  conversations: number;
  automated_share: number | null;
  waiting_for_specialist: number;
  p50_ms: number | null;
  p95_ms: number | null;
  cost_per_conversation: number | null;
}

export class ApiError extends Error {}

async function request<T>(path: string, body?: unknown): Promise<T> {
  let response: Response;
  try {
    response = await fetch(BASE + path, body === undefined ? undefined : { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body) });
  } catch {
    throw new ApiError("The API is not reachable. Start it with: make api");
  }
  if (!response.ok) {
    const detail = await response.json().catch(() => null);
    throw new ApiError(detail?.error?.message ?? `The request failed (${response.status}).`);
  }
  return response.json();
}

export const api = {
  health: () => request<Health>("/api/health"),
  stats: () => request<Stats>("/api/stats"),
  conversations: () => request<Conversation[]>("/api/conversations"),
  conversation: (id: string) => request<ConversationView>(`/api/conversations/${id}`),
  start: (email: string, message: string) => request<{ conversation_id: string; run_id: string }>("/api/conversations", { email, message }),
  say: (id: string, message: string) => request<{ run_id: string }>(`/api/conversations/${id}/messages`, { message }),
  decide: (id: string, body: { specialist: string; decision: "approve" | "reply"; reply?: string; amount?: number }) => request<Approval>(`/api/approvals/${id}/decision`, body),
  runs: () => request<RunRow[]>("/api/runs"),
  passage: (id: string) => request<{ id: string; title: string; section: string; text: string; last_updated: string }>(`/api/passages/${encodeURIComponent(id)}`),
  evals: () => request<{ runs: EvalRun[]; retrieval: RetrievalResult | null }>("/api/evals"),
};

/** Follow a run. Replays what already happened, then stays live. The browser reconnects by itself and resumes after the last event. */
export function followRun(runId: string, onEvent: (event: RunEvent) => void): () => void {
  const source = new EventSource(`${BASE}/api/runs/${runId}/events`);
  source.onmessage = (message) => {
    const event = JSON.parse(message.data) as RunEvent;
    onEvent(event);
    if (event.type === "run.finished") source.close();
  };
  return () => source.close();
}
