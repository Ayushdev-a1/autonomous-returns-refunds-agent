"""Order reads shared between the API and the assistant."""

from backend.app.auth import Session
from backend.app.workflows import WorkflowError


def list_orders(session: Session, limit: int, after: str):
    return session.conn.execute(
        """SELECT o.order_id, o.customer_id, o.status, o.purchased_at, o.delivered_at
           FROM olist.orders o JOIN olist.customers c USING (tenant_id, customer_id)
           WHERE o.tenant_id=%s AND (%s::text IS NULL OR c.customer_unique_id=%s)
             AND o.order_id > %s ORDER BY o.order_id LIMIT %s""",
        (session.tenant, session.customer_id, session.customer_id, after, limit),
    ).fetchall()


def find_order(session: Session, order_id: str):
    row = session.conn.execute(
        """SELECT o.*, c.customer_unique_id, c.city, c.state
           FROM olist.orders o JOIN olist.customers c USING (tenant_id, customer_id)
           WHERE o.tenant_id=%s AND o.order_id=%s
             AND (%s::text IS NULL OR c.customer_unique_id=%s)""",
        (session.tenant, order_id, session.customer_id, session.customer_id),
    ).fetchone()
    if row is None:
        raise WorkflowError(404, "order_not_found")
    return row


def order_detail(session: Session, order_id: str):
    order = find_order(session, order_id)
    args = (session.tenant, order_id)
    order["items"] = session.conn.execute(
        """SELECT i.line_no, i.product_id, p.category, i.seller_id, i.price, i.freight
           FROM olist.order_items i JOIN olist.products p USING (tenant_id, product_id)
           WHERE i.tenant_id=%s AND i.order_id=%s ORDER BY i.line_no""",
        args,
    ).fetchall()
    order["payments"] = session.conn.execute(
        """SELECT sequence_no, method, installments, amount FROM olist.payments
           WHERE tenant_id=%s AND order_id=%s ORDER BY sequence_no""",
        args,
    ).fetchall()
    return order
