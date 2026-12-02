"""Read-only coupon previews on the disposable test DB; no RDS credentials."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import event, select
from test_checkout_postgres import client_for, csrf
from test_checkout_postgres import checkout_db as checkout_db  # noqa: F401
from test_checkout_postgres import world as world  # noqa: F401
from test_shopping_postgres import count_used, coupon

from app.models.extensions import coupon_usages


def preview(client, code, **selection):
    return client.post("/api/v1/coupons/conditions", headers=csrf(client),
                       json={"code": code, **selection})


def test_minimum_is_visible_below_threshold_without_using_coupon(world):
    cfg, db, r = world
    row = coupon(db, shop_id=r["shops"][0], min_order_amount=Decimal("15.00"))
    statements = []

    def record(conn, cursor, statement, parameters, context, executemany):
        statements.append(statement)

    with client_for(cfg, r["buyers"][0]) as client:
        headers = csrf(client)
        engine = client.app.state.database.engine
        event.listen(engine, "before_cursor_execute", record)
        try:
            response = client.post("/api/v1/coupons/conditions", headers=headers,
                                   json={"code": row["code"]})
        finally:
            event.remove(engine, "before_cursor_execute", record)
        assert response.status_code == 200, response.text
        data = response.json()
        assert data["min_order_amount"] == "15.00"
        assert data["eligible_subtotal"] == "12.34"  # Other shop's 5.67 doesn't count.
        assert data["amount_missing"] == "2.66" and data["can_apply"] is False
        assert data["shop_id"] == str(r["shops"][0])
        assert response.headers["cache-control"] == "no-store"
        assert not any(s.lstrip().upper().startswith(("INSERT", "UPDATE", "DELETE"))
                       for s in statements)
        quote = client.post("/api/v1/coupons/quote", headers=headers,
                            json={"code": row["code"]})
        assert quote.status_code == 409 and quote.json()["error"]["code"] == "COUPON_MINIMUM"
    assert count_used(db, row["coupon_id"]) == 0
    with db.sessions() as session:
        assert session.scalar(select(coupon_usages.c.usage_id).where(
            coupon_usages.c.coupon_id == row["coupon_id"])) is None


def test_preview_respects_selected_cart_and_buy_now(world):
    cfg, db, r = world
    row = coupon(db, min_order_amount=Decimal("15.00"))
    with client_for(cfg, r["buyers"][0]) as client:
        whole = preview(client, row["code"]).json()
        assert whole["eligible_subtotal"] == "18.01" and whole["can_apply"] is True
        assert whole["amount_missing"] == "0.00" and whole["shop_id"] is None
        selected = preview(client, row["code"],
                           selected_product_ids=[str(r["products"][0])]).json()
        assert selected["eligible_subtotal"] == "12.34"
        assert selected["amount_missing"] == "2.66" and selected["can_apply"] is False
        direct = preview(client, row["code"], direct_item={
            "product_id": str(r["products"][0]), "quantity": 2,
            "expected_unit_price": "12.34",
        }).json()
        assert direct["eligible_subtotal"] == "24.68" and direct["can_apply"] is True
    assert count_used(db, row["coupon_id"]) == 0


def test_shop_coupon_with_zero_minimum_still_requires_matching_items(world):
    cfg, db, r = world
    row = coupon(db, shop_id=r["shops"][1], min_order_amount=Decimal("0.00"))
    with client_for(cfg, r["buyers"][0]) as client:
        response = preview(client, row["code"],
                           selected_product_ids=[str(r["products"][0])])
        assert response.status_code == 200
        assert response.json()["eligible_subtotal"] == "0.00"
        assert response.json()["can_apply"] is False


@pytest.mark.parametrize("changes", [
    {"is_active": False}, {"used_count": 10},
    {"expires_at": datetime.now(UTC) - timedelta(hours=1)},
])
def test_unavailable_coupon_does_not_expose_conditions(world, changes):
    cfg, db, r = world
    row = coupon(db, **changes)
    with client_for(cfg, r["buyers"][0]) as client:
        response = preview(client, row["code"])
        assert response.status_code == 409
        assert response.json()["error"]["code"] == "COUPON_INVALID"
        assert "min_order_amount" not in response.json()


def test_preview_requires_session_and_csrf(world):
    cfg, db, r = world
    row = coupon(db)
    with client_for(cfg, r["buyers"][0]) as client:
        assert client.post("/api/v1/coupons/conditions",
                           json={"code": row["code"]}).status_code == 403
        client.cookies.clear()
        assert preview(client, row["code"]).status_code == 401
