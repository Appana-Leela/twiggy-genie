"""Cryptographic order confirmation & out-of-band high-value human approval service."""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.exceptions import (
    ConflictError,
    ForbiddenError,
    GoneError,
    NotFoundError,
    SafetyViolationError,
)
from app.core.security import UserContext
from app.models.order import OrderConfirmation
from app.repositories.cart_repository import CartRepository
from app.repositories.order_repository import OrderRepository
from app.repositories.user_repository import UserRepository
from app.schemas.commerce import (
    HighValueApprovalViewSchema,
    HighValueApproveResponse,
    OrderPreviewSchema,
)
from app.services.cart_service import CartService
from app.services.safety_service import SafetyService


def hash_confirmation_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def compute_cart_snapshot_hash(
    *,
    restaurant_id: str,
    items: list[tuple[str, int, str]],
    delivery_address: dict[str, Any],
    subtotal: int,
    delivery_fee: int,
    platform_fee: int,
    tax: int,
    total: int,
) -> str:
    canonical = {
        "restaurant_id": restaurant_id,
        "items": sorted(items, key=lambda t: t[0]),
        "address": {
            "id": delivery_address.get("id"),
            "lat": round(float(delivery_address["lat"]), 6),
            "lng": round(float(delivery_address["lng"]), 6),
        },
        "subtotal": subtotal,
        "delivery_fee": delivery_fee,
        "platform_fee": platform_fee,
        "tax": tax,
        "total": total,
    }
    blob = json.dumps(canonical, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


class ConfirmationService:
    def __init__(self, session: Session, settings: Settings) -> None:
        self.session = session
        self.settings = settings
        self.cart_repo = CartRepository(session)
        self.order_repo = OrderRepository(session)
        self.user_repo = UserRepository(session)
        self.cart_service = CartService(session, settings)

    def _build_snapshot_hash_from_cart_schema(self, cart_schema: Any, delivery_address: dict[str, Any]) -> str:
        items_tuple = [
            (item.dish_id, item.quantity, str(item.live_unit_price)) for item in cart_schema.items
        ]
        return compute_cart_snapshot_hash(
            restaurant_id=cart_schema.restaurant_id,
            items=items_tuple,
            delivery_address=delivery_address,
            subtotal=int(cart_schema.pricing.subtotal),
            delivery_fee=int(cart_schema.pricing.delivery_fee),
            platform_fee=int(cart_schema.pricing.platform_fee),
            tax=int(cart_schema.pricing.tax),
            total=int(cart_schema.pricing.total),
        )

    def preview_order(
        self,
        *,
        user_id: uuid.UUID,
        address_id: uuid.UUID | None = None,
        budget_limit: Decimal | None = None,
    ) -> OrderPreviewSchema:
        cart = self.cart_repo.get_active_cart(user_id=user_id, for_update=True)
        if cart is None or not cart.items:
            raise ConflictError("Your cart is empty.", code="CART_EMPTY")

        cart_schema = self.cart_service.build_cart_schema(
            user_id=user_id,
            cart=cart,
            address_id=address_id,
        )
        if not cart_schema.is_valid:
            raise SafetyViolationError(
                "; ".join(cart_schema.validation_errors),
                code="CART_VALIDATION_FAILED",
                status_code=409,
            )

        assert cart_schema.restaurant_id is not None
        assert cart_schema.restaurant_name is not None
        assert cart_schema.eta is not None

        _addr, addr_snap = self.cart_service.resolve_delivery_address(
            user_id=user_id,
            address_id=address_id,
            fallback_city=None,
        )
        snapshot_hash = self._build_snapshot_hash_from_cart_schema(cart_schema, addr_snap)

        profile = self.user_repo.get_profile(user_id=user_id)
        effective_budget = (
            budget_limit
            if budget_limit is not None
            else (Decimal(profile.default_budget) if profile and profile.default_budget is not None else None)
        )
        within_budget, limit_val, exceeded_by = SafetyService.check_budget(
            total=cart_schema.pricing.total,
            budget_limit=effective_budget,
        )

        threshold = self.settings.pricing.high_value_threshold_inr
        requires_hv = cart_schema.pricing.total > threshold

        raw_token = secrets.token_urlsafe(32)
        token_hash = hash_confirmation_token(raw_token)
        expires_at = datetime.now(UTC) + timedelta(minutes=self.settings.confirmation_ttl_minutes)

        record = self.order_repo.create_confirmation(
            token_hash=token_hash,
            user_id=user_id,
            cart_id=cart.id,
            cart_version=cart.version,
            cart_snapshot_hash=snapshot_hash,
            subtotal=int(cart_schema.pricing.subtotal),
            delivery_fee=int(cart_schema.pricing.delivery_fee),
            platform_fee=int(cart_schema.pricing.platform_fee),
            tax=int(cart_schema.pricing.tax),
            total=int(cart_schema.pricing.total),
            requires_high_value_confirm=requires_hv,
            expires_at=expires_at,
        )
        self.session.commit()

        warnings: list[str] = []
        approval_url: str | None = None
        if not within_budget and limit_val is not None:
            warnings.append(
                f"Order total ₹{cart_schema.pricing.total} exceeds budget ₹{limit_val} by ₹{exceeded_by}."
            )
        if requires_hv:
            warnings.append(
                f"Order total ₹{cart_schema.pricing.total} exceeds ₹{int(threshold)}. "
                "Authenticated browser approval is required before placing this order."
            )
            # Non-secret display URL ONLY — never exposes an approval nonce or secret capability.
            approval_url = f"{self.settings.frontend_url.rstrip('/')}/confirm-high-value/{record.id}"

        return OrderPreviewSchema(
            confirmation_record_id=record.id,
            confirmation_id=raw_token,
            expires_at=expires_at,
            cart_id=cart.id,
            cart_version=cart.version,
            cart_snapshot_hash=snapshot_hash,
            restaurant_id=cart_schema.restaurant_id,
            restaurant_name=cart_schema.restaurant_name,
            delivery_address=addr_snap,
            items=cart_schema.items,
            pricing=cart_schema.pricing,
            eta=cart_schema.eta,
            within_budget=within_budget,
            budget_limit=limit_val,
            budget_exceeded_by=exceeded_by,
            requires_high_value_confirm=requires_hv,
            high_value_threshold_inr=threshold,
            high_value_approval_url=approval_url,
            warnings=warnings,
        )

    def get_high_value_approval_view(
        self,
        *,
        user_id: uuid.UUID,
        confirmation_record_id: uuid.UUID,
    ) -> HighValueApprovalViewSchema:
        """Strictly READ-ONLY view for the interactive approval page (GET never approves)."""
        record = self.order_repo.get_confirmation_by_id(
            user_id=user_id,
            confirmation_record_id=confirmation_record_id,
            for_update=False,
        )
        if record is None:
            raise NotFoundError("Order confirmation not found.", code="CONFIRMATION_NOT_FOUND")

        cart = self.cart_repo.get_active_cart(user_id=user_id)
        cart_schema = self.cart_service.build_cart_schema(user_id=user_id, cart=cart)
        _addr, addr_snap = self.cart_service.resolve_delivery_address(
            user_id=user_id,
            address_id=None,
            fallback_city=None,
        )
        now = datetime.now(UTC)
        warnings: list[str] = [
            f"High-value order: total ₹{record.total} exceeds ₹{int(self.settings.pricing.high_value_threshold_inr)}.",
            "Approval is single-use and valid only for the exact cart shown above.",
            f"Confirmation expires at {record.expires_at.isoformat()}.",
        ]
        if record.invalidated_at is not None:
            status = "invalidated"
            warnings.append("This confirmation was invalidated because the cart changed.")
        elif record.consumed_at is not None:
            status = "consumed"
        elif record.expires_at <= now:
            status = "expired"
        elif record.high_value_approved_at is not None:
            status = "approved"
        else:
            status = "pending_approval"

        if not cart_schema.is_valid:
            warnings.extend(cart_schema.validation_errors)

        assert cart_schema.eta is not None or status != "pending_approval"
        eta = cart_schema.eta
        if eta is None:
            from app.schemas.commerce import DeliveryEstimateSchema

            eta = DeliveryEstimateSchema(
                distance_km=Decimal(0),
                prep_minutes=0,
                travel_minutes=0,
                dispatch_buffer_minutes=0,
                estimated_eta_minutes=0,
                is_estimate=True,
            )

        return HighValueApprovalViewSchema(
            confirmation_record_id=record.id,
            status=status,
            cart_snapshot_hash=record.cart_snapshot_hash,
            restaurant_id=cart_schema.restaurant_id or "",
            restaurant_name=cart_schema.restaurant_name or "",
            delivery_address=addr_snap,
            items=cart_schema.items,
            pricing=cart_schema.pricing,
            eta=eta,
            expires_at=record.expires_at,
            already_approved=record.high_value_approved_at is not None,
            approved_at=record.high_value_approved_at,
            warnings=warnings,
        )

    def approve_high_value_order(
        self,
        *,
        user_ctx: UserContext,
        confirmation_record_id: uuid.UUID,
        submitted_snapshot_hash: str,
    ) -> HighValueApproveResponse:
        """Record trusted out-of-band human approval (`web_oob_ui` ONLY)."""
        if user_ctx.is_eval_user or user_ctx.auth_method != "supabase":
            raise ForbiddenError(
                "Only an interactive authenticated human browser session may approve orders above ₹2,000.",
                code="INTERACTIVE_SESSION_REQUIRED",
            )

        record = self.order_repo.get_confirmation_by_id(
            user_id=user_ctx.user_id,
            confirmation_record_id=confirmation_record_id,
            for_update=True,
        )
        if record is None:
            raise NotFoundError("Order confirmation not found.", code="CONFIRMATION_NOT_FOUND")

        now = datetime.now(UTC)
        if record.invalidated_at is not None:
            raise ConflictError(
                "Confirmation was invalidated because your cart changed. Request a new preview.",
                code="CONFIRMATION_INVALIDATED",
            )
        if record.consumed_at is not None:
            raise ConflictError(
                "Confirmation has already been used.",
                code="CONFIRMATION_ALREADY_USED",
            )
        if record.expires_at <= now:
            raise GoneError("Order confirmation has expired.", code="CONFIRMATION_EXPIRED")
        if record.high_value_approved_at is not None:
            raise ConflictError(
                "High-value order has already been approved (single-use enforcement).",
                code="HIGH_VALUE_ALREADY_APPROVED",
            )

        cart = self.cart_repo.get_active_cart(user_id=user_ctx.user_id, for_update=True)
        if cart is None or cart.id != record.cart_id or cart.version != record.cart_version:
            raise ConflictError(
                "Cart changed after preview. Please request a new order preview.",
                code="CART_MODIFIED",
            )

        cart_schema = self.cart_service.build_cart_schema(user_id=user_ctx.user_id, cart=cart)
        if not cart_schema.is_valid:
            raise SafetyViolationError(
                "; ".join(cart_schema.validation_errors),
                code="CART_VALIDATION_FAILED",
                status_code=409,
            )

        _addr, addr_snap = self.cart_service.resolve_delivery_address(
            user_id=user_ctx.user_id,
            address_id=None,
            fallback_city=None,
        )
        live_hash = self._build_snapshot_hash_from_cart_schema(cart_schema, addr_snap)
        if not (
            hmac.compare_digest(live_hash, record.cart_snapshot_hash)
            and hmac.compare_digest(submitted_snapshot_hash, record.cart_snapshot_hash)
        ):
            raise ConflictError(
                "Displayed order snapshot no longer matches the current cart. Please review again.",
                code="SNAPSHOT_MISMATCH",
            )

        approval_expires_at = min(
            record.expires_at,
            now + timedelta(minutes=self.settings.high_value_approval_ttl_minutes),
        )
        record.high_value_approved_at = now
        record.high_value_approval_method = "web_oob_ui"
        record.high_value_approved_session_id = user_ctx.token_jti or str(user_ctx.supabase_user_id)
        record.high_value_approval_expires_at = approval_expires_at
        self.session.commit()

        return HighValueApproveResponse(
            confirmation_record_id=record.id,
            approved=True,
            approved_at=now,
            approval_method="web_oob_ui",
            approval_expires_at=approval_expires_at,
        )

    def validate_for_placement(
        self,
        *,
        user_id: uuid.UUID,
        raw_confirmation_id: str,
    ) -> tuple[OrderConfirmation, Any, dict[str, Any]]:
        """Lock and independently validate confirmation, live cart, safety, and high-value approval."""
        token_hash = hash_confirmation_token(raw_confirmation_id)
        record = self.order_repo.get_confirmation_by_token_hash(
            user_id=user_id,
            token_hash=token_hash,
            for_update=True,
        )
        if record is None:
            raise NotFoundError("Invalid order confirmation ID.", code="INVALID_CONFIRMATION")

        now = datetime.now(UTC)
        if record.consumed_at is not None:
            raise ConflictError(
                "Order confirmation ID has already been used.",
                code="CONFIRMATION_REPLAY",
            )
        if record.invalidated_at is not None:
            raise ConflictError(
                "Order confirmation was invalidated because your cart changed.",
                code="CONFIRMATION_INVALIDATED",
            )
        if record.expires_at <= now:
            raise GoneError(
                "Order confirmation ID has expired. Request a new preview.",
                code="CONFIRMATION_EXPIRED",
            )

        cart = self.cart_repo.get_active_cart(user_id=user_id, for_update=True)
        if cart is None or cart.id != record.cart_id or cart.version != record.cart_version:
            raise ConflictError(
                "Cart has changed since order preview. Request a new preview.",
                code="CART_MODIFIED",
            )

        cart_schema = self.cart_service.build_cart_schema(user_id=user_id, cart=cart)
        if not cart_schema.is_valid:
            raise SafetyViolationError(
                "; ".join(cart_schema.validation_errors),
                code="CART_VALIDATION_FAILED",
                status_code=409,
            )

        _addr, addr_snap = self.cart_service.resolve_delivery_address(
            user_id=user_id,
            address_id=None,
            fallback_city=None,
        )
        live_hash = self._build_snapshot_hash_from_cart_schema(cart_schema, addr_snap)
        if not hmac.compare_digest(live_hash, record.cart_snapshot_hash):
            raise ConflictError(
                "Cart snapshot no longer matches order preview. Request a new preview.",
                code="SNAPSHOT_MISMATCH",
            )

        threshold = self.settings.pricing.high_value_threshold_inr
        if record.requires_high_value_confirm or cart_schema.pricing.total > threshold:
            approved_valid = (
                record.high_value_approved_at is not None
                and record.high_value_approval_method == "web_oob_ui"
                and record.high_value_approval_expires_at is not None
                and record.high_value_approval_expires_at > now
            )
            if not approved_valid:
                raise ConflictError(
                    f"Order total ₹{cart_schema.pricing.total} exceeds ₹{int(threshold)} and "
                    "requires authenticated browser approval before placement.",
                    code="HIGH_VALUE_HUMAN_APPROVAL_REQUIRED",
                )

        return record, cart_schema, addr_snap
