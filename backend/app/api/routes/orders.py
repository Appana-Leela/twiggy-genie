"""Order preview, high-value out-of-band approval, placement, tracking & cancellation routes."""

from __future__ import annotations

import hmac
import secrets
import uuid
from typing import Annotated

from fastapi import APIRouter, Cookie, Depends, Header, Response, status
from sqlalchemy.orm import Session

from app.api.dependencies.auth import get_current_user, require_interactive_user
from app.core.config import Settings, get_settings
from app.core.database import get_db
from app.core.exceptions import ForbiddenError
from app.core.security import UserContext
from app.schemas.commerce import (
    CancelOrderRequest,
    HighValueApprovalViewSchema,
    HighValueApproveRequest,
    HighValueApproveResponse,
    OrderPreviewRequest,
    OrderPreviewSchema,
    OrderSchema,
    PlaceOrderRequest,
)
from app.services.confirmation_service import ConfirmationService
from app.services.order_service import OrderService

router = APIRouter(prefix="/api/orders", tags=["orders"])

HV_CSRF_COOKIE_NAME = "tg_hv_csrf"


def _validate_origin(origin: str | None, settings: Settings) -> None:
    if not origin:
        raise ForbiddenError(
            "Origin header is required for high-value browser approval.",
            code="ORIGIN_REQUIRED",
        )
    allowed = {settings.frontend_url.rstrip("/"), *settings.cors_origin_list}
    if origin.rstrip("/") not in allowed:
        raise ForbiddenError(
            "Request origin is not authorized for high-value approval.",
            code="ORIGIN_MISMATCH",
        )


@router.post("/preview", response_model=OrderPreviewSchema)
def preview_order(
    payload: OrderPreviewRequest,
    current_user: Annotated[UserContext, Depends(get_current_user)],
    session: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> OrderPreviewSchema:
    return ConfirmationService(session, settings).preview_order(
        user_id=current_user.user_id,
        address_id=payload.address_id,
        budget_limit=payload.budget_limit,
    )


def _csrf_cookie_settings(settings: Settings) -> dict[str, object]:
    """Use SameSite=None; Secure for cross-origin HTTPS production (Vercel -> Render)."""
    is_prod = settings.app_env == "production"
    return {
        "httponly": True,
        "samesite": "none" if is_prod else "lax",
        "secure": is_prod,
        "max_age": 300,
    }


@router.get("/high-value/{confirmation_record_id}", response_model=HighValueApprovalViewSchema)
def get_high_value_approval_page_data(
    confirmation_record_id: uuid.UUID,
    response: Response,
    current_user: Annotated[UserContext, Depends(require_interactive_user)],
    session: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> HighValueApprovalViewSchema:
    """Strictly read-only preview for the interactive approval page (never approves an order)."""
    view = ConfirmationService(session, settings).get_high_value_approval_view(
        user_id=current_user.user_id,
        confirmation_record_id=confirmation_record_id,
    )
    csrf_token = secrets.token_urlsafe(32)
    cookie_opts = _csrf_cookie_settings(settings)
    response.set_cookie(
        key=HV_CSRF_COOKIE_NAME,
        value=csrf_token,
        httponly=bool(cookie_opts["httponly"]),
        samesite=str(cookie_opts["samesite"]),  # type: ignore[arg-type]
        secure=bool(cookie_opts["secure"]),
        max_age=int(cookie_opts["max_age"]),
    )
    response.headers["X-CSRF-Token"] = csrf_token
    response.headers["Cache-Control"] = "no-store"
    return view


@router.post("/high-value/approve", response_model=HighValueApproveResponse)
def approve_high_value_order(
    payload: HighValueApproveRequest,
    response: Response,
    current_user: Annotated[UserContext, Depends(require_interactive_user)],
    session: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
    origin: Annotated[str | None, Header()] = None,
    x_csrf_token: Annotated[str | None, Header(alias="X-CSRF-Token")] = None,
    tg_hv_csrf: Annotated[str | None, Cookie(alias=HV_CSRF_COOKIE_NAME)] = None,
) -> HighValueApproveResponse:
    """Trusted out-of-band human browser approval (rejects eval/MCP tokens with 403)."""
    _validate_origin(origin, settings)
    if not x_csrf_token or not tg_hv_csrf or not hmac.compare_digest(x_csrf_token, tg_hv_csrf):
        raise ForbiddenError("Invalid or missing CSRF token.", code="CSRF_INVALID")

    response.headers["Cache-Control"] = "no-store"
    return ConfirmationService(session, settings).approve_high_value_order(
        user_ctx=current_user,
        confirmation_record_id=payload.confirmation_record_id,
        submitted_snapshot_hash=payload.cart_snapshot_hash,
    )


@router.post("", response_model=OrderSchema, status_code=status.HTTP_201_CREATED)
def place_order(
    payload: PlaceOrderRequest,
    current_user: Annotated[UserContext, Depends(get_current_user)],
    session: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> OrderSchema:
    return OrderService(session, settings).place_order(
        user_id=current_user.user_id,
        confirmation_id=payload.confirmation_id,
    )


@router.get("", response_model=list[OrderSchema])
def list_orders(
    current_user: Annotated[UserContext, Depends(get_current_user)],
    session: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> list[OrderSchema]:
    return OrderService(session, settings).list_orders(user_id=current_user.user_id)


@router.get("/{order_id}", response_model=OrderSchema)
def get_order(
    order_id: uuid.UUID,
    current_user: Annotated[UserContext, Depends(get_current_user)],
    session: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> OrderSchema:
    return OrderService(session, settings).get_order(
        user_id=current_user.user_id,
        order_id=order_id,
    )


@router.get("/{order_id}/track", response_model=OrderSchema)
def track_order(
    order_id: uuid.UUID,
    current_user: Annotated[UserContext, Depends(get_current_user)],
    session: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> OrderSchema:
    return OrderService(session, settings).track_order(
        user_id=current_user.user_id,
        order_id=order_id,
    )


@router.post("/{order_id}/cancel", response_model=OrderSchema)
def cancel_order(
    order_id: uuid.UUID,
    payload: CancelOrderRequest,
    current_user: Annotated[UserContext, Depends(get_current_user)],
    session: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> OrderSchema:
    return OrderService(session, settings).cancel_order(
        user_id=current_user.user_id,
        order_id=order_id,
        reason=payload.reason,
    )
