"""Order reads shared between the API and the assistant."""

from psycopg import sql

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


def customer_order_choices(session: Session, limit: int = 6):
    """Return a small, tenant/customer-scoped set for natural-language clarification."""
    if not session.customer_id:
        return []
    return session.conn.execute(
        """SELECT o.order_id,o.status,o.purchased_at,o.delivered_at
           FROM olist.orders o JOIN olist.customers c USING (tenant_id,customer_id)
           WHERE o.tenant_id=%s AND c.customer_unique_id=%s
           ORDER BY o.purchased_at DESC NULLS LAST,o.order_id DESC LIMIT %s""",
        (session.tenant, session.customer_id, min(max(limit, 1), 6)),
    ).fetchall()


def _find_owned_order(session: Session, order_id: str, projection: sql.SQL):
    row = session.conn.execute(
        sql.SQL(
            """SELECT {} FROM olist.orders o JOIN olist.customers c USING (tenant_id, customer_id)
               WHERE o.tenant_id=%s AND o.order_id=%s
                 AND (%s::text IS NULL OR c.customer_unique_id=%s)"""
        ).format(projection),
        (session.tenant, order_id, session.customer_id, session.customer_id),
    ).fetchone()
    if row is None:
        raise WorkflowError(404, "order_not_found")
    return row


def find_order(session: Session, order_id: str):
    return _find_owned_order(
        session, order_id, sql.SQL("o.*, c.customer_unique_id, c.city, c.state")
    )


def order_summary(session: Session, order_id: str):
    order = _find_owned_order(session, order_id, sql.SQL("o.order_id, o.status"))
    order["items"] = session.conn.execute(
        """SELECT i.line_no, p.category FROM olist.order_items i
           JOIN olist.products p USING (tenant_id, product_id)
           WHERE i.tenant_id=%s AND i.order_id=%s ORDER BY i.line_no""",
        (session.tenant, order_id),
    ).fetchall()
    return order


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
