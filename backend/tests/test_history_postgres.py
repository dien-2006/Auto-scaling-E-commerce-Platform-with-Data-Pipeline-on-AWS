"""Runs only with the existing disposable marketplace_test fixture, never RDS."""

from uuid import uuid4

import pytest
from sqlalchemy import event, select
from sqlalchemy.exc import SQLAlchemyError
from test_checkout_postgres import checkout, client_for, csrf, payload
from test_checkout_postgres import checkout_db as checkout_db  # noqa: F401
from test_checkout_postgres import world as world  # noqa: F401
from test_seller_orders_postgres import change
from test_seller_products_postgres import seller_world as seller_world  # noqa: F401

from app.models import Inventory, Order, Product, ProductImage, Shop, User
from app.models.extensions import (
    audit_log_changes,
    audit_logs,
    inventory_movements,
    product_price_history,
    shop_approval_history,
    shop_order_status_history,
)


def rows(db, table, predicate):
    with db.sessions() as session:
        return session.execute(select(table).where(predicate)).mappings().all()


def test_checkout_replay_and_repeated_cancellation_do_not_duplicate_history(seller_world):
    cfg, db, r, owners, _ = seller_world
    key = uuid4()
    with client_for(cfg, r["buyers"][0]) as buyer:
        placed = checkout(buyer, payload(r), key)
        assert placed.status_code == 201, placed.text
        order = placed.json()["data"]
        assert checkout(buyer, payload(r), key).status_code == 200
    oid = int(order["order_id"])
    movements = rows(db, inventory_movements, inventory_movements.c.order_id == oid)
    assert len(movements) == 2
    assert all(m["movement_type"] == "SALE" and m["quantity_change"] == -1 for m in movements)
    child = next(c for c in order["shop_orders"] if c["shop_id"] == str(r["shops"][0]))
    sid = int(child["shop_order_id"])
    with client_for(cfg, owners[0]) as seller:
        assert change(seller, sid, "CANCELLED").status_code == 200
        assert change(seller, sid, "CANCELLED").status_code == 200
    states = rows(db, shop_order_status_history, shop_order_status_history.c.shop_order_id == sid)
    assert {(h["old_status"], h["new_status"]) for h in states} == {
        (None, "PENDING"), ("PENDING", "CANCELLED"),
    }
    assert len(states) == 2
    movements = rows(db, inventory_movements, inventory_movements.c.order_id == oid)
    assert len(movements) == 3
    returned = next(m for m in movements if m["movement_type"] == "RETURN")
    assert returned["quantity_before"] == 9 and returned["quantity_after"] == 10
    assert returned["created_by"] == owners[0]
    assert len(rows(db, audit_logs,
                    (audit_logs.c.table_name == "orders") & (audit_logs.c.record_id == oid))) == 1


def test_adjustment_stale_retry_and_price_noop(seller_world):
    cfg, db, r, owners, _ = seller_world
    pid = r["products"][0]
    path = f"/api/v1/seller/products/{pid}"
    with client_for(cfg, owners[0]) as seller:
        headers = csrf(seller) | {"X-Expected-Quantity": "10"}
        assert seller.post(path + "/inventory/adjustments", json={"delta": 2},
                           headers=headers).status_code == 200
        assert seller.post(path + "/inventory/adjustments", json={"delta": 2},
                           headers=headers).status_code == 409
        for _ in range(2):
            assert seller.patch(path, json={"price": "20.00"},
                                headers=csrf(seller)).status_code == 200
    movements = rows(db, inventory_movements, inventory_movements.c.product_id == pid)
    assert len(movements) == 1
    assert movements[0]["quantity_before"] == 10 and movements[0]["quantity_after"] == 12
    prices = rows(db, product_price_history, product_price_history.c.product_id == pid)
    assert len(prices) == 1 and prices[0]["changed_by"] == owners[0]


def test_approval_retry_logs_once_and_rejects_unauthorized_actor(world):
    cfg, db, r = world
    sid, admin = r["shops"][0], r["buyers"][1]
    with db.sessions.begin() as session:
        session.get(User, admin).user_role = "ADMIN"
        session.get(Shop, sid).shop_status = "PENDING"
    path = f"/api/v1/admin/shops/{sid}/status"
    body = {"expected_status": "PENDING", "shop_status": "APPROVED"}
    with client_for(cfg, r["buyers"][0]) as buyer:
        assert buyer.patch(path, json=body, headers=csrf(buyer)).status_code == 403
    with client_for(cfg, admin) as client:
        for _ in range(2):
            assert client.patch(path, json=body, headers=csrf(client)).status_code == 200
    history = rows(db, shop_approval_history, shop_approval_history.c.shop_id == sid)
    assert len(history) == 1 and history[0]["admin_user_id"] == admin


@pytest.mark.parametrize("failing_table", ["inventory_movements", "audit_log_changes"])
def test_history_failure_rolls_back_order_stock_and_all_history(world, failing_table):
    cfg, db, r = world
    injected = []

    def fail(conn, cursor, statement, parameters, context, executemany):
        if statement.lstrip().startswith(f"INSERT INTO marketplace.{failing_table}"):
            injected.append(failing_table)
            raise SQLAlchemyError("simulated history storage failure")

    with client_for(cfg, r["buyers"][0]) as buyer:
        # Bootstrap CSRF before injecting the failure.
        csrf(buyer)
        # create_app builds its own Engine. The fixture's Engine uses the same
        # isolated DB but its listeners cannot intercept this HTTP request.
        request_engine = buyer.app.state.database.engine
        event.listen(request_engine, "before_cursor_execute", fail)
        try:
            response = checkout(buyer, payload(r))
            assert injected == [failing_table], "History failure hook did not run exactly once"
            assert response.status_code == 503
            assert "simulated" not in response.text
        finally:
            event.remove(request_engine, "before_cursor_execute", fail)
    with db.sessions() as session:
        assert session.scalar(select(Order).where(Order.buyer_user_id == r["buyers"][0])) is None
        assert session.get(Inventory, r["products"][0]).quantity == 10
        assert session.get(Inventory, r["products"][1]).quantity == 10
    assert rows(db, inventory_movements, inventory_movements.c.product_id.in_(r["products"])) == []
    assert rows(db, audit_logs, audit_logs.c.actor_user_id == r["buyers"][0]) == []


def test_unused_product_deletes_stock_price_images_but_preserves_audit(seller_world):
    cfg, db, r, owners, _ = seller_world
    with db.sessions() as session:
        category = session.get(Product, r["products"][0]).category_id
    with client_for(cfg, owners[0]) as seller:
        created = seller.post("/api/v1/seller/products", headers=csrf(seller), json={
            "category_id": str(category), "sku": uuid4().hex, "product_name": "History test",
            "price": "10.00", "initial_quantity": 3,
        })
        assert created.status_code == 201
        pid = int(created.json()["data"]["product_id"])
        movement = rows(db, inventory_movements, inventory_movements.c.product_id == pid)
        assert len(movement) == 1 and movement[0]["movement_type"] == "IMPORT"
        assert movement[0]["quantity_before"] == 0 and movement[0]["quantity_after"] == 3
        assert seller.patch(f"/api/v1/seller/products/{pid}", headers=csrf(seller),
                            json={"price": "12.00"}).status_code == 200
        with db.sessions.begin() as session:
            session.add(ProductImage(product_id=pid, image_key=f"product-images/test/{pid}.jpg",
                                     is_primary=True, sort_order=0))
        assert rows(db, product_price_history, product_price_history.c.product_id == pid)
        # Hiding first is optional and must not prevent permanent deletion.
        assert seller.post(f"/api/v1/seller/products/{pid}/hide",
                           headers=csrf(seller)).status_code == 200
        deleted = seller.delete(f"/api/v1/seller/products/{pid}", headers=csrf(seller))
        assert deleted.status_code == 204
        assert seller.get(f"/api/v1/seller/products/{pid}").status_code == 404
    assert rows(db, inventory_movements, inventory_movements.c.product_id == pid) == []
    assert rows(db, product_price_history, product_price_history.c.product_id == pid) == []
    with db.sessions() as session:
        assert session.get(Product, pid) is None
        assert session.get(Inventory, pid) is None
        assert session.scalar(select(ProductImage).where(ProductImage.product_id == pid)) is None
    logs = rows(db, audit_logs,
                (audit_logs.c.table_name == "products") & (audit_logs.c.record_id == pid))
    assert {entry["action"] for entry in logs} == {"INSERT", "UPDATE", "DELETE"}
    inserted = next(entry for entry in logs if entry["action"] == "INSERT")
    details = rows(db, audit_log_changes, audit_log_changes.c.audit_id == inserted["audit_id"])
    assert "price" in {d["column_name"] for d in details}


@pytest.mark.parametrize("kind", ["SALE", "RETURN"])
def test_transaction_stock_history_still_blocks_permanent_deletion(seller_world, kind):
    cfg, db, r, owners, _ = seller_world
    with db.sessions() as session:
        category = session.get(Product, r["products"][0]).category_id
    with client_for(cfg, owners[0]) as seller:
        created = seller.post("/api/v1/seller/products", headers=csrf(seller), json={
            "category_id": str(category), "sku": uuid4().hex, "product_name": "Keep history",
            "price": "10.00", "initial_quantity": 3,
        })
        assert created.status_code == 201
        pid = int(created.json()["data"]["product_id"])
        with db.sessions.begin() as session:
            # Protect legacy transaction movements even without an order_id.
            session.execute(inventory_movements.insert().values(
                product_id=pid, movement_type=kind,
                quantity_change=-1 if kind == "SALE" else 1,
                quantity_before=3, quantity_after=2 if kind == "SALE" else 4,
                created_by=owners[0],
            ))
        response = seller.delete(f"/api/v1/seller/products/{pid}", headers=csrf(seller))
        assert response.status_code == 409
        assert response.json()["error"]["code"] == "PRODUCT_IN_USE"
    assert len(rows(db, inventory_movements, inventory_movements.c.product_id == pid)) == 2
    with db.sessions() as session:
        assert session.get(Product, pid) is not None
        assert session.get(Inventory, pid).quantity == 3


def test_delete_audit_failure_restores_product_and_cleaned_history(seller_world):
    cfg, db, r, owners, _ = seller_world
    with db.sessions() as session:
        category = session.get(Product, r["products"][0]).category_id
    with client_for(cfg, owners[0]) as seller:
        created = seller.post("/api/v1/seller/products", headers=csrf(seller), json={
            "category_id": str(category), "sku": uuid4().hex, "product_name": "Atomic delete",
            "price": "10.00", "initial_quantity": 3,
        })
        assert created.status_code == 201
        pid = int(created.json()["data"]["product_id"])
        assert seller.patch(f"/api/v1/seller/products/{pid}", headers=csrf(seller),
                            json={"price": "12.00"}).status_code == 200
        with db.sessions.begin() as session:
            session.add(ProductImage(product_id=pid, image_key=f"product-images/test/{pid}.jpg",
                                     is_primary=True, sort_order=0))
        injected = []

        def fail(conn, cursor, statement, parameters, context, executemany):
            if statement.lstrip().startswith("INSERT INTO marketplace.audit_logs"):
                injected.append(True)
                raise SQLAlchemyError("simulated delete audit failure")

        request_engine = seller.app.state.database.engine
        headers = csrf(seller)
        event.listen(request_engine, "before_cursor_execute", fail)
        try:
            response = seller.delete(f"/api/v1/seller/products/{pid}", headers=headers)
            assert response.status_code == 503
            assert injected == [True]
        finally:
            event.remove(request_engine, "before_cursor_execute", fail)
    with db.sessions() as session:
        assert session.get(Product, pid) is not None
        assert session.get(Inventory, pid).quantity == 3
        assert session.scalar(select(ProductImage).where(ProductImage.product_id == pid)) is not None
    assert len(rows(db, inventory_movements, inventory_movements.c.product_id == pid)) == 1
    assert len(rows(db, product_price_history, product_price_history.c.product_id == pid)) == 1
