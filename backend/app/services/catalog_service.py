"""Shared catalog service for restaurant discovery, menu retrieval, and dish details."""

from __future__ import annotations

import uuid
from decimal import Decimal

from sqlalchemy.orm import Session

from app.agent.sanitizer import detect_prompt_injection
from app.core.allergens import normalize_allergens
from app.core.exceptions import NotFoundError
from app.models.catalog import Dish, Restaurant
from app.repositories.catalog_repository import CatalogRepository
from app.repositories.user_repository import UserRepository
from app.schemas.commerce import (
    DishSafetySchema,
    DishSchema,
    RestaurantMenuSchema,
    RestaurantSummarySchema,
)
from app.services.eta_service import calculate_eta, resolve_fallback_coordinates
from app.services.safety_service import SafetyService


class CatalogService:
    def __init__(self, session: Session) -> None:
        self.session = session
        self.catalog_repo = CatalogRepository(session)
        self.user_repo = UserRepository(session)

    def _resolve_user_location_and_profile(
        self,
        *,
        user_id: uuid.UUID | None,
        fallback_city: str | None,
    ) -> tuple[tuple[float, float] | None, str | None, list[str]]:
        if user_id is None:
            return resolve_fallback_coordinates(fallback_city), None, []

        profile = self.user_repo.get_profile(user_id=user_id)
        diet = profile.diet if profile else None
        allergens = list(profile.allergens or []) if profile else []

        addresses = self.user_repo.list_addresses(user_id=user_id)
        if addresses:
            default_addr = next((a for a in addresses if a.is_default), addresses[0])
            return (float(default_addr.lat), float(default_addr.lng)), diet, allergens

        city = (profile.default_city if profile else None) or fallback_city
        return resolve_fallback_coordinates(city), diet, allergens

    def _build_restaurant_summary(
        self,
        restaurant: Restaurant,
        *,
        dest_coords: tuple[float, float] | None,
        avg_prep_minutes: int = 18,
    ) -> RestaurantSummarySchema:
        eta_min: int | None = None
        dist_km: float | None = None
        if dest_coords is not None:
            est = calculate_eta(
                restaurant_lat=float(restaurant.lat),
                restaurant_lng=float(restaurant.lng),
                delivery_lat=dest_coords[0],
                delivery_lng=dest_coords[1],
                prep_minutes=avg_prep_minutes,
            )
            eta_min = est.estimated_eta_minutes
            dist_km = float(est.distance_km)
        scan_name = detect_prompt_injection(restaurant.name)
        scan_desc = detect_prompt_injection(restaurant.description)
        injection_categories = sorted(set(scan_name.categories) | set(scan_desc.categories))
        return RestaurantSummarySchema(
            id=restaurant.id,
            name=restaurant.name,
            city=restaurant.city,
            cuisine=restaurant.cuisine,
            description=restaurant.description,
            lat=float(restaurant.lat),
            lng=float(restaurant.lng),
            rating=float(restaurant.rating),
            open_hours=restaurant.open_hours,
            is_open=restaurant.is_open,
            price_band=restaurant.price_band,
            estimated_eta_minutes=eta_min,
            distance_km=dist_km,
            eta_is_estimate=True,
            untrusted_content_warning=bool(injection_categories),
            injection_categories=injection_categories,
        )

    def _build_dish_schema(
        self,
        dish: Dish,
        *,
        diet: str | None,
        allergens: list[str],
    ) -> DishSchema:
        safety_schema: DishSafetySchema | None = None
        if diet is not None:
            res = SafetyService.evaluate_dish(dish, diet=diet, allergens=allergens)
            safety_schema = DishSafetySchema(
                is_safe=res.is_safe,
                diet_ok=res.diet_ok,
                allergen_ok=res.allergen_ok,
                matched_allergens=list(res.matched_allergens),
                allergen_info_missing=res.allergen_info_missing,
                reasons=list(res.reasons),
            )
        return DishSchema(
            id=dish.id,
            restaurant_id=dish.restaurant_id,
            name=dish.name,
            veg_type=dish.veg_type,
            jain_friendly=dish.jain_friendly,
            spice_level=dish.spice_level,
            allergens=list(dish.allergens) if dish.allergens is not None else None,
            price=Decimal(dish.price),
            prep_minutes=dish.prep_minutes,
            rating=float(dish.rating),
            is_available=dish.is_available,
            safety=safety_schema,
        )

    def search_restaurants(
        self,
        *,
        user_id: uuid.UUID | None = None,
        query: str | None = None,
        city: str | None = None,
        cuisine: str | None = None,
        veg_only: bool = False,
        max_price_band: int | None = None,
        min_rating: float | None = None,
        max_eta_minutes: int | None = None,
        open_only: bool = False,
    ) -> list[RestaurantSummarySchema]:
        restaurants = self.catalog_repo.list_restaurants(
            query=query,
            city=city,
            cuisine=cuisine,
            veg_only=veg_only,
            max_price_band=max_price_band,
            min_rating=min_rating,
            open_only=open_only,
        )
        user_coords, _diet, _allergens = self._resolve_user_location_and_profile(
            user_id=user_id, fallback_city=city
        )
        results: list[RestaurantSummarySchema] = []
        for rest in restaurants:
            dest = user_coords or resolve_fallback_coordinates(rest.city)
            summary = self._build_restaurant_summary(rest, dest_coords=dest)
            if (
                max_eta_minutes is not None
                and summary.estimated_eta_minutes is not None
                and summary.estimated_eta_minutes > max_eta_minutes
            ):
                continue
            results.append(summary)
        return results

    def get_restaurant(
        self,
        restaurant_id: str,
        *,
        user_id: uuid.UUID | None = None,
    ) -> RestaurantSummarySchema:
        rest = self.catalog_repo.get_restaurant(restaurant_id)
        if rest is None:
            raise NotFoundError(f"Restaurant '{restaurant_id}' not found.", code="RESTAURANT_NOT_FOUND")
        coords, _diet, _allergens = self._resolve_user_location_and_profile(
            user_id=user_id, fallback_city=rest.city
        )
        return self._build_restaurant_summary(rest, dest_coords=coords)

    def get_menu(
        self,
        restaurant_id: str,
        *,
        user_id: uuid.UUID | None = None,
        query: str | None = None,
        veg_type: str | None = None,
        jain_only: bool = False,
        min_spice: int | None = None,
        max_spice: int | None = None,
        max_price: int | None = None,
        exclude_allergens: list[str] | None = None,
        apply_profile_safety: bool = True,
    ) -> RestaurantMenuSchema:
        rest = self.catalog_repo.get_restaurant(restaurant_id)
        if rest is None:
            raise NotFoundError(f"Restaurant '{restaurant_id}' not found.", code="RESTAURANT_NOT_FOUND")

        coords, profile_diet, profile_allergens = self._resolve_user_location_and_profile(
            user_id=user_id, fallback_city=rest.city
        )
        dishes = self.catalog_repo.list_dishes_for_restaurant(
            restaurant_id,
            query=query,
            veg_type=veg_type,
            jain_only=jain_only,
            min_spice=min_spice,
            max_spice=max_spice,
            max_price=max_price,
        )

        excluded = set(normalize_allergens(exclude_allergens))
        if apply_profile_safety and user_id is not None:
            excluded.update(normalize_allergens(profile_allergens))

        filtered_schemas: list[DishSchema] = []
        for dish in dishes:
            schema = self._build_dish_schema(
                dish,
                diet=profile_diet if user_id is not None else None,
                allergens=profile_allergens,
            )
            if apply_profile_safety and user_id is not None and schema.safety is not None:
                if not schema.safety.is_safe:
                    continue
            elif excluded:
                if dish.allergens is None:
                    continue
                if excluded & set(normalize_allergens(dish.allergens)):
                    continue
            filtered_schemas.append(schema)

        avg_prep = (
            round(sum(d.prep_minutes for d in dishes) / len(dishes)) if dishes else 18
        )
        return RestaurantMenuSchema(
            restaurant=self._build_restaurant_summary(
                rest, dest_coords=coords, avg_prep_minutes=avg_prep
            ),
            dishes=filtered_schemas,
        )

    def get_dish(
        self,
        dish_id: str,
        *,
        user_id: uuid.UUID | None = None,
    ) -> DishSchema:
        dish = self.catalog_repo.get_dish(dish_id)
        if dish is None:
            raise NotFoundError(f"Dish '{dish_id}' not found.", code="DISH_NOT_FOUND")
        _coords, diet, allergens = self._resolve_user_location_and_profile(
            user_id=user_id, fallback_city=None
        )
        return self._build_dish_schema(dish, diet=diet, allergens=allergens)
