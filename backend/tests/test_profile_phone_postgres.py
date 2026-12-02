"""Self-service phone writes against disposable marketplace_test only."""

import pytest
from sqlalchemy import event
from sqlalchemy.exc import SQLAlchemyError
from test_checkout_postgres import client_for, csrf
from test_checkout_postgres import checkout_db as checkout_db  # noqa: F401
from test_checkout_postgres import world as world  # noqa: F401

from app.db.session import get_session
from app.models import User


def save(client, body):
    return client.post("/api/v1/auth/phone", headers=csrf(client), json=body)


def test_phone_updates_only_current_user_and_replay_is_noop(world):
    cfg, db, r = world
    uid, other = r["buyers"]
    with db.sessions() as session:
        user = session.get(User, uid)
        original = (user.email, user.password_hash, user.user_role)
        other_phone = session.get(User, other).phone
    with client_for(cfg, uid) as client:
        response = save(client, {"phone": " +84 (912) 345-678 "})
        assert response.status_code == 200, response.text
        assert response.headers["cache-control"] == "no-store"
        assert response.json()["data"]["phone"] == "+84912345678"
        assert "password_hash" not in response.text
        assert client.get("/api/v1/auth/me").json()["data"]["phone"] == "+84912345678"
        with db.sessions() as session:
            stamp = session.get(User, uid).updated_at
        assert save(client, {"phone": "+84912345678"}).status_code == 200
        with db.sessions() as session:
            user = session.get(User, uid)
            assert user.updated_at == stamp
            assert (user.email, user.password_hash, user.user_role) == original
            assert session.get(User, other).phone == other_phone


def test_phone_requires_active_session_csrf_and_allows_no_target_user_id(world):
    cfg, db, r = world
    uid = r["buyers"][0]
    with client_for(cfg, uid) as client:
        assert client.post("/api/v1/auth/phone", json={"phone": "0912345678"}).status_code == 403
        assert save(client, {
            "phone": "0912345678", "user_id": str(r["buyers"][1]),
        }).status_code == 422
        with db.sessions.begin() as session:
            session.get(User, uid).user_status = "LOCKED"
        assert save(client, {"phone": "0912345678"}).status_code == 403
        client.cookies.clear()
        assert save(client, {"phone": "0912345678"}).status_code == 401


@pytest.mark.parametrize("failure", ["write", "commit"])
def test_phone_failure_does_not_persist_changes(world, failure):
    cfg, db, r = world
    uid = r["buyers"][0]
    with db.sessions() as session:
        before = session.get(User, uid).phone

    def fail_write(conn, cursor, statement, parameters, context, executemany):
        if statement.startswith("UPDATE marketplace.users"):
            raise SQLAlchemyError("private failure")

    def fail_commit(session):
        raise SQLAlchemyError("private failure")

    def broken_session():
        with db.sessions() as session:
            event.listen(session, "before_commit", fail_commit)
            yield session

    with client_for(cfg, uid) as client:
        engine = client.app.state.database.engine
        if failure == "write":
            event.listen(engine, "before_cursor_execute", fail_write)
        else:
            client.app.dependency_overrides[get_session] = broken_session
        try:
            response = save(client, {"phone": "0912345678"})
            assert response.status_code == 503
            assert "private failure" not in response.text
        finally:
            if failure == "write":
                event.remove(engine, "before_cursor_execute", fail_write)
            else:
                client.app.dependency_overrides.pop(get_session, None)
    with db.sessions() as session:
        assert session.get(User, uid).phone == before
