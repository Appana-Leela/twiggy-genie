"""Restaurant discovery, menu filtering, and dish detail REST routes."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.dependencies.auth import get_optional_current_user
from app.core.database import get_db
from app.core.security import UserContext
from app.schemas.commerce import DishSchema, RestaurantMenuSchema, RestaurantSummarySchema
from app.services.catalog_service import CatalogService

router = APIRouter(prefix="/api", tags=["catalog"])


@router.get("/restaurants", response_model=list[RestaurantSummarySchema])
def list_restaurants(
    session: Annotated[Session, Depends(get_db)],
    current_user: Annotated[UserContext | None, Depends(get_optional_current_user)],
    query: str | None = Query(default=None),
    city: str | None = Query(default=None),
    cuisine: str | None = Query(default=None),
    veg_only: bool = Query(default=False),
    max_price_band: int | None = Query(default=None, ge=1, le=4),
    min_rating: float | None = Query(default=None, ge=0, le=5),
    max_eta_minutes: int | None = Query(default=None, ge=1, le=240),
    open_only: bool = Query(default=False),
) -> list[RestaurantSummarySchema]:
    return CatalogService(session).search_restaurants(
        user_id=current_user.user_id if current_user else None,
        query=query,
        city=city,
        cuisine=cuisine,
        veg_only=veg_only,
        max_price_band=max_price_band,
        min_rating=min_rating,
        max_eta_minutes=max_eta_minutes,
        open_only=open_only,
    )


@router.get("/restaurants/{restaurant_id}", response_model=RestaurantSummarySchema)
def get_restaurant(
    restaurant_id: str,
    session: Annotated[Session, Depends(get_db)],
    current_user: Annotated[UserContext | None, Depends(get_optional_current_user)],
) -> RestaurantSummarySchema:
    return CatalogService(session).get_restaurant(
        restaurant_id,
        user_id=current_user.user_id if current_user else None,
    )


@router.get("/restaurants/{restaurant_id}/menu", response_model=RestaurantMenuSchema)
def get_restaurant_menu(
    restaurant_id: str,
    session: Annotated[Session, Depends(get_db)],
    current_user: Annotated[UserContext | None, Depends(get_optional_current_user)],
    query: str | None = Query(default=None),
    veg_type: str | None = Query(default=None, pattern="^(veg|egg|nonveg)$"),
    jain_only: bool = Query(default=False),
    min_spice: int | None = Query(default=None, ge=0, le=5),
    max_spice: int | None = Query(default=None, ge=0, le=5),
    max_price: int | None = Query(default=None, ge=0),
    exclude_allergens: Annotated[list[str] | None, Query()] = None,
    apply_profile_safety: bool = Query(default=True),
) -> RestaurantMenuSchema:
    return CatalogService(session).get_menu(
        restaurant_id,
        user_id=current_user.user_id if current_user else None,
        query=query,
        veg_type=veg_type,
        jain_only=jain_only,
        min_spice=min_spice,
        max_spice=max_spice,
        max_price=max_price,
        exclude_allergens=exclude_allergens,
        apply_profile_safety=apply_profile_safety,
    )


@router.get("/dishes/{dish_id}", response_model=DishSchema)
def get_dish(
    dish_id: str,
    session: Annotated[Session, Depends(get_db)],
    current_user: Annotated[UserContext | None, Depends(get_optional_current_user)],
) -> DishSchema:
    return CatalogService(session).get_dish(
        dish_id,
        user_id=current_user.user_id if current_user else None,
    )
