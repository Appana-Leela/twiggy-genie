"""Integration tests for restaurants, menu, cart CRUD, closed restaurants, lifecycle & isolation."""

from __future__ import annotations

import secrets
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select

from app.api.dependencies.auth import eval_rate_limiter
from app.core.config import Settings, get_settings
from app.core.database import get_engine, get_session_factory
from app.main import create_app
from app.models.catalog import Dish, Restaurant
from app.models.order import Order, OrderConfirmation
from app.models.user import User
from app.workers.order_lifecycle import advance_due_orders

CLOSED_IDS = ["R013", "R026", "R039", "R052", "R065", "R078", "R091", "R104", "R117"]


def _require_postgres() -> None:
    if get_engine() is None:
        pytest.skip("DATABASE_URL is not configured")


@pytest.fixture
def commerce_env():
    _require_postgres()
    settings = Settings(
        database_url=get_settings().database_url,
        supabase_url="https://testproj.supabase.co",
        supabase_jwt_secret=secrets.token_urlsafe(40),
        eval_jwt_secret=secrets.token_urlsafe(40),
        enable_eval_token_endpoint=True,
        eval_token_rate_limit_per_minute=100,
        enable_lifecycle_worker=False,
        order_lifecycle_step_seconds=10,
    )
    eval_rate_limiter.reset()
    app = create_app()
    app.dependency_overrides[get_settings] = lambda: settings
    client = TestClient(app)
    created_users: list[uuid.UUID] = []

    def make_eval_user(*, diet: str = "veg", allergens: list[str] | None = None, city: str = "Bengaluru", budget: int | None = None):
        r = client.post(
            "/api/eval/token",
            json={"diet": diet, "allergens": allergens or [], "city": city, "budget": budget},
        )
        assert r.status_code == 200
        tok = r.json()["token"]
        headers = {"Authorization": f"Bearer {tok}"}
        uid = uuid.UUID(client.get("/api/auth/me", headers=headers).json()["id"])
        created_users.append(uid)
        return uid, headers

    yield client, settings, make_eval_user

    eval_rate_limiter.reset()
    if created_users:
        with get_session_factory()() as session:
            session.execute(delete(Order).where(Order.user_id.in_(created_users)))
            session.execute(delete(OrderConfirmation).where(OrderConfirmation.user_id.in_(created_users)))
            session.execute(delete(User).where(User.id.in_(created_users)))
            session.commit()


def test_restaurant_discovery_menu_and_diet_allergen_filtering(commerce_env) -> None:
    client, _settings, make_user = commerce_env
    _uid, veg_headers = make_user(diet="veg", allergens=["peanut"], city="Bengaluru")

    all_blr = client.get("/api/restaurants", params={"city": "Bengaluru"}, headers=veg_headers)
    assert all_blr.status_code == 200
    assert len(all_blr.json()) == 20
    assert all(r["estimated_eta_minutes"] is not None for r in all_blr.json())

    open_blr = client.get(
        "/api/restaurants", params={"city": "Bengaluru", "open_only": True}, headers=veg_headers
    )
    assert len(open_blr.json()) == 18

    filtered = client.get(
        "/api/restaurants",
        params={"city": "Bengaluru", "cuisine": "South Indian", "min_rating": 4.0, "max_price_band": 2},
    )
    assert filtered.status_code == 200
    assert all(r["cuisine"] == "South Indian" and r["rating"] >= 4.0 and r["price_band"] <= 2 for r in filtered.json())

    # Menu automatically filters out nonveg & peanut dishes for veg+peanut profile.
    menu = client.get("/api/restaurants/R001/menu", headers=veg_headers)
    assert menu.status_code == 200
    dishes = menu.json()["dishes"]
    assert len(dishes) > 0
    for d in dishes:
        assert d["veg_type"] == "veg"
        assert "peanut" not in (d["allergens"] or [])
        assert d["safety"]["is_safe"] is True

    # Dish detail endpoint exposes safety flags on D0001.
    d0001 = client.get("/api/dishes/D0001", headers=veg_headers)
    assert d0001.status_code == 200
    assert d0001.json()["name"] == "Mysore Masala Dosa"
    assert d0001.json()["safety"]["is_safe"] is True

    # spice_level=0 filter returns real mild dishes.
    mild = client.get("/api/restaurants/R001/menu", params={"max_spice": 0}, headers=veg_headers)
    assert mild.status_code == 200
    assert any(d["id"] == "D0013" for d in mild.json()["dishes"])

    # Dish-keyword discovery matches restaurants serving matching dish names (not just restaurant name/cuisine).
    by_dish = client.get("/api/restaurants", params={"city": "Delhi", "query": "chicken", "open_only": True})
    assert by_dish.status_code == 200
    assert len(by_dish.json()) > 0
    assert any("chicken" not in f"{r['name']} {r['cuisine']} {r['description']}".lower() for r in by_dish.json())


def test_cart_crud_safety_single_restaurant_and_isolation(commerce_env) -> None:
    client, _settings, make_user = commerce_env
    _uid_a, ha = make_user(diet="veg", allergens=["peanut"], city="Bengaluru")
    _uid_b, hb = make_user(diet="nonveg", allergens=[], city="Bengaluru")

    # Add D0001 (veg, no allergens, ₹343)
    add1 = client.post("/api/cart/items", headers=ha, json={"dish_id": "D0001", "quantity": 1})
    assert add1.status_code == 200
    assert add1.json()["pricing"]["total"] == "343"
    assert add1.json()["version"] == 2

    # Non-veg dish D0002 (Chettinad Chicken) rejected for veg user.
    bad_diet = client.post("/api/cart/items", headers=ha, json={"dish_id": "D0002", "quantity": 1})
    assert bad_diet.status_code == 422
    assert bad_diet.json()["code"] == "DIET_VIOLATION"

    # Update quantity to 2.
    upd = client.put("/api/cart/items/D0001", headers=ha, json={"quantity": 2})
    assert upd.status_code == 200
    assert upd.json()["pricing"]["total"] == "686"

    # Different restaurant dish rejected until cleared.
    with get_session_factory()() as session:
        other_veg_dish = session.scalar(
            select(Dish)
            .join(Restaurant, Dish.restaurant_id == Restaurant.id)
            .where(Restaurant.id == "R002", Restaurant.is_open.is_(True), Dish.veg_type == "veg")
        )
        assert other_veg_dish is not None
        other_id = other_veg_dish.id
    diff_rest = client.post("/api/cart/items", headers=ha, json={"dish_id": other_id, "quantity": 1})
    assert diff_rest.status_code == 409
    assert diff_rest.json()["code"] == "MULTIPLE_RESTAURANTS_NOT_ALLOWED"

    # Cross-user isolation: User B's cart is completely empty & unaffected.
    cart_b = client.get("/api/cart", headers=hb)
    assert cart_b.status_code == 200
    assert cart_b.json()["items"] == []

    # Remove via quantity=0 clears cart.
    rem = client.put("/api/cart/items/D0001", headers=ha, json={"quantity": 0})
    assert rem.status_code == 200
    assert rem.json()["items"] == []
    assert rem.json()["restaurant_id"] is None


def test_all_nine_closed_restaurants_rejected(commerce_env) -> None:
    client, _settings, make_user = commerce_env
    _uid, headers = make_user(diet="nonveg", allergens=[], city="Bengaluru")

    with get_session_factory()() as session:
        for closed_id in CLOSED_IDS:
            dish = session.scalar(select(Dish).where(Dish.restaurant_id == closed_id).limit(1))
            assert dish is not None
            resp = client.post("/api/cart/items", headers=headers, json={"dish_id": dish.id, "quantity": 1})
            assert resp.status_code == 409, f"Closed restaurant {closed_id} unexpectedly accepted {dish.id}"
            assert resp.json()["code"] == "RESTAURANT_CLOSED"


def test_order_lifecycle_tracking_history_and_cancellation(commerce_env) -> None:
    client, _settings, make_user = commerce_env
    _uid_a, ha = make_user(diet="veg", allergens=[], city="Bengaluru", budget=500)
    _uid_b, hb = make_user(diet="veg", allergens=[], city="Bengaluru")

    # Place order 1 and advance through ALL 5 lifecycle stages via persistent DB worker function.
    client.post("/api/cart/items", headers=ha, json={"dish_id": "D0001", "quantity": 1})
    prev = client.post("/api/orders/preview", headers=ha, json={})
    assert prev.status_code == 200
    assert prev.json()["within_budget"] is True

    placed = client.post("/api/orders", headers=ha, json={"confirmation_id": prev.json()["confirmation_id"]})
    assert placed.status_code == 201
    oid = placed.json()["id"]
    assert placed.json()["status"] == "PLACED"

    # Cross-user order access/tracking/cancel blocked.
    assert client.get(f"/api/orders/{oid}", headers=hb).status_code == 404
    assert client.get(f"/api/orders/{oid}/track", headers=hb).status_code == 404
    assert client.post(f"/api/orders/{oid}/cancel", headers=hb, json={}).status_code == 404

    # Simulate restart-safe worker picking up due transitions from DB timestamp.
    expected_sequence = ["ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"]
    for expected in expected_sequence:
        with get_session_factory()() as session:
            order_row = session.get(Order, uuid.UUID(oid))
            assert order_row is not None
            order_row.next_transition_at = datetime.now(UTC) - timedelta(seconds=1)
            session.commit()
            assert advance_due_orders(session, step_seconds=10) == 1
        tracked = client.get(f"/api/orders/{oid}/track", headers=ha).json()
        assert tracked["status"] == expected
        if expected == "OUT_FOR_DELIVERY":
            # Cannot cancel once OUT_FOR_DELIVERY.
            bad_cancel = client.post(f"/api/orders/{oid}/cancel", headers=ha, json={"reason": "Too late"})
            assert bad_cancel.status_code == 409
            assert bad_cancel.json()["code"] == "INVALID_ORDER_TRANSITION"

    final_track = client.get(f"/api/orders/{oid}/track", headers=ha).json()
    assert final_track["next_transition_at"] is None
    assert [e["to_status"] for e in final_track["events"]] == [
        "PLACED",
        "ACCEPTED",
        "PREPARING",
        "OUT_FOR_DELIVERY",
        "DELIVERED",
    ]
    assert client.post(f"/api/orders/{oid}/cancel", headers=ha, json={}).status_code == 409

    # Place order 2 and cancel while PLACED.
    client.post("/api/cart/items", headers=ha, json={"dish_id": "D0001", "quantity": 1})
    prev2 = client.post("/api/orders/preview", headers=ha, json={}).json()
    o2 = client.post("/api/orders", headers=ha, json={"confirmation_id": prev2["confirmation_id"]}).json()
    cancelled = client.post(f"/api/orders/{o2['id']}/cancel", headers=ha, json={"reason": "Changed mind"})
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "CANCELLED"
    assert cancelled.json()["next_transition_at"] is None

    # Double cancel rejected.
    assert client.post(f"/api/orders/{o2['id']}/cancel", headers=ha, json={}).status_code == 409

    # Order history lists both orders.
    history = client.get("/api/orders", headers=ha).json()
    assert len(history) == 2
