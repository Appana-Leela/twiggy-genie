"""Unit tests for deterministic Haversine ETA, Decimal pricing, and safety matrix."""

from __future__ import annotations

from decimal import Decimal

from app.core.config import PricingConfig
from app.models.catalog import Dish
from app.services.eta_service import calculate_eta, haversine_km
from app.services.safety_service import SafetyService


def test_haversine_and_eta_deterministic() -> None:
    same = calculate_eta(
        restaurant_lat=12.968,
        restaurant_lng=77.5871,
        delivery_lat=12.968,
        delivery_lng=77.5871,
        prep_minutes=15,
    )
    assert same.distance_km == Decimal("0.000")
    assert same.travel_minutes == 2
    assert same.dispatch_buffer_minutes == 3
    assert same.estimated_eta_minutes == 20
    assert same.is_estimate is True

    d1 = haversine_km(13.04221, 77.61355, 12.9680, 77.5871)
    d2 = haversine_km(13.04221, 77.61355, 12.9680, 77.5871)
    assert d1 == d2
    assert Decimal("8.0") < d1 < Decimal("9.5")


def test_diet_matrix_and_fail_closed_allergens() -> None:
    veg_jain = Dish(
        id="DT1", restaurant_id="R001", name="Plain Idli", veg_type="veg",
        jain_friendly=True, spice_level=1, allergens=[], price=120, prep_minutes=10, rating=4.0,
    )
    veg_non_jain = Dish(
        id="DT2", restaurant_id="R001", name="Masala Dosa", veg_type="veg",
        jain_friendly=False, spice_level=3, allergens=["dairy"], price=180, prep_minutes=12, rating=4.2,
    )
    egg_dish = Dish(
        id="DT3", restaurant_id="R001", name="Egg Roast", veg_type="egg",
        jain_friendly=False, spice_level=3, allergens=["egg"], price=220, prep_minutes=15, rating=4.1,
    )
    nonveg_dish = Dish(
        id="DT4", restaurant_id="R001", name="Chicken Curry", veg_type="nonveg",
        jain_friendly=False, spice_level=4, allergens=["peanut"], price=300, prep_minutes=20, rating=4.3,
    )
    missing_allergens = Dish(
        id="DT5", restaurant_id="R001", name="Mystery Dish", veg_type="veg",
        jain_friendly=True, spice_level=1, allergens=None, price=150, prep_minutes=10, rating=4.0,
    )

    assert SafetyService.evaluate_dish(veg_jain, diet="jain", allergens=[]).is_safe is True
    assert SafetyService.evaluate_dish(veg_non_jain, diet="jain", allergens=[]).is_safe is False
    assert SafetyService.evaluate_dish(veg_non_jain, diet="veg", allergens=[]).is_safe is True
    assert SafetyService.evaluate_dish(veg_non_jain, diet="veg", allergens=["milk"]).is_safe is False
    assert SafetyService.evaluate_dish(egg_dish, diet="veg", allergens=[]).is_safe is False
    assert SafetyService.evaluate_dish(egg_dish, diet="eggetarian", allergens=[]).is_safe is True
    assert SafetyService.evaluate_dish(egg_dish, diet="eggetarian", allergens=["eggs"]).is_safe is False
    assert SafetyService.evaluate_dish(nonveg_dish, diet="eggetarian", allergens=[]).is_safe is False
    assert SafetyService.evaluate_dish(nonveg_dish, diet="nonveg", allergens=[]).is_safe is True
    assert SafetyService.evaluate_dish(nonveg_dish, diet="nonveg", allergens=["peanuts"]).is_safe is False

    # Fail closed when allergen info is missing.
    res_missing = SafetyService.evaluate_dish(missing_allergens, diet="veg", allergens=["peanut"])
    assert res_missing.is_safe is False
    assert res_missing.allergen_info_missing is True


def test_decimal_pricing_rounding_exactness() -> None:
    cfg = PricingConfig(
        delivery_fee_inr=Decimal(25),
        platform_fee_inr=Decimal(5),
        tax_rate_percent=Decimal(5),
    )
    breakdown = cfg.calculate(Decimal(250))
    # 5% of 250 = 12.5 -> ROUND_HALF_UP -> 13 (Python round() would banker-round to 12!).
    assert breakdown["tax"] == 13
    assert breakdown["total"] == 293
    ok, limit, exceeded = SafetyService.check_budget(total=Decimal(293), budget_limit=Decimal(290))
    assert ok is False
    assert limit == Decimal(290)
    assert exceeded == Decimal(3)
