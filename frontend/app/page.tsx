"use client";

import { createRealtimeClient, type SealedLiveQuery } from "@neon/realtime/client";
import { type FormEvent, useEffect, useRef, useState } from "react";
import {
  ApiError, type AgentTaskReply, type AgentTelemetry, type AuditEvent, type Condition, type Draft, type Identity,
  type Order, type OrderDetail, type Reason, type Refund, type ReturnCase, dateLabel, humanize,
  money, request,
} from "./api-client";

type Session = Identity & { token: string; expiresAt: number };
type View = "orders" | "returns" | "assistant" | "agent";
type CaseDetails = { info: ReturnCase; refund: Refund | null; audit: AuditEvent[] | null };
const PAGE_SIZE = 30;
const reasons: Reason[] = ["unwanted", "damaged", "wrong_item", "other"];
const conditions: Condition[] = ["unopened", "opened", "damaged"];

function errorMessage(error: unknown) {
  return error instanceof ApiError ? error.message : "Could not reach the service. Try again.";
}

function Brand() {
  return <div className="brand"><span className="brand-mark" aria-hidden="true">↶</span>Returns &amp; Refunds</div>;
}

function SignIn({ onSignIn }: { onSignIn: (session: Session) => void }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const [neonEnabled, setNeonEnabled] = useState(false);
  const [useNeon, setUseNeon] = useState(false);
  useEffect(() => {
    let active = true;
    void request<{ neon: boolean }>("/auth/providers")
      .then(providers => { if (active) setNeonEnabled(providers.neon); })
      .catch(() => {});
    return () => { active = false; };
  }, []);

  async function signIn(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    const form = new FormData(event.currentTarget);
    setBusy(true);
    setError("");
    try {
      const credentials = {
        tenant: String(form.get("workspace")).trim().toLowerCase(),
        username: String(form.get("username")).trim().toLowerCase(),
        password: String(form.get("password")),
        provider: useNeon ? "neon" : "local",
      };
      const startedAt = Date.now();
      const { access_token, expires_in } = await request<{ access_token: string; expires_in: number }>(
        "/auth/token", undefined, credentials,
      );
      const identity = await request<Identity>("/auth/me", access_token);
      onSignIn({ ...identity, token: access_token, expiresAt: startedAt + expires_in * 1000 });
    } catch (error) {
      setError(errorMessage(error));
    } finally {
      setBusy(false);
    }
  }

  return <main className="signin">
    <section aria-labelledby="signin-title" className="signin-card">
      <Brand />
      <h1 id="signin-title">Sign in to your workspace</h1>
      <p className="muted">View your orders, submit returns and track refunds.</p>
      <form onSubmit={signIn} className="vertical-form">
        <label>Workspace<input name="workspace" autoCapitalize="none" spellCheck={false} maxLength={63} required /></label>
        {neonEnabled && <label>Sign-in method<select value={useNeon ? "neon" : "local"} onChange={event => setUseNeon(event.target.value === "neon")}>
          <option value="local">Workspace account</option>
          <option value="neon">Neon Auth</option>
        </select></label>}
        <label>{useNeon ? "Email" : "Username"}<input name="username" type={useNeon ? "email" : "text"} autoComplete="username" maxLength={128} required /></label>
        <label>Password<input name="password" type="password" autoComplete="current-password" maxLength={256} required /></label>
        {error && <p role="alert" className="error">{error}</p>}
        <button className="primary" disabled={busy}>{busy ? "Signing in…" : "Sign in"}</button>
      </form>
    </section>
  </main>;
}

function Status({ value, testId }: { value: string; testId?: string }) {
  return <span data-testid={testId} className={`status status-${value}`}>{humanize(value)}</span>;
}

function OrderPane({ order, draft, onDraft, onReturn, canReturn, disabled }: {
  order: OrderDetail;
  draft: Draft | null;
  onDraft: (draft: Draft | null) => void;
  onReturn: () => void;
  canReturn: boolean;
  disabled: boolean;
}) {
  return <article className="card detail" aria-label="Order details" data-testid="order-detail">
    <header className="detail-head"><div><h2>Order details</h2><p className="reference">{order.order_id}</p></div><Status value={order.status} /></header>
    <dl className="attributes">
      <div><dt>Purchased</dt><dd>{dateLabel(order.purchased_at)}</dd></div>
      <div><dt>Delivered</dt><dd>{dateLabel(order.delivered_at)}</dd></div>
    </dl>
    <h3>Items</h3>
    {order.items.length ? <ul className="records">{order.items.map(item => <li key={item.line_no}>
      <div><strong>{item.category ? humanize(item.category) : `Item ${item.line_no}`}</strong><span className="reference">{item.product_id}</span></div>
      <div className="record-actions"><span>{money(item.price)}</span>{canReturn && <button
        className="secondary compact" disabled={disabled} data-testid={`request-line-${item.line_no}`}
        onClick={() => onDraft({ order_id: order.order_id, line_no: item.line_no, reason: "unwanted", condition: "unopened" })}
      >Request return</button>}</div>
    </li>)}</ul> : <p className="muted">This order has no item records.</p>}
    {draft && <form className="inset vertical-form" onSubmit={event => { event.preventDefault(); onReturn(); }}>
      <h3>Return item {draft.line_no}</h3>
      <label>Reason<select value={draft.reason} onChange={event => onDraft({ ...draft, reason: event.target.value as Reason })}>
        {reasons.map(reason => <option key={reason} value={reason}>{humanize(reason)}</option>)}
      </select></label>
      <label>Condition<select value={draft.condition} onChange={event => onDraft({ ...draft, condition: event.target.value as Condition })}>
        {conditions.map(condition => <option key={condition} value={condition}>{humanize(condition)}</option>)}
      </select></label>
      <div className="actions"><button className="primary" disabled={disabled}>Submit return</button>
        <button type="button" className="secondary" onClick={() => onDraft(null)} disabled={disabled}>Cancel</button></div>
    </form>}
    <h3>Payments</h3>
    {order.payments.length ? <ul className="records">{order.payments.map(payment => <li key={payment.sequence_no}>
      <div><strong>{humanize(payment.method)}</strong><span className="muted">{payment.installments} installments</span></div>
      <strong>{money(payment.amount)}</strong>
    </li>)}</ul> : <p className="muted">This order has no payment records.</p>}
  </article>;
}

function ReturnPane({ details, role, busy, onReview, onRefund, onRefresh }: {
  details: CaseDetails;
  role: Identity["role"];
  busy: boolean;
  onReview: (decision: "approve" | "reject", note: string) => void;
  onRefund: () => void;
  onRefresh: () => void;
}) {
  const { info, refund, audit } = details;
  const [note, setNote] = useState("");
  return <article className="card detail" data-testid="return-detail" aria-label="Return details">
    <header className="detail-head"><div><h2>Return details</h2><p className="reference">{info.id}</p></div><Status value={info.status} /></header>
    <dl className="attributes">
      <div><dt>Order</dt><dd className="reference">{info.order_id}</dd></div>
      <div><dt>Item</dt><dd>{info.line_no}</dd></div>
      <div><dt>Requested</dt><dd>{dateLabel(info.requested_on)}</dd></div>
      <div><dt>Reason</dt><dd>{humanize(info.reason)}</dd></div>
      <div><dt>Policy decision</dt><dd>{humanize(info.policy_code)}</dd></div>
      <div><dt>Refund amount</dt><dd>{info.status === "in_review" ? "Pending human review" : money(info.refund_amount)}</dd></div>
    </dl>
    {info.origin === "synthetic" && <p className="badge">Historical demonstration</p>}
    {role === "approver" && info.status === "in_review" && info.origin !== "synthetic" &&
      <form className="inset vertical-form" onSubmit={event => {
        event.preventDefault();
        const submitter = (event.nativeEvent as SubmitEvent).submitter as HTMLButtonElement | null;
        if (submitter?.value === "approve" || submitter?.value === "reject") {
          onReview(submitter.value, note.trim());
        }
      }}>
        <h3>Review decision</h3>
        <label>Review note<textarea required maxLength={1000} value={note} onChange={event => setNote(event.target.value)} /></label>
        <div className="actions">
          <button className="primary" value="approve" disabled={busy || !note.trim()}>Approve return</button>
          <button className="secondary" value="reject" disabled={busy || !note.trim()}>Reject return</button>
        </div>
      </form>}
    <div className="section-head"><h3>Refund tracking</h3>
      <button className="secondary compact" type="button" onClick={onRefresh} disabled={busy}>Refresh status</button></div>
    {refund ? <div className="refund-details"><p className="refund"><Status value={refund.status} testId="refund-status" /><strong>{money(refund.amount)}</strong></p>
      <p className="simulator-reference"><span>Simulated transaction</span><code>{refund.id}</code></p>
    </div>
      : <p className="muted">No refund has been recorded.</p>}
    {role === "finance" && info.status === "approved" && Number(info.refund_amount) > 0 &&
      !refund && info.origin !== "synthetic" && <button className="primary" type="button" onClick={onRefund} disabled={busy}>Queue refund</button>}
    {audit && <><h3>Audit history</h3>
      {audit.length ? <ol className="timeline">{audit.map(event => <li key={event.id} data-testid={`audit-event-${event.event_type}`}>
        <strong>{humanize(event.event_type)}</strong>
        <span className="muted">{dateLabel(event.created_at)} · {event.actor ?? "System"}</span>
      </li>)}</ol> : <p className="muted">No audit events are available.</p>}</>}
  </article>;
}

function AgentResult({ task, canReturn, busy, onDraft, onOpenReturn, onChooseOrder }: {
  task: AgentTaskReply;
  canReturn: boolean;
  busy: boolean;
  onDraft: (draft: Draft, taskId: string) => void;
  onOpenReturn: (id: string) => void;
  onChooseOrder: (id: string) => void;
}) {
  const result = task.result;
  const responseMessage = result?.message ?? (result ? ({
    order: "I found an order available to your account. You can review its status and items below.",
    policy: "Here is the return policy information you asked for.",
    eligibility: "I checked this request against the return policy. Review the eligibility and calculation below.",
    return: "Your return request is recorded. You can track its progress below.",
  }[result.kind] ?? "I checked your request. The details and next steps are shown below.") :
    "This task is still running; its saved result will appear here when execution finishes.");
  const source = task.planner_metrics?.execution_source;
  const duration = task.created_at && task.updated_at
    ? Math.max(0, new Date(task.updated_at).getTime() - new Date(task.created_at).getTime())
    : null;
  return <article className="agent-result" data-testid="agent-task-result">
    <header className="agent-result-head">
      <Status value={task.status} testId="agent-task-status" />
      <span className="muted">{task.created_at ? dateLabel(task.created_at) : "Saved task"}</span>
    </header>
    {task.request_message && <div className="chat-bubble customer-bubble"><span className="eyebrow">You</span><p>{task.request_message}</p></div>}
    <div className="chat-bubble agent-bubble">
      <span className="eyebrow">Returns assistant</span>
      <p>{responseMessage}</p>
    </div>
    {result?.order_options?.length ? <section className="order-choice-card" aria-label="Choose an authorized order">
      <span className="eyebrow">Which order did you mean?</span>
      <p className="muted">These are the matching orders available to your account.</p>
      <div className="order-choice-list">{result.order_options.map(option => <button key={option.order_id} type="button"
        className="secondary" data-testid={`choose-order-${option.order_id}`} disabled={busy}
        onClick={() => onChooseOrder(option.order_id)}>
        <span className="reference">{option.order_id}</span><Status value={option.status} />
      </button>)}</div>
    </section> : null}
    {result?.order && <section className="evidence-card" aria-label="Authorized order details">
      <header><span className="eyebrow">Order details</span><Status value={result.order.status} /></header>
      <strong className="reference">{result.order.order_id}</strong>
      {result.order.items.map(item => <div className="evidence-row" key={item.line_no}>
        <span>Item {item.line_no}{item.category ? ` · ${humanize(item.category)}` : ""}</span>
        {item.price ? <strong>{money(item.price)}</strong> : null}
      </div>)}
    </section>}
    {result?.policy && <section className="evidence-card" aria-label="Policy evidence">
      <span className="eyebrow">Policy evidence</span>
      <div className="evidence-row"><span>Return window</span><strong>{result.policy.return_window_days} days</strong></div>
      <div className="evidence-row"><span>Shipping included</span><strong>{result.policy.refund_shipping === undefined ? "Not returned by task" : result.policy.refund_shipping ? "Yes" : "No"}</strong></div>
      {result.policy.review_amount_threshold && <div className="evidence-row"><span>Human review threshold</span><strong>{money(result.policy.review_amount_threshold)}</strong></div>}
    </section>}
    {(result?.eligibility || result?.refund_amount) && <section className="evidence-card" aria-label="Eligibility and refund calculation">
      <span className="eyebrow">Eligibility &amp; calculation</span>
      {result.eligibility?.eligibility && <div className="evidence-row"><span>Eligibility</span><strong>{humanize(result.eligibility.eligibility)}</strong></div>}
      {result.eligibility?.reason_code && <div className="evidence-row"><span>Policy reason</span><strong>{humanize(result.eligibility.reason_code)}</strong></div>}
      {result.refund_amount && !result.eligibility?.refund_breakdown && <div className="evidence-row"><span>Refund amount</span><strong>{money(result.refund_amount)}</strong></div>}
      {result.eligibility?.refund_amount && !result.eligibility.refund_breakdown && <div className="evidence-row"><span>Refund amount</span><strong>{money(result.eligibility.refund_amount)}</strong></div>}
      {result.eligibility?.refund_breakdown && <>
        <div className="evidence-row"><span>Item subtotal · reference</span><strong>{money(result.eligibility.refund_breakdown.item_subtotal)}</strong></div>
        <div className="evidence-row"><span>Tax · source data</span><strong>{result.eligibility.refund_breakdown.tax === null ? "Tax data unavailable" : money(result.eligibility.refund_breakdown.tax)}</strong></div>
        <div className="evidence-row"><span>Original freight</span><strong>{money(result.eligibility.refund_breakdown.original_freight)}</strong></div>
        <div className="evidence-row"><span>Refundable freight</span><strong>{money(result.eligibility.refund_breakdown.refundable_freight)}</strong></div>
        <div className="evidence-row"><span>{result.eligibility.refund_breakdown.determination === "final" ? "Policy-calculated amount" : "Provisional policy calculation"}</span>
          <strong>{money(result.eligibility.refund_breakdown.policy_calculated_amount)}</strong></div>
        {result.eligibility.refund_breakdown.determination === "human_review_required" &&
          <p className="muted">Final refund amount is set by the backend when an authorized approver records the decision.</p>}
      </>}
      {(result.human_approval_required ?? result.eligibility?.human_approval_required) !== undefined &&
        <div className="evidence-row"><span>Human approval</span><strong>{(result.human_approval_required ?? result.eligibility?.human_approval_required) ? "Required" : "Not required"}</strong></div>}
    </section>}
    {result?.draft && canReturn && task.status === "awaiting_customer_confirmation" && <section className="draft-card" aria-label="Return draft">
      <div><span className="eyebrow">Return draft · your confirmation required</span><strong>Item {result.draft.line_no} · {humanize(result.draft.reason)}</strong></div>
      <div className="evidence-row"><span>Condition</span><strong>{humanize(result.draft.condition)}</strong></div>
      <button className="primary" type="button" disabled={busy} onClick={() => onDraft(result.draft!, task.id)}>Review and submit</button>
    </section>}
    {result?.confirmed_return_id && <section className="draft-card submitted-card" aria-label="Confirmed return request">
      <div><span className="eyebrow">Customer confirmation recorded</span><strong>Your return request was submitted.</strong></div>
      <button className="secondary" type="button" disabled={busy} onClick={() => onOpenReturn(result.confirmed_return_id!)}>Track return status</button>
    </section>}
    <details className="trace-panel" aria-label="Agent execution details" data-testid="agent-execution-details">
      <summary className="trace-summary">
        <span><span className="eyebrow">Execution details</span><strong>{task.tool_calls} authorized tool calls</strong></span>
        <span className="trace-summary-meta">{source === "live_llm" ? <span className="source-badge live">Live model</span>
          : source === "deterministic_fallback" ? <span className="source-badge fallback">Deterministic fallback</span>
            : <span className="source-badge">Source unavailable</span>}<span className="trace-expand-label">Expand</span></span>
      </summary>
      <div className="trace-content">
      <ol className="agent-trace" data-testid="agent-trace">
        {task.trace.map(event => <li key={`${task.id}-${event.seq}`} data-testid={`agent-tool-${event.tool_name}`}>
          <span className="trace-marker" aria-hidden="true">{event.outcome === "succeeded" ? "✓" : event.outcome === "failed" ? "!" : "…"}</span>
          <div><strong>{humanize(event.tool_name)}</strong><span className="muted">{humanize(event.outcome)}</span></div>
          <time>{event.duration_ms} ms</time>
        </li>)}
        {!task.trace.length && <li className="muted">No persisted tool events for this task.</li>}
      </ol>
      <footer className="task-metadata">
        <span>Task <code>{task.id.slice(0, 8)}</code></span>
        {task.planner_metrics?.model && <span>Model <code>{task.planner_metrics.model}</code></span>}
        {task.planner_metrics?.routed_via && <span>Route <code>{task.planner_metrics.routed_via}</code></span>}
        {task.planner_metrics?.attempts !== undefined && <span>Planner attempts {task.planner_metrics.attempts}</span>}
        {task.planner_metrics?.latency_ms !== undefined && <span>Inference {task.planner_metrics.latency_ms} ms</span>}
        {task.planner_metrics?.total_tokens !== undefined && <span>Tokens {task.planner_metrics.total_tokens}</span>}
        {task.planner_metrics?.prompt_tokens !== undefined && <span>Input tokens {task.planner_metrics.prompt_tokens}</span>}
        {task.planner_metrics?.completion_tokens !== undefined && <span>Output tokens {task.planner_metrics.completion_tokens}</span>}
        {task.planner_metrics?.reasoning_tokens !== undefined && <span>Reasoning tokens {task.planner_metrics.reasoning_tokens}</span>}
        {task.planner_metrics?.json_valid !== undefined && <span>Structured plan {task.planner_metrics.json_valid ? "valid" : "invalid"}</span>}
        {task.retry_count !== undefined && <span>Recovery retries {task.retry_count}</span>}
        {duration !== null && <span>End-to-end {duration} ms</span>}
      </footer>
      {task.planner_metrics?.fallback_reason && <p className="fallback-note">Fallback reason: {humanize(task.planner_metrics.fallback_reason)}</p>}
      {source === "deterministic_fallback" && <p className="fallback-note" role="status" data-testid="planner-fallback">
        Live planning did not complete. The server used its deterministic plan and policy rules; no model-generated tool call was executed.
      </p>}
      </div>
    </details>
  </article>;
}

function AssistantPane({ orders, orderId, conversationId, canReturn, busy, onSend, tasks, historyReady, onDraft, onOpenReturn, onChooseOrder, onSelectOrder, onConversationChange }: {
  orders: Order[];
  orderId: string | undefined;
  conversationId: string | null;
  canReturn: boolean;
  busy: boolean;
  onSend: (message: string) => Promise<boolean>;
  tasks: AgentTaskReply[];
  historyReady: boolean;
  onDraft: (draft: Draft, taskId: string) => void;
  onOpenReturn: (id: string) => void;
  onChooseOrder: (id: string) => void;
  onSelectOrder: (id: string) => void;
  onConversationChange: (id: string | null) => void;
}) {
  const [message, setMessage] = useState("");
  const endOfThread = useRef<HTMLDivElement>(null);
  const grouped = new Map<string, AgentTaskReply[]>();
  for (const task of tasks) {
    const id = task.conversation_id ?? task.id;
    grouped.set(id, [...(grouped.get(id) ?? []), task]);
  }
  const conversations = Array.from(grouped.entries()).sort((a, b) =>
    new Date(a[1][a[1].length - 1]?.created_at ?? 0).getTime() - new Date(b[1][b[1].length - 1]?.created_at ?? 0).getTime()
  );
  const selectedTasks = conversationId ? grouped.get(conversationId) ?? [] : [];
  useEffect(() => { endOfThread.current?.scrollIntoView({ block: "nearest" }); }, [selectedTasks.length, conversationId]);
  return <section className="agent-workspace" aria-label="AI returns workspace">
    <header className="agent-welcome">
      <div><span className="eyebrow">Returns copilot</span><h2>How can I help with your order?</h2>
        <p>Ask a question or describe a return. I’ll check your order and policy, then show every authorized step.</p></div>
      <span className="agent-live-indicator"><i aria-hidden="true" /> {historyReady ? "Persisted task history" : "Connecting to task history"}</span>
    </header>
    <div className="agent-context-bar">
      <label htmlFor="agent-order-context">Order context (optional)</label>
      <select id="agent-order-context" value={orderId ?? ""} onChange={event => onSelectOrder(event.target.value)} disabled={busy}>
        <option value="">Let the assistant find it from your message</option>
        {orders.map(order => <option key={order.order_id} value={order.order_id}>{order.order_id} · {humanize(order.status)}</option>)}
      </select>
      <span className="muted">You can name an order in your message. If several match, I’ll ask you to choose from orders available to your account.</span>
    </div>
    <div className="conversation-shell">
      <aside className="conversation-history" aria-label="Saved conversations">
        <div className="history-heading"><span>History</span><button className="secondary compact" type="button" onClick={() => onConversationChange(null)} disabled={busy}>New chat</button></div>
        {conversations.length ? <ul>{[...conversations].reverse().map(([id, items]) => {
          const latest = items[items.length - 1];
          return <li key={id}><button type="button" aria-current={conversationId === id ? "true" : undefined}
            className={conversationId === id ? "conversation-selected" : ""} onClick={() => onConversationChange(id)} disabled={busy}>
            <strong>{latest.request_message?.slice(0, 56) || "Returns conversation"}</strong>
            <span>{latest.created_at ? dateLabel(latest.created_at) : "Saved"} · {items.length} task{items.length === 1 ? "" : "s"}</span>
          </button></li>;
        })}</ul> : <p className="muted history-empty">{historyReady ? "No conversations yet." : "Loading saved tasks…"}</p>}
      </aside>
      <div className="conversation-panel" aria-label="Conversation history" aria-live="polite">
        {selectedTasks.length ? selectedTasks.map(task => <AgentResult key={task.id} task={task} canReturn={canReturn} busy={busy} onDraft={onDraft} onOpenReturn={onOpenReturn} onChooseOrder={onChooseOrder} />)
          : <div className="conversation-empty"><span className="empty-orbit" aria-hidden="true">✦</span><h3>{conversationId ? "Task history unavailable" : "Your support thread starts here"}</h3>
            <p>{conversationId ? "The selected conversation has no readable task history for this account." : "Your requests and persisted task results will appear here after you send a message."}</p></div>}
        <div ref={endOfThread} />
        {busy && <div className="working-note" role="status"><span className="working-dot" /> Running the authorized agent task…</div>}
      </div>
    </div>
    <form className="composer" onSubmit={event => {
      event.preventDefault();
      const text = message.trim();
      if (text && !busy) void onSend(text).then(succeeded => { if (succeeded) setMessage(""); });
    }}>
      <label className="sr-only" htmlFor="support-message">Message</label>
      <textarea id="support-message" data-testid="support-message" placeholder="Tell us what happened or ask about a return…" value={message}
        onChange={event => setMessage(event.target.value)} maxLength={800} rows={3} required disabled={busy} />
      <div className="composer-foot"><span className="muted">The assistant can prepare a draft. You confirm before submission; flagged claims go to human review.</span>
        <button className="primary" type="submit" disabled={busy || !message.trim()}>{busy ? "Working…" : "Send message"}</button></div>
    </form>
  </section>;
}

function AgentControlCenter({ tasks, telemetry, telemetryError, busy, onRefresh }: {
  tasks: AgentTaskReply[];
  telemetry: AgentTelemetry | null;
  telemetryError: boolean;
  busy: boolean;
  onRefresh: () => void;
}) {
  const byStatus = telemetry?.tasks_by_status ?? {};
  const plannerSources = telemetry?.planner_sources ?? {};
  const totalTasks = Object.values(byStatus).reduce((sum, count) => sum + count, 0);
  return <section className="control-center" aria-label="Agent control center">
    <header className="agent-welcome compact-welcome"><div><span className="eyebrow">Operations · Tenant-scoped</span><h2>Agent Control Center</h2>
      <p>Operational telemetry from persisted agent tasks. Customer prompts and order identifiers are excluded from aggregate metrics.</p></div>
      <button className="secondary" type="button" onClick={onRefresh} disabled={busy}>Refresh telemetry</button>
    </header>
    {telemetryError && <p role="status" className="banner error">Tenant telemetry is unavailable to this role or service. Showing only your own saved tasks below.</p>}
    {telemetry ? <>
      <div className="metric-grid">
        {[
          ["Tasks", totalTasks], ["Running", byStatus.running ?? 0],
          ["Needs clarification", byStatus.awaiting_clarification ?? 0],
          ["Awaiting confirmation", byStatus.awaiting_customer_confirmation ?? 0],
          ["Failed", byStatus.failed ?? 0], ["Fallback tasks", plannerSources.deterministic_fallback ?? 0],
        ].map(([label, value]) =>
          <article className="metric-card" key={String(label)}><span>{label}</span><strong>{value}</strong></article>)}
      </div>
      <div className="control-grid">
        <article className="card"><header className="section-head"><h3>Planner routing</h3><Status value={telemetry.provider_observation.configured ? "configured" : "unavailable"} /></header>
          <p className="muted">{telemetry.provider_observation.meaning}</p>
          <div className="evidence-row"><span>Live inference tasks</span><strong>{plannerSources.live_llm ?? 0}</strong></div>
          <div className="evidence-row"><span>Deterministic fallback tasks</span><strong>{plannerSources.deterministic_fallback ?? 0}</strong></div>
          {telemetry.provider_observation.source && <div className="evidence-row"><span>Last observed source</span><strong>{humanize(telemetry.provider_observation.source)}</strong></div>}
          {telemetry.provider_observation.model && <div className="evidence-row"><span>Last observed model</span><strong className="reference">{telemetry.provider_observation.model}</strong></div>}
          {telemetry.provider_observation.observed_at && <p className="muted">Last persisted observation: {dateLabel(telemetry.provider_observation.observed_at)}</p>}
        </article>
        <article className="card"><h3>Execution performance</h3>
          <div className="evidence-row"><span>p50 task duration</span><strong>{telemetry.execution_latency.p50_ms === null ? "—" : String(telemetry.execution_latency.p50_ms) + " ms"}</strong></div>
          <div className="evidence-row"><span>p95 task duration</span><strong>{telemetry.execution_latency.p95_ms === null ? "—" : String(telemetry.execution_latency.p95_ms) + " ms"}</strong></div>
          <div className="evidence-row"><span>Latency samples</span><strong>{telemetry.execution_latency.samples}</strong></div>
          <p className="muted">{telemetry.execution_latency.measurement}</p>
          <div className="evidence-row"><span>Recovery attempts</span><strong>{telemetry.recovery.attempts}</strong></div>
          <div className="evidence-row"><span>Recovered tasks</span><strong>{telemetry.recovery.recovered_tasks}</strong></div>
        </article>
      </div>
      <article className="card tool-telemetry"><h3>Persisted tool outcomes</h3>
        {telemetry.recent_tasks.length ? <div className="recent-task-grid">{telemetry.recent_tasks.map(task => <article className="recent-task" key={task.id}>
          <header><Status value={task.status} /><span className="muted">{task.tool_calls} tools · {task.retry_count} retries</span></header>
          <div className="evidence-row"><span>Task</span><code>{task.id.slice(0, 8)}</code></div>
          <div className="evidence-row"><span>Result</span><strong>{task.result_kind ? humanize(task.result_kind) : "—"}</strong></div>
          <div className="evidence-row"><span>Planner</span><strong>{task.planner_metrics?.execution_source ? humanize(task.planner_metrics.execution_source) : "Unknown"}</strong></div>
          {task.planner_metrics?.model && <div className="evidence-row"><span>Model</span><strong className="reference">{task.planner_metrics.model}</strong></div>}
          {task.planner_metrics?.total_tokens !== undefined && <div className="evidence-row"><span>Tokens</span><strong>{task.planner_metrics.total_tokens}</strong></div>}
          {task.planner_metrics?.latency_ms !== undefined && <div className="evidence-row"><span>Inference</span><strong>{task.planner_metrics.latency_ms} ms</strong></div>}
          <ol className="agent-trace">{task.trace.map(event => <li key={task.id + "-" + event.seq}>
            <span className="trace-marker" aria-hidden="true">{event.outcome === "succeeded" ? "✓" : event.outcome === "failed" ? "!" : "…"}</span>
            <div><strong>{humanize(event.tool_name)}</strong><span className="muted">{humanize(event.outcome)}</span></div>
            <time>{event.duration_ms} ms</time>
          </li>)}</ol>
        </article>)}</div> : <p className="muted">No persisted tool events in this response.</p>}
      </article>
    </> : <div className="card"><h3>Live tenant telemetry unavailable</h3><p className="muted">This dashboard only shows metrics returned by the authorized backend endpoint. It will not substitute benchmark results or fabricate provider status.</p></div>}
    <article className="card own-tasks"><h3>My recent tasks</h3>
      {tasks.length ? <ul className="task-list">{tasks.slice(0, 8).map(task => <li key={task.id}><div><Status value={task.status} /><strong>{task.result?.message ?? (task.result ? "Task " + task.result.kind : "Task currently running")}</strong></div>
        <span className="muted">{task.tool_calls} tools · {task.planner_metrics?.execution_source ? humanize(task.planner_metrics.execution_source) : "source unknown"}</span>
      </li>)}</ul> : <p className="muted">No task history for this account.</p>}
    </article>
  </section>;
}

function Workspace({ session, onSignOut }: { session: Session; onSignOut: () => void }) {
  const homeView: View = session.role === "customer" || session.role === "agent" ? "assistant"
    : session.role === "viewer" ? "agent" : "returns";
  const [view, setView] = useState<View>(homeView);
  const [orders, setOrders] = useState<Order[]>([]);
  const [order, setOrder] = useState<OrderDetail | null>(null);
  const [returns, setReturns] = useState<ReturnCase[]>([]);
  const [details, setDetails] = useState<CaseDetails | null>(null);
  const [moreOrders, setMoreOrders] = useState(false);
  const [moreReturns, setMoreReturns] = useState(false);
  const [draft, setDraft] = useState<Draft | null>(null);
  const [tasks, setTasks] = useState<AgentTaskReply[]>([]);
  const [activeConversationId, setActiveConversationId] = useState<string | null>(null);
  const conversationInitialized = useRef(false);
  const [agentDraftTaskId, setAgentDraftTaskId] = useState<string | null>(null);
  const [historyReady, setHistoryReady] = useState(false);
  const [telemetry, setTelemetry] = useState<AgentTelemetry | null>(null);
  const [telemetryError, setTelemetryError] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const running = useRef(false);
  const mobileDetail = useRef<HTMLDivElement>(null);
  const requestKeys = useRef(new Map<string, string>());
  const canReturn = session.role === "customer" || session.role === "agent";

  async function run(operation: () => Promise<void>): Promise<boolean> {
    if (running.current) return false;
    running.current = true;
    setBusy(true);
    setError("");
    setNotice("");
    let succeeded = true;
    try {
      await operation();
    } catch (error) {
      succeeded = false;
      if (error instanceof ApiError && error.status === 401) {
        onSignOut();
      } else {
        setError(errorMessage(error));
      }
    } finally {
      setBusy(false);
      running.current = false;
    }
    return succeeded;
  }

  function keyFor(action: string) {
    const existing = requestKeys.current.get(action);
    if (existing) return existing;
    // getRandomValues works for localhost development and TLS deployments.
    const key = Array.from(crypto.getRandomValues(new Uint8Array(16)), byte =>
      byte.toString(16).padStart(2, "0")
    ).join("");
    requestKeys.current.set(action, key);
    return key;
  }

  async function listOrders(after?: string) {
    const next = await request<Order[]>(pagePath("/orders", after), session.token);
    setOrders(current => after ? [...current, ...next] : next);
    setMoreOrders(next.length === PAGE_SIZE);
  }

  async function listReturns(after?: string) {
    const next = await request<ReturnCase[]>(pagePath("/returns", after), session.token);
    setReturns(current => after ? [...current, ...next] : next);
    setMoreReturns(next.length === PAGE_SIZE);
  }

  async function listAgentTasks(after?: string) {
    const params = new URLSearchParams({ limit: String(PAGE_SIZE) });
    if (after) params.set("after", after);
    const next = await request<AgentTaskReply[]>(`/agent/tasks?${params}`, session.token);
    setTasks(current => {
      const merged = after ? [...current, ...next] : next;
      return merged.sort((a, b) => new Date(a.created_at ?? 0).getTime() - new Date(b.created_at ?? 0).getTime());
    });
    if (!conversationInitialized.current) {
      setActiveConversationId(next[0] ? (next[0].conversation_id ?? next[0].id) : null);
      conversationInitialized.current = true;
    }
    setHistoryReady(true);
  }

  async function refreshTelemetry() {
    if (session.role === "customer") return;
    try {
      const current = await request<AgentTelemetry>("/agent/telemetry", session.token);
      setTelemetry(current);
      setTelemetryError(false);
    } catch (error) {
      if (error instanceof ApiError && error.status === 401) throw error;
      setTelemetry(null);
      setTelemetryError(true);
    }
  }

  async function showOrder(id: string, proposed?: Draft, taskId?: string) {
    const next = await request<OrderDetail>(`/orders/${encodeURIComponent(id)}`, session.token);
    setOrder(next);
    setDraft(proposed ?? null);
    setAgentDraftTaskId(proposed ? taskId ?? null : null);
    setView("orders");
    window.requestAnimationFrame(scrollToDetail);
  }

  async function selectOrderContext(id: string) {
    if (!id) { setOrder(null); return; }
    const next = await request<OrderDetail>(`/orders/${encodeURIComponent(id)}`, session.token);
    setOrder(next);
  }

  async function selectConversation(id: string | null) {
    setActiveConversationId(id);
    const lastTask = id ? tasks.filter(task => (task.conversation_id ?? task.id) === id).at(-1) : undefined;
    const orderId = lastTask?.order_id ?? lastTask?.result?.draft?.order_id ?? lastTask?.result?.order?.order_id ?? "";
    await selectOrderContext(orderId);
  }

  async function showReturn(id: string, background = false) {
    const path = `/returns/${encodeURIComponent(id)}`;
    const [info, refund, audit] = await Promise.all([
      request<ReturnCase>(path, session.token),
      request<Refund>(`${path}/refund`, session.token).catch(error => {
        if (error instanceof ApiError && error.status === 404) return null;
        throw error;
      }),
      request<AuditEvent[]>(`${path}/audit`, session.token).catch(error => {
        if (error instanceof ApiError && error.status === 403 && session.role === "customer") return null;
        throw error;
      }),
    ]);
    setDetails(current => !background || current?.info.id === id ? { info, refund, audit } : current);
    if (!background) window.requestAnimationFrame(scrollToDetail);
    setReturns(current => {
      if (current.some(item => item.id === id)) {
        return current.map(item => item.id === id ? info : item);
      }
      return current;
    });
  }

  const activeReturnId = view === "returns" ? details?.info.id : undefined;
  useEffect(() => {
    if (!activeReturnId) return;
    const id = activeReturnId;
    const path = `/returns/${encodeURIComponent(id)}/live`;
    type Signal = { revision: string };
    const fetchCapability = () => request<{ url: string; query: SealedLiveQuery<Signal> }>(path, session.token);
    let stopped = false;
    let cleanup: (() => void) | undefined;
    void fetchCapability().then(({ url, query }) => {
      if (stopped) return;
      const client = createRealtimeClient({ url });
      const subscription = client.subscribe(query);
      let lastRevision: string | undefined;
      subscription.onChange(snapshot => {
        if (stopped || snapshot.status !== "live") return;
        const revision = snapshot.data?.[0]?.revision ?? "";
        if (revision === lastRevision) return;
        lastRevision = revision;
        void showReturn(id, true).catch(() => {});
      });
      const renewal = window.setInterval(() => {
        void fetchCapability().then(next => {
          if (!stopped) return subscription.renew(next.query);
        }).catch(() => cleanup?.());
      }, 40_000);
      cleanup = () => {
        window.clearInterval(renewal);
        subscription.unsubscribe();
        client.close();
      };
    }).catch(() => {});
    return () => { stopped = true; cleanup?.(); };
  }, [activeReturnId, session.token]);

  function scrollToDetail() {
    if (window.matchMedia("(max-width: 1000px)").matches) {
      mobileDetail.current?.scrollIntoView({ block: "start" });
    }
  }

  async function navigate(next: View) {
    setView(next);
    if (next === "orders") await listOrders();
    if (next === "returns") await listReturns();
  }

  async function submitReturn() {
    if (!draft || !canReturn) return;
    const body = { ...draft, ...(agentDraftTaskId ? { agent_task_id: agentDraftTaskId } : {}) };
    const caseInfo = await request<ReturnCase>("/returns", session.token, body,
      keyFor(`return:${JSON.stringify(body)}`));
    setDraft(null);
    setAgentDraftTaskId(null);
    setView("returns");
    setDetails({ info: caseInfo, refund: null, audit: null });
    setNotice("Return request recorded.");
    await Promise.all([showReturn(caseInfo.id), listReturns(), listAgentTasks()]);
  }

  async function saveReview(decision: "approve" | "reject", note: string) {
    if (!details) return;
    const { id } = details.info;
    await request(`/returns/${id}/approval`, session.token, { decision, note });
    setNotice("Review decision recorded.");
    await Promise.all([showReturn(id), refreshTelemetry()]);
  }

  async function openReturnStatus(id: string) {
    setView("returns");
    await Promise.all([showReturn(id), listReturns()]);
  }

  async function queueRefund() {
    if (!details) return;
    const { id } = details.info;
    await request(`/returns/${id}/refund`, session.token, {}, keyFor(`refund:${id}`));
    setNotice("Refund queued.");
    await Promise.all([showReturn(id), refreshTelemetry()]);
  }

  async function sendMessage(message: string, selectedOrderId?: string) {
    const requestOrderId = selectedOrderId ?? order?.order_id;
    const action = "agent:" + (activeConversationId ?? "") + ":" + (requestOrderId ?? "") + ":" + message;
    const result = await request<AgentTaskReply>("/agent/tasks", session.token, {
      message,
      ...(requestOrderId ? { order_id: requestOrderId } : {}),
      ...(activeConversationId ? { conversation_id: activeConversationId } : {}),
      idempotency_key: keyFor(action),
    });
    requestKeys.current.delete(action);
    setTasks(current => [...current.filter(task => task.id !== result.id), result]
      .sort((a, b) => new Date(a.created_at ?? 0).getTime() - new Date(b.created_at ?? 0).getTime()));
    if (result.conversation_id) {
      setActiveConversationId(result.conversation_id);
      conversationInitialized.current = true;
    }
    if (selectedOrderId) await selectOrderContext(selectedOrderId);
    if (session.role !== "customer") await refreshTelemetry();
  }

  async function chooseConversationOrder(orderId: string) {
    await sendMessage(`I mean order ${orderId}.`, orderId);
  }

  useEffect(() => {
    void run(async () => {
      const outcomes = await Promise.allSettled([
        listOrders(),
        listAgentTasks(),
        homeView === "returns" ? listReturns() : Promise.resolve(),
        session.role === "customer" ? Promise.resolve() : refreshTelemetry(),
      ]);
      const taskFailure = outcomes[1];
      if (taskFailure.status === "rejected") {
        setHistoryReady(false);
        setError(`Agent task history is unavailable: ${errorMessage(taskFailure.reason)}`);
      }
    });
  }, []); // Session change remounts this workspace.

  return <div className="workspace">
    <aside className="sidebar">
      <Brand />
      <nav aria-label="Workspace navigation">
        {([{ id: "orders", name: "Orders", icon: "□" }, { id: "returns", name: "Returns", icon: "↶" },
          ...((session.role === "customer" || session.role === "agent") ? [{ id: "assistant" as const, name: "Agent workspace", icon: "✧" }] : []),
          ...(session.role === "customer" ? [] : [{ id: "agent" as const, name: "Agent Control Center", icon: "⌁" }])] as const).map(item =>
          <button key={item.id} type="button" className={view === item.id ? "nav-active" : ""}
            aria-current={view === item.id ? "page" : undefined} disabled={busy}
            onClick={() => void run(async () => {
              if (item.id === "agent") { await listAgentTasks(); await refreshTelemetry(); setView("agent"); }
              else await navigate(item.id);
            })}>
            <span aria-hidden="true">{item.icon}</span>{item.name}
          </button>)}
      </nav>
      <div className="account">
        <div><strong>{session.username}</strong><span>{session.tenant} · {humanize(session.role)}</span></div>
        <button className="secondary compact" type="button" onClick={onSignOut}>Sign out</button>
      </div>
    </aside>
    <main className="main-content" aria-busy={busy}>
      <header className="page-head">
        <h1>{view === "orders" ? (session.role === "customer" ? "Your orders" : "Orders")
          : view === "returns" ? (session.role === "approver" ? "Approval dashboard" : "Returns")
            : view === "assistant" ? "Returns agent workspace" : "Agent Control Center"}</h1>
        {view === "orders" && <form className="lookup" onSubmit={event => {
          event.preventDefault();
          const id = String(new FormData(event.currentTarget).get("order-id")).trim();
          if (id) void run(() => showOrder(id));
        }}>
          <input name="order-id" aria-label="Order ID" placeholder="Enter an order ID" required maxLength={128} />
          <button className="secondary" disabled={busy}>Find order</button>
        </form>}
        {view === "returns" && <button className="secondary" type="button" disabled={busy} onClick={() => void run(() => listReturns())}>Refresh returns</button>}
      </header>
      {error && <p className="banner error" role="alert">{error}</p>}
      {notice && <p className="banner success" role="status">{notice}</p>}
      {view === "orders" && <div className="split">
        <section className="card list" aria-label="Order history">
          <h2>Order history</h2>
          {orders.length ? <ul className="select-list">{orders.map(item => <li key={item.order_id}>
            <button type="button" aria-label={item.order_id} aria-pressed={order?.order_id === item.order_id}
              disabled={busy} data-testid={`order-${item.order_id}`} onClick={() => void run(() => showOrder(item.order_id))}>
              <span><strong className="reference">{item.order_id}</strong><span className="muted">{dateLabel(item.purchased_at)}</span></span>
              <Status value={item.status} />
            </button>
          </li>)}</ul> : <p className="muted">{busy ? "Loading orders…" : "No orders are available."}</p>}
          {moreOrders && <button className="secondary" type="button" disabled={busy}
            onClick={() => void run(() => listOrders(orders.at(-1)?.order_id))}>More orders</button>}
        </section>
        {order && <div ref={mobileDetail}><OrderPane order={order} draft={draft} onDraft={proposed => {
          setDraft(proposed);
          setAgentDraftTaskId(null);
        }}
          onReturn={() => void run(submitReturn)} canReturn={canReturn} disabled={busy} /></div>}
      </div>}
      {view === "returns" && <div className="split">
        <section className="card list" aria-label="Return requests">
          <h2>Return requests</h2>
          {returns.length ? <ul className="select-list">{returns.map(item => <li key={item.id}>
            <button type="button" aria-label={item.id} aria-pressed={details?.info.id === item.id}
              disabled={busy} data-testid={`return-${item.id}`} onClick={() => void run(() => showReturn(item.id))}>
              <span><strong className="reference">{item.order_id} · Item {item.line_no}</strong><span className="muted">{dateLabel(item.requested_on)}</span></span>
              <Status value={item.status} />
            </button>
          </li>)}</ul> : <p className="muted">{busy ? "Loading returns…" : "No return requests are available."}</p>}
          {moreReturns && <button className="secondary" type="button" disabled={busy}
            onClick={() => void run(() => listReturns(returns.at(-1)?.id))}>More returns</button>}
        </section>
        {details && <div ref={mobileDetail}><ReturnPane key={details.info.id} details={details} role={session.role} busy={busy}
          onReview={(decision, note) => void run(() => saveReview(decision, note))}
          onRefund={() => void run(queueRefund)} onRefresh={() => void run(() => showReturn(details.info.id))} /></div>}
      </div>}
      {view === "assistant" && <AssistantPane orders={orders} orderId={order?.order_id} conversationId={activeConversationId}
        onConversationChange={id => void run(() => selectConversation(id))} canReturn={canReturn} busy={busy}
        onSend={message => run(() => sendMessage(message))} tasks={tasks} historyReady={historyReady}
        onOpenReturn={id => void run(() => openReturnStatus(id))}
        onChooseOrder={id => void run(() => chooseConversationOrder(id))}
        onSelectOrder={id => void run(() => selectOrderContext(id))}
        onDraft={(proposed, taskId) => void run(() => showOrder(proposed.order_id, proposed, taskId))} />}
      {view === "agent" && <AgentControlCenter tasks={tasks} telemetry={telemetry} telemetryError={telemetryError} busy={busy}
        onRefresh={() => void run(async () => { await listAgentTasks(); await refreshTelemetry(); })} />}
    </main>
  </div>;
}

function pagePath(route: string, after?: string) {
  const params = new URLSearchParams({ limit: String(PAGE_SIZE) });
  if (after) params.set("after", after);
  return `${route}?${params}`;
}

export default function Home() {
  const [session, setSession] = useState<Session | null>(null);
  useEffect(() => {
    if (!session) return;
    const timer = window.setTimeout(() => setSession(null), session.expiresAt - Date.now());
    return () => window.clearTimeout(timer);
  }, [session]);
  return session
    ? <Workspace key={session.token} session={session} onSignOut={() => setSession(null)} />
    : <SignIn onSignIn={setSession} />;
}
