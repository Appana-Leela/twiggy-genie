"""Persistent, restart-safe database-backed order lifecycle simulator.

Transitions:
    PLACED -> ACCEPTED -> PREPARING -> OUT_FOR_DELIVERY -> DELIVERED

Uses PostgreSQL `next_transition_at` and `SELECT ... FOR UPDATE SKIP LOCKED` so
pending transitions survive server restarts and work safely across multiple workers.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import get_engine, get_session_factory
from app.repositories.order_repository import OrderRepository
from app.services.order_service import NEXT_ORDER_STATUS

logger = logging.getLogger("twiggy_genie.lifecycle_worker")

STATUS_MESSAGES: dict[str, str] = {
    "ACCEPTED": "Restaurant accepted your order.",
    "PREPARING": "Kitchen is preparing your dishes.",
    "OUT_FOR_DELIVERY": "Delivery partner is on the way.",
    "DELIVERED": "Order delivered. Enjoy your meal!",
}


def advance_due_orders(
    session: Session,
    *,
    step_seconds: int = 20,
    now: datetime | None = None,
    limit: int = 50,
) -> int:
    """Advance all due orders by one valid state step inside a transaction."""
    ts = now or datetime.now(UTC)
    repo = OrderRepository(session)
    due_orders = repo.lock_due_orders(now=ts, limit=limit)
    transitioned = 0

    for order in due_orders:
        next_status = NEXT_ORDER_STATUS.get(order.status)
        if next_status is None:
            order.next_transition_at = None
            continue
        prev_status = order.status
        order.status = next_status
        order.next_transition_at = (
            ts + timedelta(seconds=step_seconds)
            if NEXT_ORDER_STATUS.get(next_status) is not None
            else None
        )
        repo.add_event(
            order_id=order.id,
            user_id=order.user_id,
            from_status=prev_status,
            to_status=next_status,
            message=STATUS_MESSAGES.get(next_status, f"Order moved to {next_status}."),
        )
        transitioned += 1

    if transitioned:
        session.commit()
    return transitioned


async def run_lifecycle_worker(stop_event: asyncio.Event) -> None:
    """Background loop polling PostgreSQL for due order transitions."""
    settings = get_settings()
    logger.info(
        "Order lifecycle worker started (step=%ss, poll=%ss)",
        settings.order_lifecycle_step_seconds,
        settings.order_lifecycle_poll_seconds,
    )
    while not stop_event.is_set():
        try:
            if get_engine() is not None:
                with get_session_factory()() as session:
                    count = advance_due_orders(
                        session,
                        step_seconds=settings.order_lifecycle_step_seconds,
                    )
                    if count:
                        logger.info("Advanced %d order(s) via persistent lifecycle worker", count)
        except Exception:
            logger.exception("Error during order lifecycle worker tick")

        try:
            await asyncio.wait_for(stop_event.wait(), timeout=settings.order_lifecycle_poll_seconds)
        except TimeoutError:
            continue
    logger.info("Order lifecycle worker stopped")
