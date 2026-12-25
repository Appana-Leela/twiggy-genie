"""User-owned shopping cart REST routes."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.dependencies.auth import get_current_user
from app.core.config import Settings, get_settings
from app.core.database import get_db
from app.core.security import UserContext
from app.schemas.commerce import CartItemAddRequest, CartItemUpdateRequest, CartSchema
from app.services.cart_service import CartService

router = APIRouter(prefix="/api/cart", tags=["cart"])


@router.get("", response_model=CartSchema)
def view_cart(
    current_user: Annotated[UserContext, Depends(get_current_user)],
    session: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> CartSchema:
    return CartService(session, settings).get_cart(user_id=current_user.user_id)


@router.post("/items", response_model=CartSchema)
def add_cart_item(
    payload: CartItemAddRequest,
    current_user: Annotated[UserContext, Depends(get_current_user)],
    session: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> CartSchema:
    return CartService(session, settings).add_item(
        user_id=current_user.user_id,
        dish_id=payload.dish_id,
        quantity=payload.quantity,
    )


@router.put("/items/{dish_id}", response_model=CartSchema)
def update_cart_item(
    dish_id: str,
    payload: CartItemUpdateRequest,
    current_user: Annotated[UserContext, Depends(get_current_user)],
    session: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> CartSchema:
    return CartService(session, settings).update_item_quantity(
        user_id=current_user.user_id,
        dish_id=dish_id,
        quantity=payload.quantity,
    )


@router.delete("/items/{dish_id}", response_model=CartSchema)
def remove_cart_item(
    dish_id: str,
    current_user: Annotated[UserContext, Depends(get_current_user)],
    session: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> CartSchema:
    return CartService(session, settings).remove_item(
        user_id=current_user.user_id,
        dish_id=dish_id,
    )


@router.delete("", response_model=CartSchema)
def clear_cart(
    current_user: Annotated[UserContext, Depends(get_current_user)],
    session: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> CartSchema:
    return CartService(session, settings).clear_cart(user_id=current_user.user_id)
