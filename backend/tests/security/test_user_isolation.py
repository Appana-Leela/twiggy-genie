"""Security tests proving strict cross-user ownership enforcement despite RLS bypass."""

from __future__ import annotations

import secrets
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete

from app.api.dependencies.auth import eval_rate_limiter
from app.core.config import Settings, get_settings
from app.core.database import get_engine, get_session_factory
from app.main import create_app
from app.models.cart import Cart
from app.models.conversation import Conversation
from app.models.order import Order, OrderConfirmation
from app.models.user import User, UserPreference
from app.repositories.user_repository import UserRepository


def _require_postgres() -> None:
    if get_engine() is None:
        pytest.skip("DATABASE_URL is not configured")


def test_cross_user_isolation_api_and_repository_all_entities() -> None:
    _require_postgres()
    supa_secret = secrets.token_urlsafe(40)
    eval_secret = secrets.token_urlsafe(40)
    settings = Settings(
        database_url=get_settings().database_url,
        supabase_url="https://testproj.supabase.co",
        supabase_jwt_secret=supa_secret,
        eval_jwt_secret=eval_secret,
        enable_eval_token_endpoint=True,
        eval_token_rate_limit_per_minute=50,
    )
    eval_rate_limiter.reset()
    app = create_app()
    app.dependency_overrides[get_settings] = lambda: settings
    client = TestClient(app)

    tok_a = client.post(
        "/api/eval/token", json={"diet": "veg", "allergens": [], "city": "Bengaluru"}
    ).json()["token"]
    tok_b = client.post(
        "/api/eval/token", json={"diet": "nonveg", "allergens": ["peanut"], "city": "Mumbai"}
    ).json()["token"]
    ha = {"Authorization": f"Bearer {tok_a}"}
    hb = {"Authorization": f"Bearer {tok_b}"}

    uid_a = uuid.UUID(client.get("/api/auth/me", headers=ha).json()["id"])
    uid_b = uuid.UUID(client.get("/api/auth/me", headers=hb).json()["id"])
    assert uid_a != uid_b

    addr_b = client.post(
        "/api/addresses",
        headers=hb,
        json={"label": "Secret B", "line1": "99 Private Lane", "city": "Mumbai", "lat": 19.07, "lng": 72.87},
    )
    assert addr_b.status_code == 201
    addr_b_id = addr_b.json()["id"]

    # Seed owned records directly for User B across carts, confirmations, conversations, orders, prefs.
    cart_b_id = uuid.uuid4()
    confirm_b_id = uuid.uuid4()
    convo_b_id = uuid.uuid4()
    order_b_id = uuid.uuid4()
    try:
        # API isolation: User A cannot read, mutate, or delete User B's address.
        assert client.get(f"/api/addresses/{addr_b_id}", headers=ha).status_code == 404
        assert (
            client.put(f"/api/addresses/{addr_b_id}", headers=ha, json={"label": "Hacked"}).status_code
            == 404
        )
        assert client.delete(f"/api/addresses/{addr_b_id}", headers=ha).status_code == 404

        # API isolation: User A's profile update never mutates User B's profile.
        client.put("/api/profile", headers=ha, json={"diet": "jain", "allergens": ["dairy"]})
        prof_b = client.get("/api/profile", headers=hb).json()
        assert prof_b["diet"] == "nonveg"
        assert prof_b["allergens"] == ["peanut"]

        # Unauthenticated & invalid bearer attempts must return 401.
        assert client.get("/api/profile").status_code == 401
        assert client.get("/api/profile", headers={"Authorization": "Bearer invalid.jwt.here"}).status_code == 401

        # Repository explicit user_id ownership tests (simulating service_role RLS bypass).
        with get_session_factory()() as session:
            cart_b = Cart(id=cart_b_id, user_id=uid_b, restaurant_id="R001", version=1, status="ACTIVE")
            session.add(cart_b)
            session.flush()

            confirm_b = OrderConfirmation(
                id=confirm_b_id,
                token_hash=secrets.token_hex(32),
                user_id=uid_b,
                cart_id=cart_b_id,
                cart_version=1,
                cart_snapshot_hash=secrets.token_hex(32),
                subtotal=343,
                total=343,
                requires_high_value_confirm=False,
                expires_at=datetime.now(UTC) + timedelta(minutes=10),
            )
            session.add(confirm_b)
            session.flush()

            convo_b = Conversation(id=convo_b_id, user_id=uid_b, title="User B Private Chat")
            session.add(convo_b)

            order_b = Order(
                id=order_b_id,
                order_number=f"TG-ISO-{uuid.uuid4().hex[:8].upper()}",
                user_id=uid_b,
                restaurant_id="R001",
                delivery_address_snapshot={"city": "Mumbai"},
                status="PLACED",
                subtotal=343,
                total=343,
                estimated_eta_minutes=20,
                distance_km=2.5,
                confirmation_id=confirm_b_id,
            )
            session.add(order_b)

            pref_b = UserPreference(
                user_id=uid_b,
                pref_key="favorite_cuisine",
                pref_value="South Indian",
                source="explicit",
                confidence=1.0,
            )
            session.add(pref_b)
            session.commit()

            repo = UserRepository(session)
            # Owner B can read every record.
            assert repo.get_cart_for_user(user_id=uid_b, cart_id=cart_b_id) is not None
            assert repo.get_confirmation_for_user(user_id=uid_b, confirmation_id=confirm_b_id) is not None
            assert repo.get_conversation_for_user(user_id=uid_b, conversation_id=convo_b_id) is not None
            assert repo.get_order_for_user(user_id=uid_b, order_id=order_b_id) is not None
            assert repo.get_preference_for_user(user_id=uid_b, pref_key="favorite_cuisine") is not None

            # Non-owner A is explicitly blocked on every entity (returns None).
            assert repo.get_cart_for_user(user_id=uid_a, cart_id=cart_b_id) is None
            assert repo.get_confirmation_for_user(user_id=uid_a, confirmation_id=confirm_b_id) is None
            assert repo.get_conversation_for_user(user_id=uid_a, conversation_id=convo_b_id) is None
            assert repo.get_order_for_user(user_id=uid_a, order_id=order_b_id) is None
            assert repo.get_preference_for_user(user_id=uid_a, pref_key="favorite_cuisine") is None
            assert repo.get_address_for_user(user_id=uid_a, address_id=uuid.UUID(addr_b_id)) is None
    finally:
        with get_session_factory()() as session:
            session.execute(delete(Order).where(Order.id == order_b_id))
            session.execute(delete(OrderConfirmation).where(OrderConfirmation.id == confirm_b_id))
            session.execute(delete(Cart).where(Cart.id == cart_b_id))
            session.execute(delete(Conversation).where(Conversation.id == convo_b_id))
            session.execute(delete(User).where(User.id.in_([uid_a, uid_b])))
            session.commit()
