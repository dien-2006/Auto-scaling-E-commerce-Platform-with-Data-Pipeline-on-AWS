"""Business history in the caller's transaction. No commit, DDL or backfill.

Audit fields are explicitly allowlisted: never store credentials, OTPs, tokens,
contact details, addresses or raw request/provider payloads.
"""

from decimal import Decimal

from sqlalchemy import insert

from app.models.extensions import (
    audit_log_changes,
    audit_logs,
    inventory_movements,
    product_price_history,
    shop_approval_history,
    shop_order_status_history,
)

AUDIT_FIELDS = {
    "products": {"shop_id", "category_id", "sku", "product_name", "price", "is_active"},
    "inventory": {"quantity"},
    "orders": {"total_amount", "discount_amount", "shipping_fee", "payment_method"},
    "shop_orders": {"order_status"},
    "shops": {"shop_status"},
    "users": {"user_status"},
}


def audit(session, actor, table, record_id, action, before=None, after=None):
    if action not in {"INSERT", "UPDATE", "DELETE"}:
        raise ValueError("Unsupported audit action")
    before, after = before or {}, after or {}
    changes = [
        (name, before.get(name), after.get(name))
        for name in sorted(AUDIT_FIELDS[table])
        if before.get(name) != after.get(name)
    ]
    if not changes:
        return
    audit_id = session.execute(
        insert(audit_logs)
        .values(actor_user_id=actor, action=action, table_name=table, record_id=record_id)
        .returning(audit_logs.c.audit_id)
    ).scalar_one()
    session.execute(
        insert(audit_log_changes),
        [
            {
                "audit_id": audit_id,
                "column_name": name,
                "old_value": str(old) if isinstance(old, Decimal) else old,
                "new_value": str(new) if isinstance(new, Decimal) else new,
            }
            for name, old, new in changes
        ],
    )


def stock_history(session, actor, product_id, before, after, kind, order_id=None):
    if before == after:
        return
    session.execute(
        insert(inventory_movements).values(
            product_id=product_id,
            movement_type=kind,
            quantity_change=after - before,
            quantity_before=before,
            quantity_after=after,
            order_id=order_id,
            created_by=actor,
        )
    )
    audit(
        session, actor, "inventory", product_id, "UPDATE",
        {"quantity": before}, {"quantity": after},
    )


def price_history(session, actor, product_id, before, after):
    if before != after:
        session.execute(
            insert(product_price_history).values(
                product_id=product_id, old_price=before, new_price=after, changed_by=actor
            )
        )


def order_status_history(session, actor, row, before):
    if before == row.order_status:
        return
    session.execute(
        insert(shop_order_status_history).values(
            shop_order_id=row.shop_order_id, old_status=before,
            new_status=row.order_status, changed_by=actor,
        )
    )
    audit(
        session, actor, "shop_orders", row.shop_order_id,
        "INSERT" if before is None else "UPDATE",
        {"order_status": before}, {"order_status": row.order_status},
    )


def approval_history(session, actor, shop_id, before, after):
    session.execute(
        insert(shop_approval_history).values(
            shop_id=shop_id, admin_user_id=actor, old_status=before, new_status=after
        )
    )
    audit(
        session, actor, "shops", shop_id, "UPDATE",
        {"shop_status": before}, {"shop_status": after},
    )
