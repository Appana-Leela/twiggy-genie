"""Shared order service: atomic placement, tracking, history & state-validated cancellation."""

from __future__ import annotations

import secrets
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.exceptions import ConflictError, NotFoundError
from app.models.order import Order
from app.repositories.cart_repository import CartRepository
from app.repositories.order_repository import OrderRepository
from app.schemas.commerce import (
    OrderEventSchema,
    OrderItemSchema,
    OrderSchema,
    PricingBreakdownSchema,
)
from app.services.confirmation_service import ConfirmationService

CANCELLABLE_STATUSES: frozenset[str] = frozenset({"PLACED", "ACCEPTED", "PREPARING"})

NEXT_ORDER_STATUS: dict[str, str | None] = {
    "PLACED": "ACCEPTED",
    "ACCEPTED": "PREPARING",
    "PREPARING": "OUT_FOR_DELIVERY",
    "OUT_FOR_DELIVERY": "DELIVERED",
    "DELIVERED": None,
    "CANCELLED": None,
}


def _to_order_schema(order: Order) -> OrderSchema:
    policy_note = str(order.pricing_policy_snapshot.get("policy_note", ""))
    pricing = PricingBreakdownSchema(
        subtotal=Decimal(order.subtotal),
        delivery_fee=Decimal(order.delivery_fee),
        platform_fee=Decimal(order.platform_fee),
        tax=Decimal(order.tax),
        total=Decimal(order.total),
        currency=order.currency,
        policy_note=policy_note,
    )
    items = [
        OrderItemSchema(
            dish_id=it.dish_id,
            dish_name_snapshot=it.dish_name_snapshot,
            veg_type_snapshot=it.veg_type_snapshot,
            allergens_snapshot=list(it.allergens_snapshot or []),
            unit_price_snapshot=Decimal(it.unit_price_snapshot),
            quantity=it.quantity,
            line_total=Decimal(it.line_total),
        )
        for it in order.items
    ]
    events = [
        OrderEventSchema(
            from_status=ev.from_status,
            to_status=ev.to_status,
            message=ev.message,
            metadata=dict(ev.event_metadata or {}),
            created_at=ev.created_at,
        )
        for ev in sorted(order.events, key=lambda e: e.created_at)
    ]
    return OrderSchema(
        id=order.id,
        order_number=order.order_number,
        user_id=order.user_id,
        restaurant_id=order.restaurant_id,
        delivery_address_snapshot=dict(order.delivery_address_snapshot),
        status=order.status,
        pricing=pricing,
        pricing_policy_snapshot=dict(order.pricing_policy_snapshot or {}),
        estimated_eta_minutes=order.estimated_eta_minutes,
        eta_is_estimate=True,
        distance_km=Decimal(str(order.distance_km)),
        next_transition_at=order.next_transition_at,
        cancelled_reason=order.cancelled_reason,
        items=items,
        events=events,
        created_at=order.created_at,
        updated_at=order.updated_at,
    )


class OrderService:
    def __init__(self, session: Session, settings: Settings) -> None:
        self.session = session
        self.settings = settings
        self.cart_repo = CartRepository(session)
        self.order_repo = OrderRepository(session)
        self.confirm_service = ConfirmationService(session, settings)

    def place_order(
        self,
        *,
        user_id: uuid.UUID,
        confirmation_id: str,
    ) -> OrderSchema:
        record, cart_schema, addr_snap = self.confirm_service.validate_for_placement(
            user_id=user_id,
            raw_confirmation_id=confirmation_id,
        )
        cart = self.cart_repo.get_active_cart(user_id=user_id, for_update=True)
        assert cart is not None
        assert cart_schema.restaurant_id is not None
        assert cart_schema.eta is not None

        now = datetime.now(UTC)
        record.consumed_at = now
        next_transition = now + timedelta(seconds=self.settings.order_lifecycle_step_seconds)
        order_number = f"TG-{now.strftime('%Y%m%d')}-{secrets.token_hex(3).upper()}"

        addr_id_raw = addr_snap.get("id")
        delivery_address_id = uuid.UUID(addr_id_raw) if addr_id_raw else None

        order = self.order_repo.create_order(
            order_number=order_number,
            user_id=user_id,
            restaurant_id=cart_schema.restaurant_id,
            delivery_address_id=delivery_address_id,
            delivery_address_snapshot=addr_snap,
            subtotal=int(cart_schema.pricing.subtotal),
            delivery_fee=int(cart_schema.pricing.delivery_fee),
            platform_fee=int(cart_schema.pricing.platform_fee),
            tax=int(cart_schema.pricing.tax),
            total=int(cart_schema.pricing.total),
            pricing_policy_snapshot={
                "policy_note": cart_schema.pricing.policy_note,
                "currency": cart_schema.pricing.currency,
            },
            estimated_eta_minutes=cart_schema.eta.estimated_eta_minutes,
            distance_km=cart_schema.eta.distance_km,
            confirmation_id=record.id,
            next_transition_at=next_transition,
        )

        for item in cart_schema.items:
            self.order_repo.add_order_item(
                order_id=order.id,
                dish_id=item.dish_id,
                dish_name_snapshot=item.name,
                veg_type_snapshot=item.veg_type,
                allergens_snapshot=list(item.allergens or []),
                unit_price_snapshot=int(item.live_unit_price),
                quantity=item.quantity,
                line_total=int(item.line_total),
            )

        self.order_repo.add_event(
            order_id=order.id,
            user_id=user_id,
            from_status=None,
            to_status="PLACED",
            message=f"Order {order_number} placed.",
            metadata={"estimated_eta_minutes": cart_schema.eta.estimated_eta_minutes},
        )

        cart.status = "CHECKED_OUT"
        self.session.commit()

        loaded = self.order_repo.get_order_for_user(user_id=user_id, order_id=order.id)
        assert loaded is not None
        return _to_order_schema(loaded)

    def list_orders(self, *, user_id: uuid.UUID) -> list[OrderSchema]:
        orders = self.order_repo.list_orders_for_user(user_id=user_id)
        return [_to_order_schema(o) for o in orders]

    def get_order(self, *, user_id: uuid.UUID, order_id: uuid.UUID) -> OrderSchema:
        order = self.order_repo.get_order_for_user(user_id=user_id, order_id=order_id)
        if order is None:
            raise NotFoundError("Order not found.", code="ORDER_NOT_FOUND")
        return _to_order_schema(order)

    def track_order(self, *, user_id: uuid.UUID, order_id: uuid.UUID) -> OrderSchema:
        return self.get_order(user_id=user_id, order_id=order_id)

    def cancel_order(
        self,
        *,
        user_id: uuid.UUID,
        order_id: uuid.UUID,
        reason: str | None = None,
    ) -> OrderSchema:
        order = self.order_repo.get_order_for_user(
            user_id=user_id,
            order_id=order_id,
            for_update=True,
        )
        if order is None:
            raise NotFoundError("Order not found.", code="ORDER_NOT_FOUND")

        if order.status not in CANCELLABLE_STATUSES:
            raise ConflictError(
                f"Order cannot be cancelled in status '{order.status}'.",
                code="INVALID_ORDER_TRANSITION",
            )

        previous_status = order.status
        order.status = "CANCELLED"
        order.next_transition_at = None
        order.cancelled_reason = reason.strip() if reason and reason.strip() else "Cancelled by user"

        self.order_repo.add_event(
            order_id=order.id,
            user_id=user_id,
            from_status=previous_status,
            to_status="CANCELLED",
            message=order.cancelled_reason,
        )
        self.session.commit()

        loaded = self.order_repo.get_order_for_user(user_id=user_id, order_id=order.id)
        assert loaded is not None
        return _to_order_schema(loaded)
