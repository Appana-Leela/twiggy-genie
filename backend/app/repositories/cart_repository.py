"""Cart repository with explicit user_id ownership and confirmation invalidation."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session, selectinload

from app.models.cart import Cart, CartItem
from app.models.order import OrderConfirmation


class CartRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def get_active_cart(
        self,
        *,
        user_id: uuid.UUID,
        for_update: bool = False,
    ) -> Cart | None:
        stmt = (
            select(Cart)
            .where(Cart.user_id == user_id, Cart.status == "ACTIVE")
            .options(selectinload(Cart.items))
        )
        if for_update:
            stmt = stmt.with_for_update()
        return self.session.scalar(stmt)

    def get_or_create_active_cart(self, *, user_id: uuid.UUID) -> Cart:
        cart = self.get_active_cart(user_id=user_id, for_update=True)
        if cart is not None:
            return cart
        cart = Cart(user_id=user_id, restaurant_id=None, version=1, status="ACTIVE")
        self.session.add(cart)
        self.session.flush()
        return cart

    def get_item(self, *, cart_id: uuid.UUID, dish_id: str) -> CartItem | None:
        return self.session.scalar(
            select(CartItem).where(CartItem.cart_id == cart_id, CartItem.dish_id == dish_id)
        )

    def add_item(
        self,
        *,
        cart: Cart,
        dish_id: str,
        quantity: int,
        unit_price: int,
    ) -> CartItem:
        item = CartItem(
            cart_id=cart.id,
            dish_id=dish_id,
            quantity=quantity,
            unit_price_snapshot=unit_price,
        )
        self.session.add(item)
        self.session.flush()
        return item

    def delete_item(self, *, cart: Cart, dish_id: str) -> bool:
        result = self.session.execute(
            delete(CartItem).where(CartItem.cart_id == cart.id, CartItem.dish_id == dish_id)
        )
        return bool(result.rowcount and result.rowcount > 0)

    def clear_items(self, *, cart: Cart) -> None:
        self.session.execute(delete(CartItem).where(CartItem.cart_id == cart.id))
        cart.restaurant_id = None
        self.session.flush()

    def bump_version_and_invalidate_confirmations(
        self,
        *,
        user_id: uuid.UUID,
        cart: Cart,
    ) -> None:
        """Increment cart version and invalidate all unconsumed confirmations for this cart."""
        cart.version += 1
        now = datetime.now(UTC)
        self.session.execute(
            update(OrderConfirmation)
            .where(
                OrderConfirmation.user_id == user_id,
                OrderConfirmation.cart_id == cart.id,
                OrderConfirmation.consumed_at.is_(None),
                OrderConfirmation.invalidated_at.is_(None),
            )
            .values(invalidated_at=now)
        )
        self.session.flush()
