"""Integration tests for eval tokens, Supabase JWT auth, logout, profiles, and addresses."""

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
from app.models.user import User


def _require_postgres() -> None:
    if get_engine() is None:
        pytest.skip("DATABASE_URL is not configured")


@pytest.fixture
def auth_client(monkeypatch: pytest.MonkeyPatch):
    _require_postgres()
    supa_secret = secrets.token_urlsafe(40)
    eval_secret = secrets.token_urlsafe(40)
    created_user_ids: list[uuid.UUID] = []

    test_settings = Settings(
        database_url=get_settings().database_url,
        supabase_url="https://testproj.supabase.co",
        supabase_jwt_secret=supa_secret,
        eval_jwt_secret=eval_secret,
        enable_eval_token_endpoint=True,
        eval_token_rate_limit_per_minute=50,
    )
    eval_rate_limiter.reset()
    app = create_app()
    app.dependency_overrides[get_settings] = lambda: test_settings
    client = TestClient(app)

    yield client, test_settings, created_user_ids

    eval_rate_limiter.reset()
    if created_user_ids:
        with get_session_factory()() as session:
            session.execute(delete(User).where(User.id.in_(created_user_ids)))
            session.commit()


def _make_supa_jwt(settings: Settings, supabase_uid: uuid.UUID, email: str) -> str:
    now = datetime.now(UTC)
    return jwt.encode(
        {
            "sub": str(supabase_uid),
            "email": email,
            "aud": settings.supabase_jwt_audience,
            "iss": settings.effective_supabase_issuer(),
            "iat": int(now.timestamp()),
            "exp": int((now + timedelta(hours=1)).timestamp()),
            "user_metadata": {"full_name": "Test User"},
        },
        settings.supabase_jwt_secret,
        algorithm="HS256",
    )


def test_eval_token_contract_logout_and_revocation(auth_client) -> None:
    client, _settings, created_ids = auth_client

    # Reject privilege/identity injection fields via extra="forbid".
    bad_resp = client.post(
        "/api/eval/token",
        json={
            "diet": "veg",
            "allergens": ["peanut"],
            "city": "Bengaluru",
            "budget": 500,
            "is_eval_user": False,
        },
    )
    assert bad_resp.status_code == 422

    # Valid contract request.
    resp = client.post(
        "/api/eval/token",
        json={
            "diet": "jain",
            "allergens": ["Peanuts", "milk"],
            "city": "Bengaluru",
            "budget": 500,
        },
    )
    assert resp.status_code == 200
    token = resp.json()["token"]
    assert isinstance(token, str) and len(token) > 20
    headers = {"Authorization": f"Bearer {token}"}

    me = client.get("/api/auth/me", headers=headers)
    assert me.status_code == 200
    me_data = me.json()
    created_ids.append(uuid.UUID(me_data["id"]))
    assert me_data["is_eval_user"] is True
    assert me_data["auth_method"] == "eval"
    assert me_data["diet"] == "jain"
    assert me_data["allergens"] == ["dairy", "peanut"]
    assert me_data["default_city"] == "Bengaluru"
    assert me_data["default_budget"] == 500

    # Deterministic city centroid fallback address was seeded automatically.
    addrs = client.get("/api/addresses", headers=headers)
    assert addrs.status_code == 200
    assert len(addrs.json()) == 1
    assert addrs.json()[0]["city"] == "Bengaluru"
    assert addrs.json()[0]["is_default"] is True

    # Logout revokes eval session immediately.
    logout = client.post("/api/auth/logout", headers=headers)
    assert logout.status_code == 200
    assert logout.json()["revoked_session"] is True

    after_logout = client.get("/api/auth/me", headers=headers)
    assert after_logout.status_code == 401
    assert after_logout.json()["code"] == "TOKEN_REVOKED"


def test_eval_endpoint_disabled_when_flag_false() -> None:
    _require_postgres()
    app = create_app()
    disabled_settings = Settings(
        database_url=get_settings().database_url,
        enable_eval_token_endpoint=False,
        eval_jwt_secret=secrets.token_urlsafe(40),
    )
    app.dependency_overrides[get_settings] = lambda: disabled_settings
    client = TestClient(app)

    resp = client.post(
        "/api/eval/token",
        json={"diet": "veg", "allergens": [], "city": "Mumbai", "budget": 400},
    )
    assert resp.status_code == 403
    assert resp.json()["code"] == "EVAL_ENDPOINT_DISABLED"


def test_eval_endpoint_rate_limited(auth_client) -> None:
    client, settings, created_ids = auth_client
    limited_settings = settings.model_copy(update={"eval_token_rate_limit_per_minute": 2})
    client.app.dependency_overrides[get_settings] = lambda: limited_settings
    eval_rate_limiter.reset()

    for _ in range(2):
        r = client.post(
            "/api/eval/token",
            json={"diet": "veg", "allergens": [], "city": "Pune", "budget": 300},
        )
        assert r.status_code == 200
        tok = r.json()["token"]
        me = client.get("/api/auth/me", headers={"Authorization": f"Bearer {tok}"})
        created_ids.append(uuid.UUID(me.json()["id"]))

    third = client.post(
        "/api/eval/token",
        json={"diet": "veg", "allergens": [], "city": "Pune", "budget": 300},
    )
    assert third.status_code == 429


def test_profile_crud_all_four_diets_and_addresses_single_default(auth_client) -> None:
    client, settings, created_ids = auth_client
    supa_uid = uuid.uuid4()
    token = _make_supa_jwt(settings, supa_uid, f"u-{supa_uid.hex[:8]}@example.com")
    headers = {"Authorization": f"Bearer {token}"}

    me = client.get("/api/auth/me", headers=headers)
    assert me.status_code == 200
    assert me.json()["is_eval_user"] is False
    assert me.json()["auth_method"] == "supabase"
    created_ids.append(uuid.UUID(me.json()["id"]))

    for diet in ("veg", "nonveg", "jain", "eggetarian"):
        upd = client.put(
            "/api/profile",
            headers=headers,
            json={
                "diet": diet,
                "allergens": ["tree nuts", "soy"],
                "default_city": "mumbai",
                "default_budget": 450,
            },
        )
        assert upd.status_code == 200
        body = upd.json()
        assert body["diet"] == diet
        assert body["allergens"] == ["soy", "tree_nut"]
        assert body["default_city"] == "Mumbai"
        assert body["default_budget"] == 450

    # Create two addresses; second becomes default and clears first.
    a1 = client.post(
        "/api/addresses",
        headers=headers,
        json={"label": "Home", "line1": "12 MG Road", "city": "Mumbai", "lat": 19.07, "lng": 72.87},
    )
    assert a1.status_code == 201
    assert a1.json()["is_default"] is True

    a2 = client.post(
        "/api/addresses",
        headers=headers,
        json={
            "label": "Office",
            "line1": "BKC Block G",
            "city": "Mumbai",
            "lat": 19.06,
            "lng": 72.86,
            "is_default": True,
        },
    )
    assert a2.status_code == 201
    assert a2.json()["is_default"] is True

    listed = client.get("/api/addresses", headers=headers).json()
    defaults = [a for a in listed if a["is_default"]]
    assert len(defaults) == 1
    assert defaults[0]["id"] == a2.json()["id"]

    # Deleting default promotes remaining address cleanly.
    del_resp = client.delete(f"/api/addresses/{a2.json()['id']}", headers=headers)
    assert del_resp.status_code == 204
    remaining = client.get("/api/addresses", headers=headers).json()
    assert len(remaining) == 1
    assert remaining[0]["id"] == a1.json()["id"]
    assert remaining[0]["is_default"] is True
