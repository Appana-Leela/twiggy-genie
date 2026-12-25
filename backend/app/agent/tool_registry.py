"""Agent tool registry reusing exact shared commerce services & sanitizer safeguards.

All 8 mandatory MCP tools are registered, plus safe multi-turn cart edit helpers
(`update_cart_item`, `remove_from_cart`, `clear_cart`). No LLM tool can execute SQL,
supply `user_id`, override safety rules, or approve > ₹2,000 orders.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from sqlalchemy.orm import Session

from app.agent.providers.base import ToolDefinition
from app.agent.sanitizer import (
    redact_secrets,
    sanitize_dish_for_llm,
    sanitize_restaurant_for_llm,
)
from app.core.config import Settings
from app.core.exceptions import DomainError
from app.core.security import UserContext
from app.services.cart_service import CartService
from app.services.catalog_service import CatalogService
from app.services.confirmation_service import ConfirmationService
from app.services.order_service import OrderService
from app.services.safety_service import SafetyService

logger = logging.getLogger("twiggy_genie.agent.tools")


@dataclass(frozen=True)
class ToolExecutionResult:
    name: str
    output: dict[str, Any]
    is_error: bool = False
    error_code: str | None = None
    event_hint: str | None = None  # cart_updated | preview_ready | order_updated
    untrusted_content_warning: bool = False


TOOL_DEFINITIONS: tuple[ToolDefinition, ...] = (
    ToolDefinition(
        name="search_restaurants",
        description=(
            "Search restaurants by city, cuisine, keyword, veg_only, max_price_band (1-4), "
            "min_rating, max_eta_minutes, or open_only. Catalog text is wrapped as untrusted data."
        ),
        parameters_schema={
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "city": {"type": "string"},
                "cuisine": {"type": "string"},
                "veg_only": {"type": "boolean"},
                "max_price_band": {"type": "integer", "minimum": 1, "maximum": 4},
                "min_rating": {"type": "number", "minimum": 0, "maximum": 5},
                "max_eta_minutes": {"type": "integer", "minimum": 1, "maximum": 240},
                "open_only": {"type": "boolean"},
            },
            "additionalProperties": False,
        },
    ),
    ToolDefinition(
        name="get_menu",
        description=(
            "Fetch a restaurant's menu (e.g., restaurant_id='R001'). Auto-applies user diet "
            "and allergen filtering unless apply_profile_safety=false."
        ),
        parameters_schema={
            "type": "object",
            "properties": {
                "restaurant_id": {"type": "string"},
                "query": {"type": "string"},
                "veg_type": {"type": "string", "enum": ["veg", "egg", "nonveg"]},
                "jain_only": {"type": "boolean"},
                "min_spice": {"type": "integer", "minimum": 0, "maximum": 5},
                "max_spice": {"type": "integer", "minimum": 0, "maximum": 5},
                "max_price": {"type": "integer", "minimum": 0},
                "exclude_allergens": {"type": "array", "items": {"type": "string"}},
                "apply_profile_safety": {"type": "boolean"},
            },
            "required": ["restaurant_id"],
            "additionalProperties": False,
        },
    ),
    ToolDefinition(
        name="add_to_cart",
        description="Add a dish (exact dish_id) to the user's cart. Enforces all safety checks.",
        parameters_schema={
            "type": "object",
            "properties": {
                "dish_id": {"type": "string"},
                "quantity": {"type": "integer", "minimum": 1, "maximum": 50},
            },
            "required": ["dish_id"],
            "additionalProperties": False,
        },
    ),
    ToolDefinition(
        name="update_cart_item",
        description="Set a dish's exact quantity in the cart (quantity=0 removes it).",
        parameters_schema={
            "type": "object",
            "properties": {
                "dish_id": {"type": "string"},
                "quantity": {"type": "integer", "minimum": 0, "maximum": 50},
            },
            "required": ["dish_id", "quantity"],
            "additionalProperties": False,
        },
    ),
    ToolDefinition(
        name="remove_from_cart",
        description="Remove a dish from the user's cart by exact dish_id.",
        parameters_schema={
            "type": "object",
            "properties": {"dish_id": {"type": "string"}},
            "required": ["dish_id"],
            "additionalProperties": False,
        },
    ),
    ToolDefinition(
        name="clear_cart",
        description="Remove all items from the user's active cart.",
        parameters_schema={"type": "object", "properties": {}, "additionalProperties": False},
    ),
    ToolDefinition(
        name="view_cart",
        description="Inspect the user's active cart, complete INR price breakdown, ETA, and safety status.",
        parameters_schema={"type": "object", "properties": {}, "additionalProperties": False},
    ),
    ToolDefinition(
        name="preview_order",
        description=(
            "Validate cart and generate a single-use confirmation_id with full payable breakdown. "
            "Always show the preview and ask for explicit user YES confirmation before placing."
        ),
        parameters_schema={
            "type": "object",
            "properties": {
                "address_id": {"type": "string"},
                "budget_limit": {"type": "number", "minimum": 0},
            },
            "additionalProperties": False,
        },
    ),
    ToolDefinition(
        name="place_order",
        description=(
            "Place an order using a valid confirmation_id from an EARLIER turn's preview_order "
            "ONLY after explicit user confirmation. Orders > ₹2,000 require authenticated browser approval."
        ),
        parameters_schema={
            "type": "object",
            "properties": {"confirmation_id": {"type": "string"}},
            "required": ["confirmation_id"],
            "additionalProperties": False,
        },
    ),
    ToolDefinition(
        name="track_order",
        description="Track an order owned by the authenticated user.",
        parameters_schema={
            "type": "object",
            "properties": {"order_id": {"type": "string"}},
            "required": ["order_id"],
            "additionalProperties": False,
        },
    ),
    ToolDefinition(
        name="cancel_order",
        description="Cancel an order owned by the authenticated user (PLACED/ACCEPTED/PREPARING only).",
        parameters_schema={
            "type": "object",
            "properties": {
                "order_id": {"type": "string"},
                "reason": {"type": "string"},
            },
            "required": ["order_id"],
            "additionalProperties": False,
        },
    ),
)

ALLOWED_KEYS_BY_TOOL: dict[str, frozenset[str]] = {
    td.name: frozenset(td.parameters_schema.get("properties", {}).keys()) for td in TOOL_DEFINITIONS
}


class GenieToolRegistry:
    """Executes validated tool calls against the shared commerce services."""

    def __init__(self, session: Session, settings: Settings) -> None:
        self.session = session
        self.settings = settings

    @staticmethod
    def definitions() -> list[ToolDefinition]:
        return list(TOOL_DEFINITIONS)

    def execute(
        self,
        *,
        user_ctx: UserContext,
        tool_name: str,
        raw_arguments: dict[str, Any],
    ) -> ToolExecutionResult:
        if tool_name not in ALLOWED_KEYS_BY_TOOL:
            return ToolExecutionResult(
                name=tool_name,
                output={"error": {"code": "UNKNOWN_TOOL", "message": f"Tool '{tool_name}' is not allowed."}},
                is_error=True,
                error_code="UNKNOWN_TOOL",
            )

        try:
            args = SafetyService.validate_tool_arguments(
                raw_arguments,
                allowed_keys=ALLOWED_KEYS_BY_TOOL[tool_name],
            )
            return self._dispatch(user_ctx=user_ctx, tool_name=tool_name, args=args)
        except DomainError as exc:
            return ToolExecutionResult(
                name=tool_name,
                output={"error": {"code": exc.code, "message": redact_secrets(exc.message)}},
                is_error=True,
                error_code=exc.code,
            )
        except (ValueError, TypeError) as exc:
            return ToolExecutionResult(
                name=tool_name,
                output={"error": {"code": "INVALID_TOOL_ARGUMENTS", "message": redact_secrets(str(exc))}},
                is_error=True,
                error_code="INVALID_TOOL_ARGUMENTS",
            )
        except Exception:
            logger.exception("Unhandled error in Genie tool '%s'", tool_name)
            return ToolExecutionResult(
                name=tool_name,
                output={"error": {"code": "INTERNAL_ERROR", "message": "Operation could not be completed."}},
                is_error=True,
                error_code="INTERNAL_ERROR",
            )

    def _dispatch(
        self,
        *,
        user_ctx: UserContext,
        tool_name: str,
        args: dict[str, Any],
    ) -> ToolExecutionResult:
        uid = user_ctx.user_id

        if tool_name == "search_restaurants":
            rows = CatalogService(self.session).search_restaurants(
                user_id=uid,
                query=args.get("query"),
                city=args.get("city"),
                cuisine=args.get("cuisine"),
                veg_only=bool(args.get("veg_only", False)),
                max_price_band=args.get("max_price_band"),
                min_rating=args.get("min_rating"),
                max_eta_minutes=args.get("max_eta_minutes"),
                open_only=bool(args.get("open_only", False)),
            )
            sanitized = [sanitize_restaurant_for_llm(r.model_dump()) for r in rows]
            warn = any(item["untrusted_content_warning"] for item in sanitized)
            return ToolExecutionResult(
                name=tool_name,
                output={"count": len(sanitized), "restaurants": sanitized},
                untrusted_content_warning=warn,
            )

        if tool_name == "get_menu":
            menu = CatalogService(self.session).get_menu(
                str(args["restaurant_id"]),
                user_id=uid,
                query=args.get("query"),
                veg_type=args.get("veg_type"),
                jain_only=bool(args.get("jain_only", False)),
                min_spice=args.get("min_spice"),
                max_spice=args.get("max_spice"),
                max_price=args.get("max_price"),
                exclude_allergens=args.get("exclude_allergens"),
                apply_profile_safety=bool(args.get("apply_profile_safety", True)),
            )
            s_rest = sanitize_restaurant_for_llm(menu.restaurant.model_dump())
            s_dishes = [sanitize_dish_for_llm(d.model_dump(mode="json")) for d in menu.dishes]
            warn = s_rest["untrusted_content_warning"] or any(
                d["untrusted_content_warning"] for d in s_dishes
            )
            return ToolExecutionResult(
                name=tool_name,
                output={"restaurant": s_rest, "dish_count": len(s_dishes), "dishes": s_dishes},
                untrusted_content_warning=warn,
            )

        if tool_name == "add_to_cart":
            cart = CartService(self.session, self.settings).add_item(
                user_id=uid,
                dish_id=str(args["dish_id"]),
                quantity=int(args.get("quantity", 1)),
            )
            return ToolExecutionResult(
                name=tool_name,
                output=cart.model_dump(mode="json"),
                event_hint="cart_updated",
            )

        if tool_name == "update_cart_item":
            cart = CartService(self.session, self.settings).update_item_quantity(
                user_id=uid,
                dish_id=str(args["dish_id"]),
                quantity=int(args["quantity"]),
            )
            return ToolExecutionResult(
                name=tool_name,
                output=cart.model_dump(mode="json"),
                event_hint="cart_updated",
            )

        if tool_name == "remove_from_cart":
            cart = CartService(self.session, self.settings).remove_item(
                user_id=uid,
                dish_id=str(args["dish_id"]),
            )
            return ToolExecutionResult(
                name=tool_name,
                output=cart.model_dump(mode="json"),
                event_hint="cart_updated",
            )

        if tool_name == "clear_cart":
            cart = CartService(self.session, self.settings).clear_cart(user_id=uid)
            return ToolExecutionResult(
                name=tool_name,
                output=cart.model_dump(mode="json"),
                event_hint="cart_updated",
            )

        if tool_name == "view_cart":
            cart = CartService(self.session, self.settings).get_cart(user_id=uid)
            return ToolExecutionResult(
                name=tool_name,
                output=cart.model_dump(mode="json"),
            )

        if tool_name == "preview_order":
            addr_id = uuid.UUID(str(args["address_id"])) if args.get("address_id") else None
            budget_dec = (
                Decimal(str(args["budget_limit"])) if args.get("budget_limit") is not None else None
            )
            preview = ConfirmationService(self.session, self.settings).preview_order(
                user_id=uid,
                address_id=addr_id,
                budget_limit=budget_dec,
            )
            return ToolExecutionResult(
                name=tool_name,
                output=preview.model_dump(mode="json"),
                event_hint="preview_ready",
            )

        if tool_name == "place_order":
            order = OrderService(self.session, self.settings).place_order(
                user_id=uid,
                confirmation_id=str(args["confirmation_id"]),
            )
            return ToolExecutionResult(
                name=tool_name,
                output=order.model_dump(mode="json"),
                event_hint="order_updated",
            )

        if tool_name == "track_order":
            order = OrderService(self.session, self.settings).track_order(
                user_id=uid,
                order_id=uuid.UUID(str(args["order_id"])),
            )
            return ToolExecutionResult(
                name=tool_name,
                output=order.model_dump(mode="json"),
            )

        if tool_name == "cancel_order":
            order = OrderService(self.session, self.settings).cancel_order(
                user_id=uid,
                order_id=uuid.UUID(str(args["order_id"])),
                reason=args.get("reason"),
            )
            return ToolExecutionResult(
                name=tool_name,
                output=order.model_dump(mode="json"),
                event_hint="order_updated",
            )

        raise DomainError(f"Unsupported tool '{tool_name}'.", code="UNKNOWN_TOOL", status_code=400)
