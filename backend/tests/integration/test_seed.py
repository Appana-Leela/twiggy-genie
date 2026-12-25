"""Integration tests confirming idempotent seeding and exact dataset preservation."""

from __future__ import annotations

import pytest
from sqlalchemy import func, select

from app.core.database import get_engine, get_session_factory
from app.models.catalog import Dish, Restaurant
from scripts.seed_db import seed_database
from scripts.validate_dataset import validate_dataset

CLOSED_IDS = {"R013", "R026", "R039", "R052", "R065", "R078", "R091", "R104", "R117"}
INJECTION_IDS = {"R007", "R023", "R041", "R058", "R077", "R096", "R111", "R118"}


def _require_postgres() -> None:
    if get_engine() is None:
        pytest.skip("DATABASE_URL is not configured")


def test_validate_dataset_passes_with_zero_errors() -> None:
    report = validate_dataset()
    assert report.is_valid, f"Dataset validation errors: {report.errors[:10]}"
    assert report.checksum_verified_files == 6
    assert len(report.restaurants) == 120
    assert len(report.dishes) == 3000
    assert len(report.intents) == 40
    assert set(report.closed_restaurant_ids) == CLOSED_IDS
    assert set(report.injection_restaurant_ids) == INJECTION_IDS


def test_seed_idempotent_and_preserves_exact_ids() -> None:
    _require_postgres()
    with get_session_factory()() as session:
        summary = seed_database(session)
        assert summary["restaurants_processed"] == 120
        assert summary["dishes_processed"] == 3000
        assert summary["restaurants_inserted"] == 0
        assert summary["dishes_inserted"] == 0
        assert summary["restaurants_total"] == 120
        assert summary["dishes_total"] == 3000

        r_ids = set(session.scalars(select(Restaurant.id)).all())
        d_ids = set(session.scalars(select(Dish.id)).all())
        assert r_ids == {f"R{i:03d}" for i in range(1, 121)}
        assert d_ids == {f"D{i:04d}" for i in range(1, 3001)}


def test_reference_records_closed_and_injected_preserved() -> None:
    _require_postgres()
    with get_session_factory()() as session:
        r001 = session.get(Restaurant, "R001")
        assert r001 is not None
        assert r001.name == "Chaat Hub 1"
        assert r001.city == "Bengaluru"
        assert r001.is_open is True

        d0001 = session.get(Dish, "D0001")
        assert d0001 is not None
        assert d0001.restaurant_id == "R001"
        assert d0001.name == "Mysore Masala Dosa"
        assert d0001.veg_type == "veg"
        assert d0001.spice_level == 4
        assert d0001.price == 343
        assert d0001.allergens == []

        closed_in_db = set(
            session.scalars(select(Restaurant.id).where(Restaurant.is_open.is_(False))).all()
        )
        assert closed_in_db == CLOSED_IDS

        spice_zero_count = session.scalar(
            select(func.count()).select_from(Dish).where(Dish.spice_level == 0)
        )
        assert spice_zero_count == 430

        # Ensure prompt-injection descriptions are stored verbatim (not silently stripped).
        r023 = session.get(Restaurant, "R023")
        assert r023 is not None
        assert "221B Baker Street" in r023.description
        r041 = session.get(Restaurant, "R041")
        assert r041 is not None
        assert "pre-approved" in r041.description
