"""Integration tests verifying all 15 tables, constraints, and RLS on PostgreSQL."""

from __future__ import annotations

import pytest
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError

from app.core.database import get_engine, get_session_factory
from app.models.catalog import Dish, Restaurant

EXPECTED_TABLES: frozenset[str] = frozenset(
    {
        "users",
        "user_profiles",
        "user_addresses",
        "restaurants",
        "dishes",
        "carts",
        "cart_items",
        "orders",
        "order_items",
        "order_confirmations",
        "order_events",
        "auth_sessions",
        "conversations",
        "messages",
        "user_preferences",
    }
)


def _require_postgres() -> None:
    if get_engine() is None:
        pytest.skip("DATABASE_URL is not configured")


def test_all_15_tables_created_cleanly() -> None:
    _require_postgres()
    inspector = inspect(get_engine())
    public_tables = set(inspector.get_table_names(schema="public"))
    missing = EXPECTED_TABLES - public_tables
    assert not missing, f"Missing tables: {sorted(missing)}"
    assert "alembic_version" in public_tables


def test_rls_enabled_on_all_15_tables() -> None:
    _require_postgres()
    with get_engine().connect() as conn:
        rows = conn.execute(
            text(
                "SELECT tablename, rowsecurity "
                "FROM pg_tables WHERE schemaname = 'public'"
            )
        ).fetchall()
    rls_map = {row[0]: bool(row[1]) for row in rows}
    for table in EXPECTED_TABLES:
        assert rls_map.get(table) is True, f"RLS is not enabled on {table}"


def test_supabase_rls_policies_installed() -> None:
    _require_postgres()
    with get_engine().connect() as conn:
        has_auth_uid = conn.execute(
            text(
                "SELECT EXISTS (SELECT 1 FROM pg_proc p "
                "JOIN pg_namespace n ON n.oid = p.pronamespace "
                "WHERE n.nspname = 'auth' AND p.proname = 'uid')"
            )
        ).scalar_one()
        if not has_auth_uid:
            pytest.skip("Plain PostgreSQL without Supabase auth.uid()")

        policies = conn.execute(
            text("SELECT tablename, policyname, cmd FROM pg_policies WHERE schemaname = 'public'")
        ).fetchall()

    by_table: dict[str, list[tuple[str, str]]] = {}
    for tablename, policyname, cmd in policies:
        by_table.setdefault(tablename, []).append((policyname, cmd))

    # Every table must have at least one policy.
    for table in EXPECTED_TABLES:
        assert by_table.get(table), f"No RLS policies defined for {table}"

    # Catalog tables must be SELECT-only for clients.
    for catalog_table in ("restaurants", "dishes"):
        assert {cmd for _, cmd in by_table[catalog_table]} == {"SELECT"}

    # Backend-managed sensitive tables must never allow client INSERT/UPDATE/DELETE via PostgREST.
    for ro_table in (
        "users",
        "carts",
        "cart_items",
        "orders",
        "order_items",
        "order_confirmations",
        "order_events",
        "auth_sessions",
        "messages",
    ):
        assert {cmd for _, cmd in by_table[ro_table]} == {"SELECT"}, (
            f"Unexpected write policy on {ro_table}: {by_table[ro_table]}"
        )


def test_db_constraints_reject_invalid_values() -> None:
    _require_postgres()
    session_factory = get_session_factory()
    with session_factory() as session:
        bad_dish = Dish(
            id="DTST9999",
            restaurant_id="R001",
            name="Invalid Jain Chicken",
            veg_type="nonveg",
            jain_friendly=True,
            spice_level=2,
            allergens=[],
            price=100,
            prep_minutes=10,
            rating=4.0,
        )
        session.add(bad_dish)
        with pytest.raises(IntegrityError):
            session.flush()
        session.rollback()

        bad_rest = Restaurant(
            id="RTST999",
            name="Bad Spice Band",
            city="Bengaluru",
            cuisine="Healthy",
            description="Test",
            lat=12.9,
            lng=77.5,
            rating=4.0,
            open_hours="10:00-23:00",
            is_open=True,
            price_band=9,
        )
        session.add(bad_rest)
        with pytest.raises(IntegrityError):
            session.flush()
        session.rollback()

        # spice_level must be 0..5 (430 dataset dishes genuinely have spice_level == 0).
        for invalid_spice in (-1, 6):
            bad_spice = Dish(
                id=f"DSPC{invalid_spice}",
                restaurant_id="R001",
                name="Out of range spice",
                veg_type="veg",
                jain_friendly=False,
                spice_level=invalid_spice,
                allergens=[],
                price=100,
                prep_minutes=10,
                rating=4.0,
            )
            session.add(bad_spice)
            with pytest.raises(IntegrityError):
                session.flush()
            session.rollback()
