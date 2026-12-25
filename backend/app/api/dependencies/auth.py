"""FastAPI dependencies for bearer authentication, interactive-user gating, and rate limiting."""

from __future__ import annotations

import threading
import time
from collections import defaultdict, deque
from typing import Annotated

from fastapi import Depends, Header, Request
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.database import get_db
from app.core.exceptions import AuthenticationError, ForbiddenError, RateLimitError
from app.core.security import UserContext
from app.services.auth_service import AuthService


class SlidingWindowRateLimiter:
    """Thread-safe per-IP sliding-window rate limiter (used on POST /api/eval/token)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def check(self, key: str, *, limit: int, window_seconds: int = 60) -> None:
        now = time.monotonic()
        cutoff = now - window_seconds
        with self._lock:
            bucket = self._hits[key]
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if len(bucket) >= limit:
                raise RateLimitError(
                    f"Rate limit exceeded ({limit} requests per {window_seconds}s).",
                    code="RATE_LIMITED",
                )
            bucket.append(now)

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


eval_rate_limiter = SlidingWindowRateLimiter()


def _extract_bearer_token(authorization: str | None) -> str:
    if not authorization:
        raise AuthenticationError("Missing Authorization header.", code="MISSING_TOKEN")
    parts = authorization.strip().split(" ", 1)
    if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1].strip():
        raise AuthenticationError("Invalid Authorization header format.", code="INVALID_TOKEN")
    return parts[1].strip()


def get_current_user(
    session: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
    authorization: Annotated[str | None, Header()] = None,
) -> UserContext:
    token = _extract_bearer_token(authorization)
    service = AuthService(session, settings)
    return service.authenticate_bearer_token(token)


def get_optional_current_user(
    session: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
    authorization: Annotated[str | None, Header()] = None,
) -> UserContext | None:
    if not authorization:
        return None
    token = _extract_bearer_token(authorization)
    service = AuthService(session, settings)
    return service.authenticate_bearer_token(token)


def require_interactive_user(
    current_user: Annotated[UserContext, Depends(get_current_user)],
) -> UserContext:
    """Reject eval tokens and non-interactive sessions (used for high-value human approval)."""
    if current_user.is_eval_user or current_user.auth_method != "supabase":
        raise ForbiddenError(
            "An interactive authenticated user session is required for this action.",
            code="INTERACTIVE_SESSION_REQUIRED",
        )
    return current_user


def enforce_eval_rate_limit(
    request: Request,
    settings: Annotated[Settings, Depends(get_settings)],
) -> None:
    client_ip = request.client.host if request.client else "unknown"
    eval_rate_limiter.check(
        f"eval:{client_ip}",
        limit=settings.eval_token_rate_limit_per_minute,
        window_seconds=60,
    )
