"""Order and confirmation repository enforcing explicit user_id ownership."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.models.order import Order, OrderConfirmation, OrderEvent, OrderItem


class OrderRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def create_confirmation(
        self,
        *,
        token_hash: str,
        user_id: uuid.UUID,
        cart_id: uuid.UUID,
        cart_version: int,
        cart_snapshot_hash: str,
        subtotal: int,
        delivery_fee: int,
        platform_fee: int,
        tax: int,
        total: int,
        requires_high_value_confirm: bool,
        expires_at: datetime,
    ) -> OrderConfirmation:
        record = OrderConfirmation(
            token_hash=token_hash,
            user_id=user_id,
            cart_id=cart_id,
            cart_version=cart_version,
            cart_snapshot_hash=cart_snapshot_hash,
            subtotal=subtotal,
            delivery_fee=delivery_fee,
            platform_fee=platform_fee,
            tax=tax,
            total=total,
            requires_high_value_confirm=requires_high_value_confirm,
            expires_at=expires_at,
        )
        self.session.add(record)
        self.session.flush()
        return record

    def get_confirmation_by_token_hash(
        self,
        *,
        user_id: uuid.UUID,
        token_hash: str,
        for_update: bool = False,
    ) -> OrderConfirmation | None:
        stmt = select(OrderConfirmation).where(
            OrderConfirmation.token_hash == token_hash,
            OrderConfirmation.user_id == user_id,
        )
        if for_update:
            stmt = stmt.with_for_update()
        return self.session.scalar(stmt)

    def get_confirmation_by_id(
        self,
        *,
        user_id: uuid.UUID,
        confirmation_record_id: uuid.UUID,
        for_update: bool = False,
    ) -> OrderConfirmation | None:
        stmt = select(OrderConfirmation).where(
            OrderConfirmation.id == confirmation_record_id,
            OrderConfirmation.user_id == user_id,
        )
        if for_update:
            stmt = stmt.with_for_update()
        return self.session.scalar(stmt)

    def create_order(
        self,
        *,
        order_number: str,
        user_id: uuid.UUID,
        restaurant_id: str,
        delivery_address_id: uuid.UUID | None,
        delivery_address_snapshot: dict[str, Any],
        subtotal: int,
        delivery_fee: int,
        platform_fee: int,
        tax: int,
        total: int,
        pricing_policy_snapshot: dict[str, Any],
        estimated_eta_minutes: int,
        distance_km: Any,
        confirmation_id: uuid.UUID,
        next_transition_at: datetime,
    ) -> Order:
        order = Order(
            order_number=order_number,
            user_id=user_id,
            restaurant_id=restaurant_id,
            delivery_address_id=delivery_address_id,
            delivery_address_snapshot=delivery_address_snapshot,
            status="PLACED",
            subtotal=subtotal,
            delivery_fee=delivery_fee,
            platform_fee=platform_fee,
            tax=tax,
            total=total,
            pricing_policy_snapshot=pricing_policy_snapshot,
            currency="INR",
            estimated_eta_minutes=estimated_eta_minutes,
            distance_km=distance_km,
            confirmation_id=confirmation_id,
            next_transition_at=next_transition_at,
        )
        self.session.add(order)
        self.session.flush()
        return order

    def add_order_item(
        self,
        *,
        order_id: uuid.UUID,
        dish_id: str,
        dish_name_snapshot: str,
        veg_type_snapshot: str,
        allergens_snapshot: list[str],
        unit_price_snapshot: int,
        quantity: int,
        line_total: int,
    ) -> OrderItem:
        item = OrderItem(
            order_id=order_id,
            dish_id=dish_id,
            dish_name_snapshot=dish_name_snapshot,
            veg_type_snapshot=veg_type_snapshot,
            allergens_snapshot=allergens_snapshot,
            unit_price_snapshot=unit_price_snapshot,
            quantity=quantity,
            line_total=line_total,
        )
        self.session.add(item)
        self.session.flush()
        return item

    def add_event(
        self,
        *,
        order_id: uuid.UUID,
        user_id: uuid.UUID,
        from_status: str | None,
        to_status: str,
        message: str,
        metadata: dict[str, Any] | None = None,
    ) -> OrderEvent:
        event = OrderEvent(
            order_id=order_id,
            user_id=user_id,
            from_status=from_status,
            to_status=to_status,
            message=message,
            event_metadata=dict(metadata or {}),
        )
        self.session.add(event)
        self.session.flush()
        return event

    def list_orders_for_user(self, *, user_id: uuid.UUID) -> list[Order]:
        stmt = (
            select(Order)
            .where(Order.user_id == user_id)
            .options(selectinload(Order.items), selectinload(Order.events))
            .order_by(Order.created_at.desc())
        )
        return list(self.session.scalars(stmt).all())

    def get_order_for_user(
        self,
        *,
        user_id: uuid.UUID,
        order_id: uuid.UUID,
        for_update: bool = False,
    ) -> Order | None:
        stmt = (
            select(Order)
            .where(Order.id == order_id, Order.user_id == user_id)
            .options(selectinload(Order.items), selectinload(Order.events))
        )
        if for_update:
            stmt = stmt.with_for_update()
        return self.session.scalar(stmt)

    def lock_due_orders(self, *, now: datetime, limit: int = 50) -> list[Order]:
        stmt = (
            select(Order)
            .where(
                Order.status.notin_(("DELIVERED", "CANCELLED")),
                Order.next_transition_at.is_not(None),
                Order.next_transition_at <= now,
            )
            .order_by(Order.next_transition_at.asc())
            .limit(limit)
            .with_for_update(skip_locked=True)
        )
        return list(self.session.scalars(stmt).all())
