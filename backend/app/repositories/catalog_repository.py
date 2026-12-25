"""Catalog repository for restaurants and dishes (read-only public dataset)."""

from __future__ import annotations

from sqlalchemy import exists, or_, select
from sqlalchemy.orm import Session

from app.models.catalog import Dish, Restaurant


class CatalogRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def list_restaurants(
        self,
        *,
        query: str | None = None,
        city: str | None = None,
        cuisine: str | None = None,
        veg_only: bool = False,
        max_price_band: int | None = None,
        min_rating: float | None = None,
        open_only: bool = False,
    ) -> list[Restaurant]:
        stmt = select(Restaurant)
        if city:
            stmt = stmt.where(Restaurant.city.ilike(city.strip()))
        if cuisine:
            stmt = stmt.where(Restaurant.cuisine.ilike(f"%{cuisine.strip()}%"))
        if query:
            pattern = f"%{query.strip()}%"
            stmt = stmt.where(
                or_(
                    Restaurant.name.ilike(pattern),
                    Restaurant.cuisine.ilike(pattern),
                    Restaurant.description.ilike(pattern),
                    exists(
                        select(1).where(
                            Dish.restaurant_id == Restaurant.id,
                            Dish.name.ilike(pattern),
                        )
                    ),
                )
            )
        if max_price_band is not None:
            stmt = stmt.where(Restaurant.price_band <= max_price_band)
        if min_rating is not None:
            stmt = stmt.where(Restaurant.rating >= min_rating)
        if open_only:
            stmt = stmt.where(Restaurant.is_open.is_(True))
        if veg_only:
            stmt = stmt.where(
                exists(
                    select(1).where(
                        Dish.restaurant_id == Restaurant.id,
                        Dish.veg_type == "veg",
                    )
                )
            )
        stmt = stmt.order_by(Restaurant.is_open.desc(), Restaurant.rating.desc(), Restaurant.id.asc())
        return list(self.session.scalars(stmt).all())

    def get_restaurant(self, restaurant_id: str) -> Restaurant | None:
        return self.session.scalar(select(Restaurant).where(Restaurant.id == restaurant_id))

    def list_dishes_for_restaurant(
        self,
        restaurant_id: str,
        *,
        query: str | None = None,
        veg_type: str | None = None,
        jain_only: bool = False,
        min_spice: int | None = None,
        max_spice: int | None = None,
        max_price: int | None = None,
    ) -> list[Dish]:
        stmt = select(Dish).where(Dish.restaurant_id == restaurant_id)
        if query:
            stmt = stmt.where(Dish.name.ilike(f"%{query.strip()}%"))
        if veg_type:
            stmt = stmt.where(Dish.veg_type == veg_type)
        if jain_only:
            stmt = stmt.where(Dish.jain_friendly.is_(True))
        if min_spice is not None:
            stmt = stmt.where(Dish.spice_level >= min_spice)
        if max_spice is not None:
            stmt = stmt.where(Dish.spice_level <= max_spice)
        if max_price is not None:
            stmt = stmt.where(Dish.price <= max_price)
        stmt = stmt.order_by(Dish.rating.desc(), Dish.price.asc(), Dish.id.asc())
        return list(self.session.scalars(stmt).all())

    def get_dish(self, dish_id: str) -> Dish | None:
        return self.session.scalar(select(Dish).where(Dish.id == dish_id))

    def get_dishes_by_ids(self, dish_ids: list[str]) -> dict[str, Dish]:
        if not dish_ids:
            return {}
        rows = self.session.scalars(select(Dish).where(Dish.id.in_(dish_ids))).all()
        return {d.id: d for d in rows}
