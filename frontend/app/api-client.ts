export type Role = "customer" | "agent" | "approver" | "finance" | "viewer";
export type Identity = { tenant: string; username: string; role: Role };
export type Order = {
  order_id: string;
  customer_id: string;
  status: string;
  purchased_at: string;
  delivered_at: string | null;
};
export type OrderDetail = Order & {
  items: { line_no: number; product_id: string; category: string | null; price: string; freight: string }[];
  payments: { sequence_no: number; method: string; installments: number; amount: string }[];
};
export type ReturnCase = {
  id: string;
  order_id: string;
  line_no: number;
  status: string;
  policy_code: string;
  requested_on: string;
  refund_amount: string;
  reason: Reason;
  origin: string;
};
export type Refund = { id: string; status: string; currency: string; amount: string };
export type AuditEvent = { id: number; actor: string | null; event_type: string; created_at: string };
export type Reason = "unwanted" | "damaged" | "wrong_item" | "other";
export type Condition = "unopened" | "opened" | "damaged";
export type Draft = { order_id: string; line_no: number; reason: Reason; condition: Condition };
export type AssistantReply = {
  message: string;
  intent: string;
  draft?: Draft | null;
  taskId?: string;
  trace?: { seq: number; tool_name: string; outcome: string; duration_ms: number }[];
  plannerMetrics?: { execution_source?: "live_llm" | "deterministic_fallback"; model?: string | null };
};
export type PlannerMetrics = {
  execution_source?: "live_llm" | "deterministic_fallback";
  model?: string | null;
  routed_via?: string;
  attempts?: number;
  latency_ms?: number;
  prompt_tokens?: number;
  completion_tokens?: number;
  total_tokens?: number;
  reasoning_tokens?: number;
  http_status?: number;
  json_valid?: boolean;
  fallback_reason?: string;
};
export type AgentTaskReply = {
  id: string;
  status: string;
  tool_calls: number;
  result: {
    kind: string;
    message?: string;
    intent?: string;
    order?: { order_id: string; status: string; items: { line_no: number; category: string | null; product_id?: string; price?: string }[] };
    draft?: Draft;
    eligibility?: {
      eligibility?: string;
      line_no?: number;
      refund_amount?: string;
      reason_code?: string;
      human_approval_required: boolean;
      refund_breakdown?: {
        item_subtotal: string;
        tax: string | null;
        original_freight: string;
        refundable_freight: string;
        policy_calculated_amount: string;
        determination: "final" | "human_review_required";
      };
    };
    policy?: { return_window_days: number; refund_shipping?: boolean; review_damaged_claims?: boolean; review_amount_threshold?: string };
    refund_amount?: string;
    reason_code?: string;
    human_approval_required?: boolean;
    confirmed_return_id?: string;
    order_options?: { order_id: string; status: string }[];
  } | null;
  trace: { seq: number; tool_name: string; outcome: string; duration_ms: number; created_at?: string }[];
  planner_metrics?: PlannerMetrics;
  created_at?: string;
  updated_at?: string;
  retry_count?: number;
  request_message?: string;
  conversation_id?: string;
  order_id?: string | null;
};

export type AgentTelemetry = {
  tasks_by_status: Record<string, number>;
  planner_sources: Record<string, number>;
  execution_latency: { samples: number; p50_ms: number | null; p95_ms: number | null; measurement: string };
  recovery: { attempts: number; recovered_tasks: number };
  provider_observation: { configured: boolean; source: string | null; model: string | null; observed_at: string | null; meaning: string };
  recent_tasks: {
    id: string;
    status: string;
    tool_calls: number;
    retry_count: number;
    planner_metrics?: PlannerMetrics;
    result_kind?: string | null;
    created_at?: string;
    updated_at?: string;
    trace: { seq: number; tool_name: string; outcome: string; duration_ms: number; created_at?: string }[];
  }[];
};

export class ApiError extends Error {
  constructor(readonly status: number, message: string) {
    super(message);
  }
}

const errors: Record<string, string> = {
  invalid_credentials: "The workspace, username or password is incorrect.",
  insufficient_role: "Your role cannot perform this action.",
  order_not_found: "This order is unavailable in your workspace.",
  order_line_not_found: "This order item is unavailable.",
  return_not_found: "This return is unavailable in your workspace.",
  return_already_exists: "An active return already exists for this item.",
  return_not_refundable: "This return cannot be refunded in its current state.",
  refund_exceeds_paid_balance: "The refund exceeds the remaining amount paid.",
  return_already_reviewed: "This return already has a review decision.",
  return_not_in_review: "This return is no longer awaiting a decision.",
  self_approval_forbidden: "The person who requested the return cannot approve it.",
  database_unavailable: "The service is temporarily unavailable. Try again shortly.",
};

export async function request<T>(path: string, token?: string, body?: unknown, key?: string): Promise<T> {
  const headers = new Headers({ Accept: "application/json" });
  if (token) headers.set("Authorization", `Bearer ${token}`);
  if (key) headers.set("Idempotency-Key", key);
  if (body !== undefined) headers.set("Content-Type", "application/json");
  const result = await fetch(`/api${path}`, {
    method: body === undefined ? "GET" : "POST",
    body: body === undefined ? undefined : JSON.stringify(body),
    cache: "no-store",
    headers,
  });
  const data = await result.json().catch(() => null);
  if (!result.ok) {
    const detail = data && typeof data.detail === "string" ? data.detail : "";
    const fallback = result.status === 422 ? "Check the information you entered and try again." : "The request could not be completed.";
    throw new ApiError(result.status, errors[detail] ?? fallback);
  }
  return data as T;
}

export function humanize(value: string) {
  return value.replace(/[_.]/g, " ").replace(/^./, (first) => first.toUpperCase());
}

export function money(value: string) {
  return `R$ ${value}`;
}

export function dateLabel(value: string | null) {
  if (!value) return "—";
  const date = new Date(`${value.slice(0, 10)}T00:00:00Z`);
  return new Intl.DateTimeFormat("en", {
    day: "numeric", month: "short", year: "numeric", timeZone: "UTC",
  }).format(date);
}
