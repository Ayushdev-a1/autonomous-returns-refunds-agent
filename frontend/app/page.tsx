"use client";

import { createRealtimeClient, type SealedLiveQuery } from "@neon/realtime/client";
import { type FormEvent, useEffect, useRef, useState } from "react";
import {
  ApiError, type AgentTaskReply, type AssistantReply, type AuditEvent, type Condition, type Draft, type Identity,
  type Order, type OrderDetail, type Reason, type Refund, type ReturnCase, dateLabel, humanize,
  money, request,
} from "./api-client";

type Session = Identity & { token: string; expiresAt: number };
type View = "orders" | "returns" | "assistant";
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
      <div><dt>Refund amount</dt><dd>{money(info.refund_amount)}</dd></div>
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
    {refund ? <p className="refund"><Status value={refund.status} testId="refund-status" /><strong>{money(refund.amount)}</strong></p>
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

function AssistantPane({ orderId, canReturn, busy, onSend, reply, onDraft }: {
  orderId: string | undefined;
  canReturn: boolean;
  busy: boolean;
  onSend: (message: string) => void;
  reply: AssistantReply | null;
  onDraft: (draft: Draft) => void;
}) {
  const [message, setMessage] = useState("");
  return <section className="card detail assistant" aria-label="AI support">
    <h2>Return support</h2>
    <p className="muted">Ask about return policy or get help preparing a request.</p>
    {orderId && <p className="reference">Order context: {orderId}</p>}
    <form className="vertical-form" onSubmit={event => { event.preventDefault(); onSend(message.trim()); }}>
      <label>Message<textarea value={message} onChange={event => setMessage(event.target.value)} maxLength={800} rows={4} required /></label>
      <button className="primary" disabled={busy || !message.trim()}>Send message</button>
    </form>
    {reply && <div className="inset answer" aria-live="polite">
      <p>{reply.message}</p>
      {reply.plannerMetrics?.execution_source === "deterministic_fallback" &&
        <p role="status" data-testid="planner-fallback" className="muted">
          The live planner was unavailable. Deterministic workflow rules prepared this response.
        </p>}
      {reply.trace && <><h3>Agent steps</h3><ol className="timeline" data-testid="agent-trace">
        {reply.trace.map(event => <li key={`${reply.taskId}-${event.seq}`} data-testid={`agent-tool-${event.tool_name}`}>
          <strong>{humanize(event.tool_name)}</strong>
          <span className="muted">{event.outcome} · {event.duration_ms} ms</span>
        </li>)}
      </ol></>}
      {reply.draft && canReturn && <button className="secondary" type="button" onClick={() => onDraft(reply.draft!)} disabled={busy}>Review return draft</button>}
    </div>}
  </section>;
}

function Workspace({ session, onSignOut }: { session: Session; onSignOut: () => void }) {
  const [view, setView] = useState<View>("orders");
  const [orders, setOrders] = useState<Order[]>([]);
  const [order, setOrder] = useState<OrderDetail | null>(null);
  const [returns, setReturns] = useState<ReturnCase[]>([]);
  const [details, setDetails] = useState<CaseDetails | null>(null);
  const [moreOrders, setMoreOrders] = useState(false);
  const [moreReturns, setMoreReturns] = useState(false);
  const [draft, setDraft] = useState<Draft | null>(null);
  const [reply, setReply] = useState<AssistantReply | null>(null);
  const [agentEnabled, setAgentEnabled] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const running = useRef(false);
  const mobileDetail = useRef<HTMLDivElement>(null);
  const requestKeys = useRef(new Map<string, string>());
  const canReturn = session.role === "customer" || session.role === "agent";

  useEffect(() => {
    void request<{ agent: boolean }>("/auth/providers")
      .then(providers => setAgentEnabled(providers.agent))
      .catch(() => setAgentEnabled(false));
  }, []);

  async function run(operation: () => Promise<void>) {
    if (running.current) return;
    running.current = true;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await operation();
    } catch (error) {
      if (error instanceof ApiError && error.status === 401) {
        onSignOut();
      } else {
        setError(errorMessage(error));
      }
    } finally {
      setBusy(false);
      running.current = false;
    }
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

  async function showOrder(id: string, proposed?: Draft) {
    const next = await request<OrderDetail>(`/orders/${encodeURIComponent(id)}`, session.token);
    setOrder(next);
    setDraft(proposed ?? null);
    setView("orders");
    window.requestAnimationFrame(scrollToDetail);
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
    const caseInfo = await request<ReturnCase>("/returns", session.token, draft,
      keyFor(`return:${JSON.stringify(draft)}`));
    setDraft(null);
    setView("returns");
    setDetails({ info: caseInfo, refund: null, audit: null });
    setNotice("Return request recorded.");
    await Promise.all([showReturn(caseInfo.id), listReturns()]);
  }

  async function saveReview(decision: "approve" | "reject", note: string) {
    if (!details) return;
    const { id } = details.info;
    await request(`/returns/${id}/approval`, session.token, { decision, note });
    setNotice("Review decision recorded.");
    await showReturn(id);
  }

  async function queueRefund() {
    if (!details) return;
    const { id } = details.info;
    await request(`/returns/${id}/refund`, session.token, {}, keyFor(`refund:${id}`));
    setNotice("Refund queued.");
    await showReturn(id);
  }

  async function sendMessage(message: string) {
    if (agentEnabled) {
      const result = await request<AgentTaskReply>("/agent/tasks", session.token, {
        message,
        order_id: order?.order_id,
        idempotency_key: keyFor(`agent:${order?.order_id ?? ""}:${message}`),
      });
      const observation = result.result;
      setReply({
        intent: observation.kind,
        message: observation.message ?? (observation.order
          ? `Order status is ${observation.order.status}.`
          : observation.kind === "policy"
            ? `Returns must be requested within ${observation.policy?.return_window_days ?? 30} days of purchase.`
            : "Please provide more details so I can continue."),
        draft: observation.draft,
        taskId: result.id,
        trace: result.trace,
        plannerMetrics: result.planner_metrics,
      });
    } else {
      setReply(await request<AssistantReply>("/assistant", session.token, {
        message, order_id: order?.order_id,
      }));
    }
  }

  useEffect(() => { void run(listOrders); }, []); // Session change remounts this workspace.

  return <div className="workspace">
    <aside className="sidebar">
      <Brand />
      <nav aria-label="Workspace navigation">
        {([{ id: "orders", name: "Orders", icon: "□" }, { id: "returns", name: "Returns", icon: "↶" },
          { id: "assistant", name: "Support", icon: "✧" }] as const).map(item =>
          <button key={item.id} type="button" className={view === item.id ? "nav-active" : ""}
            aria-current={view === item.id ? "page" : undefined} disabled={busy}
            onClick={() => void run(() => navigate(item.id))}>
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
          : view === "returns" ? (session.role === "approver" ? "Approval dashboard" : "Returns") : "Support"}</h1>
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
        {order && <div ref={mobileDetail}><OrderPane order={order} draft={draft} onDraft={setDraft}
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
      {view === "assistant" && <AssistantPane orderId={order?.order_id} canReturn={canReturn} busy={busy}
        onSend={message => void run(() => sendMessage(message))} reply={reply}
        onDraft={proposed => void run(() => showOrder(proposed.order_id, proposed))} />}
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
