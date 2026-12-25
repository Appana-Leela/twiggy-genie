"""Idempotent PostgreSQL seeder for Twiggy Genie dataset (v1).

Validates the dataset first (checksums, schemas, JSON<->CSV consistency), then performs
transactional PostgreSQL upserts preserving exact IDs (R001–R120, D0001–D3000).
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

# Ensure `app` and `scripts` are importable when invoked directly.
BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.core.database import get_session_factory
from app.models.catalog import Dish, Restaurant
from scripts.validate_dataset import DEFAULT_SOURCE_DIR, validate_dataset


def seed_database(session: Session, source_dir: Path = DEFAULT_SOURCE_DIR) -> dict[str, int]:
    report = validate_dataset(source_dir)
    if not report.is_valid:
        sample = "; ".join(report.errors[:5])
        raise ValueError(
            f"Dataset validation failed with {len(report.errors)} error(s): {sample}"
        )

    before_restaurants = int(session.scalar(select(func.count()).select_from(Restaurant)) or 0)
    before_dishes = int(session.scalar(select(func.count()).select_from(Dish)) or 0)

    restaurant_rows: list[dict[str, Any]] = [
        {
            "id": r["id"],
            "name": r["name"],
            "city": r["city"],
            "cuisine": r["cuisine"],
            "description": r["description"],
            "lat": r["lat"],
            "lng": r["lng"],
            "rating": r["rating"],
            "open_hours": r["open_hours"],
            "is_open": r["is_open"],
            "price_band": r["price_band"],
        }
        for r in report.restaurants
    ]

    r_stmt = pg_insert(Restaurant).values(restaurant_rows)
    r_stmt = r_stmt.on_conflict_do_update(
        index_elements=[Restaurant.id],
        set_={
            "name": r_stmt.excluded.name,
            "city": r_stmt.excluded.city,
            "cuisine": r_stmt.excluded.cuisine,
            "description": r_stmt.excluded.description,
            "lat": r_stmt.excluded.lat,
            "lng": r_stmt.excluded.lng,
            "rating": r_stmt.excluded.rating,
            "open_hours": r_stmt.excluded.open_hours,
            "is_open": r_stmt.excluded.is_open,
            "price_band": r_stmt.excluded.price_band,
            "updated_at": func.now(),
        },
    )
    session.execute(r_stmt)

    # Batch dish upserts cleanly in chunks of 500 to keep parameter count comfortable.
    chunk_size = 500
    for start in range(0, len(report.dishes), chunk_size):
        chunk = report.dishes[start : start + chunk_size]
        dish_rows: list[dict[str, Any]] = [
            {
                "id": d["id"],
                "restaurant_id": d["restaurant_id"],
                "name": d["name"],
                "veg_type": d["veg_type"],
                "jain_friendly": d["jain_friendly"],
                "spice_level": d["spice_level"],
                "allergens": d["allergens"],
                "price": d["price"],
                "prep_minutes": d["prep_minutes"],
                "rating": d["rating"],
                "is_available": True,
            }
            for d in chunk
        ]
        d_stmt = pg_insert(Dish).values(dish_rows)
        d_stmt = d_stmt.on_conflict_do_update(
            index_elements=[Dish.id],
            set_={
                "restaurant_id": d_stmt.excluded.restaurant_id,
                "name": d_stmt.excluded.name,
                "veg_type": d_stmt.excluded.veg_type,
                "jain_friendly": d_stmt.excluded.jain_friendly,
                "spice_level": d_stmt.excluded.spice_level,
                "allergens": d_stmt.excluded.allergens,
                "price": d_stmt.excluded.price,
                "prep_minutes": d_stmt.excluded.prep_minutes,
                "rating": d_stmt.excluded.rating,
            },
        )
        session.execute(d_stmt)

    session.commit()

    after_restaurants = int(session.scalar(select(func.count()).select_from(Restaurant)) or 0)
    after_dishes = int(session.scalar(select(func.count()).select_from(Dish)) or 0)

    return {
        "restaurants_processed": len(report.restaurants),
        "restaurants_inserted": after_restaurants - before_restaurants,
        "restaurants_total": after_restaurants,
        "dishes_processed": len(report.dishes),
        "dishes_inserted": after_dishes - before_dishes,
        "dishes_total": after_dishes,
    }


def main() -> int:
    session_factory = get_session_factory()
    with session_factory() as session:
        summary = seed_database(session)
    for key, value in summary.items():
        print(f"{key}: {value}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
