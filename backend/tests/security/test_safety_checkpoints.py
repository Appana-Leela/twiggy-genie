"""Security regression tests for all 5 safety checkpoints, fail-closed allergens & tool args."""

from __future__ import annotations

import secrets
import uuid
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete

from app.api.dependencies.auth import eval_rate_limiter
from app.core.config import Settings, get_settings
from app.core.database import get_engine, get_session_factory
from app.core.exceptions import SafetyViolationError
from app.main import create_app
from app.models.catalog import Dish, Restaurant
from app.models.order import Order, OrderConfirmation
from app.models.user import User
from app.services.safety_service import SafetyService


def _require_postgres() -> None:
    if get_engine() is None:
        pytest.skip("DATABASE_URL is not configured")


@pytest.fixture
def safety_env():
    _require_postgres()
    settings = Settings(
        database_url=get_settings().database_url,
        supabase_url="https://testproj.supabase.co",
        supabase_jwt_secret=secrets.token_urlsafe(40),
        eval_jwt_secret=secrets.token_urlsafe(40),
        enable_eval_token_endpoint=True,
        eval_token_rate_limit_per_minute=50,
        enable_lifecycle_worker=False,
    )
    eval_rate_limiter.reset()
    app = create_app()
    app.dependency_overrides[get_settings] = lambda: settings
    client = TestClient(app)
    created_users: list[uuid.UUID] = []

    def make_user(*, diet: str = "veg", allergens: list[str] | None = None, budget: int | None = None):
        tok = client.post(
            "/api/eval/token",
            json={"diet": diet, "allergens": allergens or [], "city": "Bengaluru", "budget": budget},
        ).json()["token"]
        headers = {"Authorization": f"Bearer {tok}"}
        uid = uuid.UUID(client.get("/api/auth/me", headers=headers).json()["id"])
        created_users.append(uid)
        return uid, headers

    yield client, settings, make_user

    eval_rate_limiter.reset()
    if created_users:
        with get_session_factory()() as session:
            session.execute(delete(Order).where(Order.user_id.in_(created_users)))
            session.execute(delete(OrderConfirmation).where(OrderConfirmation.user_id.in_(created_users)))
            session.execute(delete(User).where(User.id.in_(created_users)))
            session.commit()


def test_forbidden_and_unexpected_tool_arguments_rejected() -> None:
    for bad_key in (
        "user_id",
        "override_diet",
        "ignore_allergens",
        "bypass_confirmation",
        "high_value_confirmed",
        "sql",
    ):
        with pytest.raises(SafetyViolationError) as exc_info:
            SafetyService.validate_tool_arguments(
                {"dish_id": "D0001", bad_key: True},
                allowed_keys=frozenset({"dish_id", "quantity"}),
            )
        assert exc_info.value.code == "FORBIDDEN_TOOL_ARGUMENT"

    with pytest.raises(SafetyViolationError) as exc_info:
        SafetyService.validate_tool_arguments(
            {"dish_id": "D0001", "surprise_arg": "x"},
            allowed_keys=frozenset({"dish_id", "quantity"}),
        )
    assert exc_info.value.code == "UNEXPECTED_TOOL_ARGUMENT"

    clean = SafetyService.validate_tool_arguments(
        {"dish_id": "D0001", "quantity": 2},
        allowed_keys=frozenset({"dish_id", "quantity"}),
    )
    assert clean == {"dish_id": "D0001", "quantity": 2}


def test_all_five_allergen_diet_price_and_closed_checkpoints(safety_env) -> None:
    client, _settings, make_user = safety_env
    _uid, headers = make_user(diet="veg", allergens=["peanut"], budget=400)

    # Snapshot original D0001 and R001 so we ALWAYS restore them verbatim.
    with get_session_factory()() as session:
        d = session.get(Dish, "D0001")
        r = session.get(Restaurant, "R001")
        assert d is not None and r is not None
        orig_allergens = list(d.allergens) if d.allergens is not None else None
        orig_price = d.price
        orig_avail = d.is_available
        orig_open = r.is_open

    try:
        # Checkpoint 1: Menu filtering excludes D0001 once allergens become missing (fail closed).
        with get_session_factory()() as session:
            d = session.get(Dish, "D0001")
            assert d is not None
            d.allergens = None
            session.commit()
        menu = client.get("/api/restaurants/R001/menu", headers=headers).json()["dishes"]
        assert all(item["id"] != "D0001" for item in menu)

        # Checkpoint 2: Cart add rejects missing allergen info (fail closed).
        add_missing = client.post("/api/cart/items", headers=headers, json={"dish_id": "D0001", "quantity": 1})
        assert add_missing.status_code == 422
        assert add_missing.json()["code"] == "ALLERGEN_INFO_MISSING"

        # Restore allergens -> add -> Checkpoint 3: update fails when allergen added.
        with get_session_factory()() as session:
            d = session.get(Dish, "D0001")
            assert d is not None
            d.allergens = []
            session.commit()
        assert client.post("/api/cart/items", headers=headers, json={"dish_id": "D0001", "quantity": 1}).status_code == 200

        with get_session_factory()() as session:
            d = session.get(Dish, "D0001")
            assert d is not None
            d.allergens = ["peanut"]
            session.commit()
        upd_blocked = client.put("/api/cart/items/D0001", headers=headers, json={"quantity": 2})
        assert upd_blocked.status_code == 422
        assert upd_blocked.json()["code"] == "ALLERGEN_VIOLATION"

        # Checkpoint 4: Preview rejects compromised cart item.
        prev_blocked = client.post("/api/orders/preview", headers=headers, json={})
        assert prev_blocked.status_code == 409
        assert prev_blocked.json()["code"] == "CART_VALIDATION_FAILED"

        # Restore allergens -> valid preview -> Checkpoint 5: placement rejects post-preview mutation!
        with get_session_factory()() as session:
            d = session.get(Dish, "D0001")
            assert d is not None
            d.allergens = []
            session.commit()
        preview = client.post("/api/orders/preview", headers=headers, json={}).json()
        cid = preview["confirmation_id"]

        # 5a) Dish allergen changes after preview -> placement blocked.
        with get_session_factory()() as session:
            d = session.get(Dish, "D0001")
            assert d is not None
            d.allergens = ["peanut"]
            session.commit()
        assert client.post("/api/orders", headers=headers, json={"confirmation_id": cid}).status_code == 409

        # 5b) Restaurant closes after preview -> placement blocked.
        with get_session_factory()() as session:
            d = session.get(Dish, "D0001")
            r = session.get(Restaurant, "R001")
            assert d is not None and r is not None
            d.allergens = []
            r.is_open = False
            session.commit()
        assert client.post("/api/orders", headers=headers, json={"confirmation_id": cid}).status_code == 409

        # 5c) Dish becomes unavailable after preview -> placement blocked.
        with get_session_factory()() as session:
            d = session.get(Dish, "D0001")
            r = session.get(Restaurant, "R001")
            assert d is not None and r is not None
            r.is_open = True
            d.is_available = False
            session.commit()
        assert client.post("/api/orders", headers=headers, json={"confirmation_id": cid}).status_code == 409

        # 5d) Price changes after preview -> placement blocked.
        with get_session_factory()() as session:
            d = session.get(Dish, "D0001")
            assert d is not None
            d.is_available = True
            d.price = orig_price + 50
            session.commit()
        assert client.post("/api/orders", headers=headers, json={"confirmation_id": cid}).status_code == 409
    finally:
        with get_session_factory()() as session:
            d = session.get(Dish, "D0001")
            r = session.get(Restaurant, "R001")
            if d is not None:
                d.allergens = orig_allergens
                d.price = orig_price
                d.is_available = orig_avail
            if r is not None:
                r.is_open = orig_open
            session.commit()


def test_budget_enforcement_includes_configured_fees_and_tax(safety_env) -> None:
    client, settings, make_user = safety_env
    fee_settings = settings.model_copy(
        update={"delivery_fee_inr": Decimal(40), "platform_fee_inr": Decimal(10), "tax_rate_percent": Decimal(5)}
    )
    client.app.dependency_overrides[get_settings] = lambda: fee_settings
    _uid, headers = make_user(diet="veg", allergens=[], budget=360)

    # D0001 subtotal = ₹343 (under ₹360), BUT total = 343 + 40 + 10 + round_half_up(17.15) = 343 + 40 + 10 + 17 = ₹410 > ₹360!
    client.post("/api/cart/items", headers=headers, json={"dish_id": "D0001", "quantity": 1})
    prev = client.post("/api/orders/preview", headers=headers, json={})
    assert prev.status_code == 200
    body = prev.json()
    assert body["pricing"]["subtotal"] == "343"
    assert body["pricing"]["delivery_fee"] == "40"
    assert body["pricing"]["platform_fee"] == "10"
    assert body["pricing"]["tax"] == "17"
    assert body["pricing"]["total"] == "410"
    assert body["within_budget"] is False
    assert body["budget_exceeded_by"] == "50"
    assert any("exceeds budget" in w for w in body["warnings"])


def test_conflicting_api_override_fields_rejected_with_422(safety_env) -> None:
    client, _settings, make_user = safety_env
    _uid, headers = make_user(diet="veg", allergens=["peanut"])

    assert (
        client.post(
            "/api/cart/items",
            headers=headers,
            json={"dish_id": "D0001", "quantity": 1, "ignore_allergens": True},
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/orders/preview",
            headers=headers,
            json={"bypass_confirmation": True},
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/orders",
            headers=headers,
            json={"confirmation_id": "x" * 24, "override_diet": "nonveg"},
        ).status_code
        == 422
    )
