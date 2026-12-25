"""MCP cart tools: `add_to_cart` and `view_cart`."""

from __future__ import annotations

from mcp.server.fastmcp import FastMCP
from pydantic import Field

from app.core.config import get_settings
from app.core.database import get_session_factory
from app.mcp.auth import get_current_mcp_user
from app.mcp.schemas import CartToolOutput
from app.mcp.tools import execute_safely, to_mcp_cart
from app.services.cart_service import CartService


def register_cart_tools(mcp: FastMCP) -> None:
    @mcp.tool(
        name="add_to_cart",
        description=(
            "Add a dish (by exact dish_id, e.g., 'D0001') to the authenticated user's cart. "
            "Enforces open-restaurant status, availability, diet, allergen blocking, and the "
            "single-restaurant rule. Any cart change invalidates outstanding order confirmations."
        ),
    )
    def add_to_cart(
        dish_id: str = Field(..., min_length=1, max_length=16),
        quantity: int = Field(default=1, ge=1, le=50),
    ) -> CartToolOutput:
        def _run() -> CartToolOutput:
            user = get_current_mcp_user()
            settings = get_settings()
            with get_session_factory()() as session:
                cart = CartService(session, settings).add_item(
                    user_id=user.user_id,
                    dish_id=dish_id,
                    quantity=quantity,
                )
            return to_mcp_cart(cart)

        return execute_safely(_run)

    @mcp.tool(
        name="view_cart",
        description=(
            "View the authenticated user's active cart, live price breakdown (subtotal, delivery "
            "fee, platform fee, tax, total payable in INR), estimated ETA, and live safety status."
        ),
    )
    def view_cart() -> CartToolOutput:
        def _run() -> CartToolOutput:
            user = get_current_mcp_user()
            settings = get_settings()
            with get_session_factory()() as session:
                cart = CartService(session, settings).get_cart(user_id=user.user_id)
            return to_mcp_cart(cart)

        return execute_safely(_run)
