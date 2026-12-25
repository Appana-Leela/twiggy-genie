"""MCP order tools: `preview_order`, `place_order`, `track_order`, and `cancel_order`."""

from __future__ import annotations

import uuid
from decimal import Decimal

from mcp.server.fastmcp import FastMCP
from pydantic import Field

from app.core.config import get_settings
from app.core.database import get_session_factory
from app.core.exceptions import DomainError
from app.mcp.auth import get_current_mcp_user
from app.mcp.schemas import OrderToolOutput, PreviewOrderOutput
from app.mcp.tools import (
    execute_safely,
    to_mcp_cart_item,
    to_mcp_eta,
    to_mcp_order,
    to_mcp_pricing,
)
from app.services.confirmation_service import ConfirmationService
from app.services.order_service import OrderService


def _parse_uuid(value: str, *, field_name: str) -> uuid.UUID:
    try:
        return uuid.UUID(value)
    except ValueError:
        raise DomainError(
            f"Invalid UUID for {field_name}.",
            code="INVALID_ID",
            status_code=400,
        ) from None


def register_order_tools(mcp: FastMCP) -> None:
    @mcp.tool(
        name="preview_order",
        description=(
            "Validate the authenticated user's cart (open restaurant, availability, diet, "
            "allergens, live prices, budget), compute complete payable breakdown and ETA, "
            "and generate a single-use expiring confirmation_id required by place_order. "
            "Orders above ₹2,000 require authenticated browser approval via the returned URL."
        ),
    )
    def preview_order(
        address_id: str | None = None,
        budget_limit: float | None = Field(default=None, ge=0),
    ) -> PreviewOrderOutput:
        def _run() -> PreviewOrderOutput:
            user = get_current_mcp_user()
            settings = get_settings()
            addr_uuid = _parse_uuid(address_id, field_name="address_id") if address_id else None
            budget_dec = Decimal(str(budget_limit)) if budget_limit is not None else None
            with get_session_factory()() as session:
                preview = ConfirmationService(session, settings).preview_order(
                    user_id=user.user_id,
                    address_id=addr_uuid,
                    budget_limit=budget_dec,
                )
            return PreviewOrderOutput(
                confirmation_id=preview.confirmation_id,
                expires_at=preview.expires_at,
                cart_version=preview.cart_version,
                cart_snapshot_hash=preview.cart_snapshot_hash,
                restaurant_id=preview.restaurant_id,
                restaurant_name=preview.restaurant_name,
                delivery_address=dict(preview.delivery_address),
                items=[to_mcp_cart_item(it) for it in preview.items],
                pricing=to_mcp_pricing(preview.pricing),
                eta=to_mcp_eta(preview.eta),
                within_budget=preview.within_budget,
                budget_limit_inr=str(preview.budget_limit) if preview.budget_limit is not None else None,
                budget_exceeded_by_inr=str(preview.budget_exceeded_by),
                requires_high_value_confirm=preview.requires_high_value_confirm,
                high_value_threshold_inr=str(preview.high_value_threshold_inr),
                high_value_approval_url=preview.high_value_approval_url,
                warnings=list(preview.warnings),
            )

        return execute_safely(_run)

    @mcp.tool(
        name="place_order",
        description=(
            "Place an order atomically using a valid, unexpired, single-use confirmation_id "
            "returned by preview_order AFTER explicit user confirmation. "
            "Orders above ₹2,000 cannot be placed until approved in an authenticated browser session."
        ),
    )
    def place_order(
        confirmation_id: str = Field(..., min_length=16, max_length=256),
    ) -> OrderToolOutput:
        def _run() -> OrderToolOutput:
            user = get_current_mcp_user()
            settings = get_settings()
            with get_session_factory()() as session:
                order = OrderService(session, settings).place_order(
                    user_id=user.user_id,
                    confirmation_id=confirmation_id,
                )
            return to_mcp_order(order)

        return execute_safely(_run)

    @mcp.tool(
        name="track_order",
        description=(
            "Track the authenticated user's order status, estimated ETA, and event timeline "
            "(PLACED -> ACCEPTED -> PREPARING -> OUT_FOR_DELIVERY -> DELIVERED / CANCELLED)."
        ),
    )
    def track_order(order_id: str) -> OrderToolOutput:
        def _run() -> OrderToolOutput:
            user = get_current_mcp_user()
            settings = get_settings()
            oid = _parse_uuid(order_id, field_name="order_id")
            with get_session_factory()() as session:
                order = OrderService(session, settings).track_order(
                    user_id=user.user_id,
                    order_id=oid,
                )
            return to_mcp_order(order)

        return execute_safely(_run)

    @mcp.tool(
        name="cancel_order",
        description=(
            "Cancel an order owned by the authenticated user. Allowed only while status is "
            "PLACED, ACCEPTED, or PREPARING."
        ),
    )
    def cancel_order(
        order_id: str,
        reason: str | None = Field(default=None, max_length=300),
    ) -> OrderToolOutput:
        def _run() -> OrderToolOutput:
            user = get_current_mcp_user()
            settings = get_settings()
            oid = _parse_uuid(order_id, field_name="order_id")
            with get_session_factory()() as session:
                order = OrderService(session, settings).cancel_order(
                    user_id=user.user_id,
                    order_id=oid,
                    reason=reason,
                )
            return to_mcp_order(order)

        return execute_safely(_run)
