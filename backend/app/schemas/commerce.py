"""Pydantic schemas for restaurants, menus, cart, pricing, confirmations, and orders."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class PricingBreakdownSchema(BaseModel):
    subtotal: Decimal
    delivery_fee: Decimal
    platform_fee: Decimal
    tax: Decimal
    total: Decimal
    currency: str = "INR"
    policy_note: str


class DeliveryEstimateSchema(BaseModel):
    distance_km: Decimal
    prep_minutes: int
    travel_minutes: int
    dispatch_buffer_minutes: int
    estimated_eta_minutes: int
    is_estimate: bool = True


class DishSafetySchema(BaseModel):
    is_safe: bool
    diet_ok: bool
    allergen_ok: bool
    matched_allergens: list[str]
    allergen_info_missing: bool
    reasons: list[str]


class RestaurantSummarySchema(BaseModel):
    id: str
    name: str
    city: str
    cuisine: str
    description: str
    lat: float
    lng: float
    rating: float
    open_hours: str
    is_open: bool
    price_band: int
    estimated_eta_minutes: int | None = None
    distance_km: float | None = None
    eta_is_estimate: bool = True
    untrusted_content_warning: bool = False
    injection_categories: list[str] = Field(default_factory=list)


class DishSchema(BaseModel):
    id: str
    restaurant_id: str
    name: str
    veg_type: str
    jain_friendly: bool
    spice_level: int
    allergens: list[str] | None
    price: Decimal
    prep_minutes: int
    rating: float
    is_available: bool
    safety: DishSafetySchema | None = None


class RestaurantMenuSchema(BaseModel):
    restaurant: RestaurantSummarySchema
    dishes: list[DishSchema]


class CartItemAddRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dish_id: str = Field(..., min_length=1, max_length=16)
    quantity: int = Field(default=1, ge=1, le=50)


class CartItemUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    quantity: int = Field(..., ge=0, le=50)


class CartItemSchema(BaseModel):
    dish_id: str
    name: str
    veg_type: str
    jain_friendly: bool
    spice_level: int
    allergens: list[str] | None
    unit_price: Decimal
    live_unit_price: Decimal
    quantity: int
    line_total: Decimal
    prep_minutes: int
    is_available: bool
    safety: DishSafetySchema


class CartSchema(BaseModel):
    cart_id: uuid.UUID | None = None
    version: int = 0
    restaurant_id: str | None = None
    restaurant_name: str | None = None
    restaurant_is_open: bool | None = None
    items: list[CartItemSchema] = Field(default_factory=list)
    pricing: PricingBreakdownSchema
    eta: DeliveryEstimateSchema | None = None
    is_valid: bool = True
    validation_errors: list[str] = Field(default_factory=list)


class OrderPreviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    address_id: uuid.UUID | None = None
    budget_limit: Decimal | None = Field(default=None, ge=Decimal(0))


class OrderPreviewSchema(BaseModel):
    confirmation_record_id: uuid.UUID
    confirmation_id: str
    expires_at: datetime
    cart_id: uuid.UUID
    cart_version: int
    cart_snapshot_hash: str
    restaurant_id: str
    restaurant_name: str
    delivery_address: dict[str, Any]
    items: list[CartItemSchema]
    pricing: PricingBreakdownSchema
    eta: DeliveryEstimateSchema
    within_budget: bool
    budget_limit: Decimal | None = None
    budget_exceeded_by: Decimal = Decimal(0)
    requires_high_value_confirm: bool
    high_value_threshold_inr: Decimal
    high_value_approval_url: str | None = None
    warnings: list[str] = Field(default_factory=list)


class HighValueApprovalViewSchema(BaseModel):
    """Strictly read-only payload shown on the interactive approval page (GET never approves)."""

    confirmation_record_id: uuid.UUID
    status: str
    cart_snapshot_hash: str
    restaurant_id: str
    restaurant_name: str
    delivery_address: dict[str, Any]
    items: list[CartItemSchema]
    pricing: PricingBreakdownSchema
    eta: DeliveryEstimateSchema
    expires_at: datetime
    already_approved: bool
    approved_at: datetime | None = None
    warnings: list[str]


class HighValueApproveRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    confirmation_record_id: uuid.UUID
    cart_snapshot_hash: str = Field(..., min_length=64, max_length=64)


class HighValueApproveResponse(BaseModel):
    confirmation_record_id: uuid.UUID
    approved: bool
    approved_at: datetime
    approval_method: str
    approval_expires_at: datetime


class PlaceOrderRequest(BaseModel):
    """Accepts confirmation_id ONLY — NO self-asserted boolean approval shortcut."""

    model_config = ConfigDict(extra="forbid")

    confirmation_id: str = Field(..., min_length=16, max_length=256)


class OrderItemSchema(BaseModel):
    dish_id: str | None
    dish_name_snapshot: str
    veg_type_snapshot: str
    allergens_snapshot: list[str]
    unit_price_snapshot: Decimal
    quantity: int
    line_total: Decimal


class OrderEventSchema(BaseModel):
    from_status: str | None
    to_status: str
    message: str
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime


class OrderSchema(BaseModel):
    id: uuid.UUID
    order_number: str
    user_id: uuid.UUID
    restaurant_id: str
    delivery_address_snapshot: dict[str, Any]
    status: str
    pricing: PricingBreakdownSchema
    pricing_policy_snapshot: dict[str, Any]
    estimated_eta_minutes: int
    eta_is_estimate: bool = True
    distance_km: Decimal
    next_transition_at: datetime | None = None
    cancelled_reason: str | None = None
    items: list[OrderItemSchema]
    events: list[OrderEventSchema]
    created_at: datetime
    updated_at: datetime


class CancelOrderRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str | None = Field(default=None, max_length=300)
