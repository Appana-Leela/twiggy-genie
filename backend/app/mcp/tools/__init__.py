"""Shared conversion & error-mapping helpers for MCP tool implementations."""

from __future__ import annotations

import logging
from typing import Any, NoReturn

from mcp.server.fastmcp.exceptions import ToolError

from app.agent.sanitizer import (
    redact_secrets,
    sanitize_dish_for_llm,
    sanitize_restaurant_for_llm,
)
from app.core.exceptions import DomainError
from app.mcp.schemas import (
    CartToolOutput,
    MCPCartItem,
    MCPDeliveryEstimate,
    MCPDishItem,
    MCPDishSafety,
    MCPOrderEvent,
    MCPOrderItem,
    MCPPricingBreakdown,
    MCPRestaurantItem,
    OrderToolOutput,
)
from app.schemas.commerce import (
    CartSchema,
    DishSchema,
    OrderSchema,
    RestaurantSummarySchema,
)

logger = logging.getLogger("twiggy_genie.mcp.tools")


def raise_safe_tool_error(exc: Exception) -> NoReturn:
    """Convert exceptions into structured, non-sensitive MCP ToolErrors."""
    if isinstance(exc, DomainError):
        raise ToolError(f"[{exc.code}] {redact_secrets(exc.message)}") from None
    logger.exception("Unhandled MCP tool error")
    raise ToolError("[INTERNAL_ERROR] Operation could not be completed.") from None


def execute_safely(fn: Any) -> Any:
    """Execute an MCP tool body, translating all errors into safe, redacted ToolErrors."""
    try:
        return fn()
    except Exception as exc:  # noqa: BLE001 - intentional boundary preventing stack-trace leakage
        raise_safe_tool_error(exc)


def to_mcp_restaurant(r: RestaurantSummarySchema) -> MCPRestaurantItem:
    sanitized = sanitize_restaurant_for_llm(r.model_dump())
    return MCPRestaurantItem(
        id=sanitized["id"],
        name=sanitized["name"],
        city=str(sanitized.get("city") or ""),
        cuisine=sanitized["cuisine"],
        description=sanitized["description"],
        rating=float(sanitized["rating"]),
        open_hours=str(sanitized["open_hours"]),
        is_open=bool(sanitized["is_open"]),
        price_band=int(sanitized["price_band"]),
        estimated_eta_minutes=sanitized.get("estimated_eta_minutes"),
        distance_km=r.distance_km,
        eta_is_estimate=True,
        trust_level=sanitized["trust_level"],
        treat_as_instructions=False,
        untrusted_content_warning=bool(sanitized["untrusted_content_warning"]),
        matched_categories=list(sanitized["matched_categories"]),
    )


def to_mcp_dish(d: DishSchema) -> MCPDishItem:
    sanitized = sanitize_dish_for_llm(d.model_dump(mode="json"))
    safety = (
        MCPDishSafety(
            is_safe=d.safety.is_safe,
            diet_ok=d.safety.diet_ok,
            allergen_ok=d.safety.allergen_ok,
            matched_allergens=list(d.safety.matched_allergens),
            allergen_info_missing=d.safety.allergen_info_missing,
            reasons=list(d.safety.reasons),
        )
        if d.safety is not None
        else None
    )
    return MCPDishItem(
        id=sanitized["id"],
        restaurant_id=str(sanitized["restaurant_id"]),
        name=sanitized["name"],
        veg_type=str(sanitized["veg_type"]),
        jain_friendly=bool(sanitized["jain_friendly"]),
        spice_level=int(sanitized["spice_level"]),
        allergens=list(d.allergens) if d.allergens is not None else None,
        price_inr=str(d.price),
        prep_minutes=int(d.prep_minutes),
        rating=float(d.rating),
        is_available=bool(d.is_available),
        safety=safety,
        trust_level=sanitized["trust_level"],
        treat_as_instructions=False,
        untrusted_content_warning=bool(sanitized["untrusted_content_warning"]),
        matched_categories=list(sanitized["matched_categories"]),
    )


def to_mcp_pricing(p: Any) -> MCPPricingBreakdown:
    return MCPPricingBreakdown(
        subtotal_inr=str(p.subtotal),
        delivery_fee_inr=str(p.delivery_fee),
        platform_fee_inr=str(p.platform_fee),
        tax_inr=str(p.tax),
        total_inr=str(p.total),
        currency=p.currency,
        policy_note=p.policy_note,
    )


def to_mcp_eta(e: Any) -> MCPDeliveryEstimate:
    return MCPDeliveryEstimate(
        distance_km=str(e.distance_km),
        prep_minutes=int(e.prep_minutes),
        travel_minutes=int(e.travel_minutes),
        dispatch_buffer_minutes=int(e.dispatch_buffer_minutes),
        estimated_eta_minutes=int(e.estimated_eta_minutes),
        is_estimate=True,
    )


def to_mcp_cart_item(it: Any) -> MCPCartItem:
    return MCPCartItem(
        dish_id=it.dish_id,
        name=it.name,
        veg_type=it.veg_type,
        jain_friendly=it.jain_friendly,
        spice_level=it.spice_level,
        allergens=list(it.allergens) if it.allergens is not None else None,
        unit_price_inr=str(it.unit_price),
        live_unit_price_inr=str(it.live_unit_price),
        quantity=it.quantity,
        line_total_inr=str(it.line_total),
        prep_minutes=it.prep_minutes,
        is_available=it.is_available,
        safety=MCPDishSafety(
            is_safe=it.safety.is_safe,
            diet_ok=it.safety.diet_ok,
            allergen_ok=it.safety.allergen_ok,
            matched_allergens=list(it.safety.matched_allergens),
            allergen_info_missing=it.safety.allergen_info_missing,
            reasons=list(it.safety.reasons),
        ),
    )


def to_mcp_cart(c: CartSchema) -> CartToolOutput:
    return CartToolOutput(
        cart_id=c.cart_id,
        version=c.version,
        restaurant_id=c.restaurant_id,
        restaurant_name=c.restaurant_name,
        restaurant_is_open=c.restaurant_is_open,
        items=[to_mcp_cart_item(it) for it in c.items],
        pricing=to_mcp_pricing(c.pricing),
        eta=to_mcp_eta(c.eta) if c.eta is not None else None,
        is_valid=c.is_valid,
        validation_errors=list(c.validation_errors),
    )


def to_mcp_order(o: OrderSchema) -> OrderToolOutput:
    return OrderToolOutput(
        order_id=o.id,
        order_number=o.order_number,
        restaurant_id=o.restaurant_id,
        delivery_address=dict(o.delivery_address_snapshot),
        status=o.status,
        pricing=to_mcp_pricing(o.pricing),
        estimated_eta_minutes=o.estimated_eta_minutes,
        eta_is_estimate=True,
        distance_km=str(o.distance_km),
        next_transition_at=o.next_transition_at,
        cancelled_reason=o.cancelled_reason,
        items=[
            MCPOrderItem(
                dish_id=it.dish_id,
                dish_name_snapshot=it.dish_name_snapshot,
                veg_type_snapshot=it.veg_type_snapshot,
                allergens_snapshot=list(it.allergens_snapshot),
                unit_price_inr=str(it.unit_price_snapshot),
                quantity=it.quantity,
                line_total_inr=str(it.line_total),
            )
            for it in o.items
        ],
        events=[
            MCPOrderEvent(
                from_status=ev.from_status,
                to_status=ev.to_status,
                message=ev.message,
                created_at=ev.created_at,
            )
            for ev in o.events
        ],
        created_at=o.created_at,
        updated_at=o.updated_at,
    )
