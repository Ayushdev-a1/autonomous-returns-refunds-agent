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
export type PlannerMetrics = { execution_source?: "live_llm" | "deterministic_fallback"; model?: string | null };
export type AgentTaskReply = {
  id: string;
  status: string;
  tool_calls: number;
  result: {
    kind: string;
    message?: string;
    intent?: string;
    order?: { order_id: string; status: string; items: { line_no: number; category: string | null }[] };
    draft?: Draft;
    eligibility?: { human_approval_required: boolean };
    policy?: { return_window_days: number };
  };
  trace: { seq: number; tool_name: string; outcome: string; duration_ms: number }[];
  planner_metrics?: PlannerMetrics;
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
