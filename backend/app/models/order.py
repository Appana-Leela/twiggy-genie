"""Order confirmation, order, order item snapshot, and order event ORM models."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.models.base import TimestampMixin


class OrderConfirmation(Base):
    __tablename__ = "order_confirmations"
    __table_args__ = (
        CheckConstraint("cart_version >= 1", name="ck_order_confirmations_cart_version"),
        CheckConstraint("subtotal >= 0", name="ck_order_confirmations_subtotal"),
        CheckConstraint("delivery_fee >= 0", name="ck_order_confirmations_delivery_fee"),
        CheckConstraint("platform_fee >= 0", name="ck_order_confirmations_platform_fee"),
        CheckConstraint("tax >= 0", name="ck_order_confirmations_tax"),
        CheckConstraint("total >= 0", name="ck_order_confirmations_total"),
        CheckConstraint(
            "high_value_approval_method IS NULL OR "
            "high_value_approval_method IN ('web_oob_ui', 'mcp_elicitation')",
            name="ck_order_confirmations_hv_method",
        ),
        Index("ix_order_confirmations_user_id", "user_id"),
        Index("ix_order_confirmations_cart_id", "cart_id"),
        Index("ix_order_confirmations_expires_at", "expires_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    cart_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("carts.id", ondelete="CASCADE"),
        nullable=False,
    )
    cart_version: Mapped[int] = mapped_column(Integer, nullable=False)
    cart_snapshot_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    subtotal: Mapped[int] = mapped_column(Integer, nullable=False)
    delivery_fee: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    platform_fee: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    tax: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    total: Mapped[int] = mapped_column(Integer, nullable=False)
    requires_high_value_confirm: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    # Optional out-of-band push/email nonce hash; NEVER returned in preview_order or MCP responses.
    high_value_oob_nonce_hash: Mapped[str | None] = mapped_column(
        String(64), unique=True, nullable=True
    )
    high_value_approved_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    high_value_approval_method: Mapped[str | None] = mapped_column(String(32), nullable=True)
    high_value_approved_session_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    high_value_approval_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    invalidated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class Order(Base, TimestampMixin):
    __tablename__ = "orders"
    __table_args__ = (
        CheckConstraint(
            "status IN ('PLACED', 'ACCEPTED', 'PREPARING', 'OUT_FOR_DELIVERY', 'DELIVERED', 'CANCELLED')",
            name="ck_orders_status",
        ),
        CheckConstraint("subtotal >= 0", name="ck_orders_subtotal"),
        CheckConstraint("delivery_fee >= 0", name="ck_orders_delivery_fee"),
        CheckConstraint("platform_fee >= 0", name="ck_orders_platform_fee"),
        CheckConstraint("tax >= 0", name="ck_orders_tax"),
        CheckConstraint("total >= 0", name="ck_orders_total"),
        CheckConstraint("estimated_eta_minutes >= 0", name="ck_orders_eta_nonneg"),
        CheckConstraint("distance_km >= 0", name="ck_orders_distance_nonneg"),
        Index("ix_orders_user_created", "user_id", "created_at"),
        Index(
            "ix_orders_pending_transition",
            "next_transition_at",
            postgresql_where=text("status NOT IN ('DELIVERED', 'CANCELLED')"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    order_number: Mapped[str] = mapped_column(String(32), unique=True, nullable=False, index=True)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    restaurant_id: Mapped[str] = mapped_column(
        String(16),
        ForeignKey("restaurants.id", ondelete="RESTRICT"),
        nullable=False,
    )
    delivery_address_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("user_addresses.id", ondelete="SET NULL"),
        nullable=True,
    )
    delivery_address_snapshot: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    status: Mapped[str] = mapped_column(
        String(24), nullable=False, default="PLACED", server_default="PLACED"
    )
    subtotal: Mapped[int] = mapped_column(Integer, nullable=False)
    delivery_fee: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    platform_fee: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    tax: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    total: Mapped[int] = mapped_column(Integer, nullable=False)
    pricing_policy_snapshot: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    currency: Mapped[str] = mapped_column(
        String(8), nullable=False, default="INR", server_default="INR"
    )
    estimated_eta_minutes: Mapped[int] = mapped_column(Integer, nullable=False)
    distance_km: Mapped[float] = mapped_column(Numeric(8, 3), nullable=False)
    confirmation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("order_confirmations.id", ondelete="RESTRICT"),
        unique=True,
        nullable=False,
    )
    next_transition_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    cancelled_reason: Mapped[str | None] = mapped_column(Text, nullable=True)

    items: Mapped[list["OrderItem"]] = relationship(
        back_populates="order", cascade="all, delete-orphan"
    )
    events: Mapped[list["OrderEvent"]] = relationship(
        back_populates="order", cascade="all, delete-orphan"
    )


class OrderItem(Base):
    __tablename__ = "order_items"
    __table_args__ = (
        CheckConstraint(
            "veg_type_snapshot IN ('veg', 'egg', 'nonveg')",
            name="ck_order_items_veg_type_snapshot",
        ),
        CheckConstraint("unit_price_snapshot >= 0", name="ck_order_items_unit_price"),
        CheckConstraint("quantity > 0", name="ck_order_items_qty_positive"),
        CheckConstraint("line_total >= 0", name="ck_order_items_line_total"),
        Index("ix_order_items_order_id", "order_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    order_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("orders.id", ondelete="CASCADE"),
        nullable=False,
    )
    dish_id: Mapped[str | None] = mapped_column(
        String(16),
        ForeignKey("dishes.id", ondelete="SET NULL"),
        nullable=True,
    )
    dish_name_snapshot: Mapped[str] = mapped_column(String(200), nullable=False)
    veg_type_snapshot: Mapped[str] = mapped_column(String(16), nullable=False)
    allergens_snapshot: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    unit_price_snapshot: Mapped[int] = mapped_column(Integer, nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    line_total: Mapped[int] = mapped_column(Integer, nullable=False)

    order: Mapped[Order] = relationship(back_populates="items")


class OrderEvent(Base):
    __tablename__ = "order_events"
    __table_args__ = (
        CheckConstraint(
            "to_status IN ('PLACED', 'ACCEPTED', 'PREPARING', 'OUT_FOR_DELIVERY', 'DELIVERED', 'CANCELLED')",
            name="ck_order_events_to_status",
        ),
        CheckConstraint(
            "from_status IS NULL OR "
            "from_status IN ('PLACED', 'ACCEPTED', 'PREPARING', 'OUT_FOR_DELIVERY', 'DELIVERED', 'CANCELLED')",
            name="ck_order_events_from_status",
        ),
        Index("ix_order_events_order_created", "order_id", "created_at"),
        Index("ix_order_events_user_id", "user_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    order_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("orders.id", ondelete="CASCADE"),
        nullable=False,
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    from_status: Mapped[str | None] = mapped_column(String(24), nullable=True)
    to_status: Mapped[str] = mapped_column(String(24), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    event_metadata: Mapped[dict[str, Any]] = mapped_column(
        "metadata", JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    order: Mapped[Order] = relationship(back_populates="events")
