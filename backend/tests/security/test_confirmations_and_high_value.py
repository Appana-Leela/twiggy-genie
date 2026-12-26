"""Security tests for confirmation expiry/replay/invalidation & high-value human approval."""

from __future__ import annotations

import secrets
import uuid
from datetime import UTC, datetime, timedelta

import jwt
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete

from app.api.dependencies.auth import eval_rate_limiter
from app.core.config import Settings, get_settings
from app.core.database import get_engine, get_session_factory
from app.main import create_app
from app.models.order import Order, OrderConfirmation
from app.models.user import User


def _require_postgres() -> None:
    if get_engine() is None:
        pytest.skip("DATABASE_URL is not configured")


@pytest.fixture
def sec_env():
    _require_postgres()
    settings = Settings(
        database_url=get_settings().database_url,
        supabase_url="https://testproj.supabase.co",
        supabase_jwt_secret=secrets.token_urlsafe(40),
        eval_jwt_secret=secrets.token_urlsafe(40),
        enable_eval_token_endpoint=True,
        eval_token_rate_limit_per_minute=100,
        enable_lifecycle_worker=False,
        frontend_url="http://localhost:5173",
    )
    eval_rate_limiter.reset()
    app = create_app()
    app.dependency_overrides[get_settings] = lambda: settings
    client = TestClient(app)
    created_users: list[uuid.UUID] = []

    def make_supa_user():
        supa_uid = uuid.uuid4()
        now = datetime.now(UTC)
        tok = jwt.encode(
            {
                "sub": str(supa_uid),
                "email": f"hv-{supa_uid.hex[:8]}@example.com",
                "aud": settings.supabase_jwt_audience,
                "iss": settings.effective_supabase_issuer(),
                "iat": int(now.timestamp()),
                "exp": int((now + timedelta(hours=1)).timestamp()),
            },
            settings.supabase_jwt_secret,
            algorithm="HS256",
        )
        headers = {"Authorization": f"Bearer {tok}"}
        uid = uuid.UUID(client.get("/api/auth/me", headers=headers).json()["id"])
        created_users.append(uid)
        return uid, headers

    def make_eval_user():
        tok = client.post(
            "/api/eval/token", json={"diet": "veg", "allergens": [], "city": "Bengaluru"}
        ).json()["token"]
        headers = {"Authorization": f"Bearer {tok}"}
        uid = uuid.UUID(client.get("/api/auth/me", headers=headers).json()["id"])
        created_users.append(uid)
        return uid, headers

    yield client, settings, make_supa_user, make_eval_user

    eval_rate_limiter.reset()
    if created_users:
        with get_session_factory()() as session:
            session.execute(delete(Order).where(Order.user_id.in_(created_users)))
            session.execute(delete(OrderConfirmation).where(OrderConfirmation.user_id.in_(created_users)))
            session.execute(delete(User).where(User.id.in_(created_users)))
            session.commit()


def test_confirmation_replay_expiry_cross_user_and_cart_change(sec_env) -> None:
    client, _settings, make_supa, make_eval = sec_env
    _uid_a, ha = make_supa()
    _uid_b, hb = make_eval()

    client.post("/api/cart/items", headers=ha, json={"dish_id": "D0001", "quantity": 1})
    prev1 = client.post("/api/orders/preview", headers=ha, json={}).json()

    # Cross-user confirmation reuse fails.
    assert client.post("/api/orders", headers=hb, json={"confirmation_id": prev1["confirmation_id"]}).status_code == 404

    # Cart change invalidates confirmation immediately.
    client.put("/api/cart/items/D0001", headers=ha, json={"quantity": 2})
    inv = client.post("/api/orders", headers=ha, json={"confirmation_id": prev1["confirmation_id"]})
    assert inv.status_code == 409
    assert inv.json()["code"] == "CONFIRMATION_INVALIDATED"

    # Expired confirmation rejected (410).
    prev2 = client.post("/api/orders/preview", headers=ha, json={}).json()
    with get_session_factory()() as session:
        rec = session.get(OrderConfirmation, uuid.UUID(prev2["confirmation_record_id"]))
        assert rec is not None
        rec.expires_at = datetime.now(UTC) - timedelta(seconds=5)
        session.commit()
    exp = client.post("/api/orders", headers=ha, json={"confirmation_id": prev2["confirmation_id"]})
    assert exp.status_code == 410
    assert exp.json()["code"] == "CONFIRMATION_EXPIRED"

    # Valid preview -> place -> replay attempt rejected (409).
    prev3 = client.post("/api/orders/preview", headers=ha, json={}).json()
    ok = client.post("/api/orders", headers=ha, json={"confirmation_id": prev3["confirmation_id"]})
    assert ok.status_code == 201
    replay = client.post("/api/orders", headers=ha, json={"confirmation_id": prev3["confirmation_id"]})
    assert replay.status_code == 409
    assert replay.json()["code"] == "CONFIRMATION_REPLAY"


def test_high_value_approval_end_to_end_and_bypass_defenses(sec_env) -> None:
    client, settings, make_supa, make_eval = sec_env
    _uid_s, hs = make_supa()
    _uid_e, he = make_eval()

    # 7 * D0001 (₹343) = ₹2,401 > ₹2,000 threshold.
    client.post("/api/cart/items", headers=hs, json={"dish_id": "D0001", "quantity": 7})
    prev = client.post("/api/orders/preview", headers=hs, json={})
    assert prev.status_code == 200
    pdata = prev.json()
    assert pdata["requires_high_value_confirm"] is True
    assert pdata["pricing"]["total"] == "2401"
    assert "high_value_approval_nonce" not in pdata
    assert pdata["high_value_approval_url"].endswith(f"/confirm-high-value/{pdata['confirmation_record_id']}")

    # Boolean shortcut rejected by schema (extra="forbid").
    shortcut = client.post(
        "/api/orders",
        headers=hs,
        json={"confirmation_id": pdata["confirmation_id"], "high_value_confirmed": True},
    )
    assert shortcut.status_code == 422

    # Placement without out-of-band approval rejected.
    blocked = client.post("/api/orders", headers=hs, json={"confirmation_id": pdata["confirmation_id"]})
    assert blocked.status_code == 409
    assert blocked.json()["code"] == "HIGH_VALUE_HUMAN_APPROVAL_REQUIRED"

    # Eval token rejected on BOTH GET and POST high-value approval endpoints (403).
    assert client.get(f"/api/orders/high-value/{pdata['confirmation_record_id']}", headers=he).status_code == 403
    assert (
        client.post(
            "/api/orders/high-value/approve",
            headers={**he, "Origin": settings.frontend_url},
            json={
                "confirmation_record_id": pdata["confirmation_record_id"],
                "cart_snapshot_hash": pdata["cart_snapshot_hash"],
            },
        ).status_code
        == 403
    )

    # Opening the GET approval page displays full data and NEVER approves the order.
    view_resp = client.get(f"/api/orders/high-value/{pdata['confirmation_record_id']}", headers=hs)
    assert view_resp.status_code == 200
    view_data = view_resp.json()
    assert view_data["already_approved"] is False
    assert view_data["status"] == "pending_approval"
    assert view_data["pricing"]["total"] == "2401"
    assert len(view_data["items"]) == 1
    assert any("2401" in w for w in view_data["warnings"])
    csrf_token = view_resp.headers["X-CSRF-Token"]
    assert csrf_token

    # Still blocked after GET!
    assert (
        client.post("/api/orders", headers=hs, json={"confirmation_id": pdata["confirmation_id"]}).json()["code"]
        == "HIGH_VALUE_HUMAN_APPROVAL_REQUIRED"
    )

    # Missing CSRF or bad Origin rejected (403).
    assert (
        client.post(
            "/api/orders/high-value/approve",
            headers={**hs, "Origin": "https://evil.example"},
            json={
                "confirmation_record_id": pdata["confirmation_record_id"],
                "cart_snapshot_hash": pdata["cart_snapshot_hash"],
            },
        ).status_code
        == 403
    )
    assert (
        client.post(
            "/api/orders/high-value/approve",
            headers={**hs, "Origin": settings.frontend_url},
            json={
                "confirmation_record_id": pdata["confirmation_record_id"],
                "cart_snapshot_hash": pdata["cart_snapshot_hash"],
            },
        ).status_code
        == 403
    )

    # Cart modification between preview and approval invalidates confirmation.
    client.put("/api/cart/items/D0001", headers=hs, json={"quantity": 8})
    stale = client.post(
        "/api/orders/high-value/approve",
        headers={**hs, "Origin": settings.frontend_url, "X-CSRF-Token": csrf_token},
        json={
            "confirmation_record_id": pdata["confirmation_record_id"],
            "cart_snapshot_hash": pdata["cart_snapshot_hash"],
        },
    )
    assert stale.status_code == 409
    assert stale.json()["code"] == "CONFIRMATION_INVALIDATED"

    # Fresh preview -> GET -> valid interactive approve -> second approve fails (single-use) -> place succeeds!
    prev2 = client.post("/api/orders/preview", headers=hs, json={}).json()
    view2 = client.get(f"/api/orders/high-value/{prev2['confirmation_record_id']}", headers=hs)
    csrf2 = view2.headers["X-CSRF-Token"]
    approve = client.post(
        "/api/orders/high-value/approve",
        headers={**hs, "Origin": settings.frontend_url, "X-CSRF-Token": csrf2},
        json={
            "confirmation_record_id": prev2["confirmation_record_id"],
            "cart_snapshot_hash": prev2["cart_snapshot_hash"],
        },
    )
    assert approve.status_code == 200
    assert approve.json()["approved"] is True
    assert approve.json()["approval_method"] == "web_oob_ui"

    # Single-use enforcement.
    approve_again = client.post(
        "/api/orders/high-value/approve",
        headers={**hs, "Origin": settings.frontend_url, "X-CSRF-Token": csrf2},
        json={
            "confirmation_record_id": prev2["confirmation_record_id"],
            "cart_snapshot_hash": prev2["cart_snapshot_hash"],
        },
    )
    assert approve_again.status_code == 409
    assert approve_again.json()["code"] == "HIGH_VALUE_ALREADY_APPROVED"

    placed = client.post("/api/orders", headers=hs, json={"confirmation_id": prev2["confirmation_id"]})
    assert placed.status_code == 201
    assert placed.json()["pricing"]["total"] == "2744"


def test_high_value_csrf_cookie_attributes_for_cross_origin_production(sec_env) -> None:
    client, settings, make_supa, _make_eval = sec_env
    _uid, hs = make_supa()
    prod_origin = "https://twiggy-genie-xi-two.vercel.app"
    prod_settings = settings.model_copy(
        update={
            "app_env": "production",
            "frontend_url": prod_origin,
            "cors_origins": prod_origin,
        }
    )
    client.app.dependency_overrides[get_settings] = lambda: prod_settings

    # Use HTTPS base_url so the client genuinely enforces & returns Secure; SameSite=None cookies.
    https_client = TestClient(client.app, base_url="https://testserver")
    https_client.post("/api/cart/items", headers=hs, json={"dish_id": "D0001", "quantity": 7})
    prev = https_client.post("/api/orders/preview", headers=hs, json={}).json()

    view = https_client.get(f"/api/orders/high-value/{prev['confirmation_record_id']}", headers=hs)
    assert view.status_code == 200
    assert view.headers.get("cache-control") == "no-store"
    set_cookie = view.headers.get("set-cookie", "").lower()
    assert "tg_hv_csrf=" in set_cookie
    assert "samesite=none" in set_cookie
    assert "secure" in set_cookie
    assert "httponly" in set_cookie

    csrf = view.headers["X-CSRF-Token"]
    # Wrong Origin still rejected even with valid CSRF token!
    bad_origin = https_client.post(
        "/api/orders/high-value/approve",
        headers={**hs, "Origin": "https://attacker.example", "X-CSRF-Token": csrf},
        json={
            "confirmation_record_id": prev["confirmation_record_id"],
            "cart_snapshot_hash": prev["cart_snapshot_hash"],
        },
    )
    assert bad_origin.status_code == 403
    assert bad_origin.json()["code"] == "ORIGIN_MISMATCH"

    # Cross-origin Vercel Origin with matching CSRF succeeds and returns no-store.
    ok_approve = https_client.post(
        "/api/orders/high-value/approve",
        headers={**hs, "Origin": prod_origin, "X-CSRF-Token": csrf},
        json={
            "confirmation_record_id": prev["confirmation_record_id"],
            "cart_snapshot_hash": prev["cart_snapshot_hash"],
        },
    )
    assert ok_approve.status_code == 200
    assert ok_approve.headers.get("cache-control") == "no-store"
    assert ok_approve.json()["approved"] is True
