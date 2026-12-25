"""Per-user Bearer authentication middleware and ContextVar isolation for /mcp.

Security invariants:
1. Every HTTP request to /mcp MUST carry a valid `Authorization: Bearer <token>`.
2. `user_id` is stored strictly in a per-request Python ContextVar set ONLY after
   cryptographic verification via `AuthService.authenticate_bearer_token()`.
3. Client/LLM arguments can NEVER supply or override `user_id`.
4. Missing, invalid, expired, or revoked tokens return HTTP 401 before touching MCP.
5. Error responses are structured, non-sensitive, and never leak stack traces or secrets.
"""

from __future__ import annotations

import json
import logging
from contextvars import ContextVar
from typing import Any

import anyio

from app.agent.sanitizer import redact_secrets
from app.core.config import get_settings
from app.core.database import get_session_factory
from app.core.exceptions import AuthenticationError, DomainError
from app.core.security import UserContext
from app.services.auth_service import AuthService

logger = logging.getLogger("twiggy_genie.mcp.auth")

_current_mcp_user: ContextVar[UserContext | None] = ContextVar("current_mcp_user", default=None)


def get_current_mcp_user() -> UserContext:
    """Return the verified UserContext for the active MCP HTTP request."""
    user = _current_mcp_user.get()
    if user is None:
        raise AuthenticationError("Authenticated MCP user context is missing.", code="UNAUTHORIZED")
    return user


async def _send_json_error(
    send: Any,
    *,
    status_code: int,
    code: str,
    message: str,
    include_www_auth: bool = False,
) -> None:
    body = json.dumps(
        {
            "error": {
                "code": code,
                "message": redact_secrets(message),
            }
        }
    ).encode("utf-8")
    headers: list[tuple[bytes, bytes]] = [
        (b"content-type", b"application/json"),
        (b"content-length", str(len(body)).encode("ascii")),
    ]
    if include_www_auth:
        headers.append((b"www-authenticate", b"Bearer"))
    await send({"type": "http.response.start", "status": status_code, "headers": headers})
    await send({"type": "http.response.body", "body": body})


class MCPBearerAuthMiddleware:
    """Pure ASGI middleware enforcing Bearer auth and zero-leak ContextVar cleanup."""

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        raw_headers: list[tuple[bytes, bytes]] = scope.get("headers", [])
        auth_header: str | None = None
        for key, value in raw_headers:
            if key.lower() == b"authorization":
                auth_header = value.decode("latin-1")
                break

        if not auth_header:
            await _send_json_error(
                send,
                status_code=401,
                code="MISSING_TOKEN",
                message="Authorization Bearer token is required for /mcp.",
                include_www_auth=True,
            )
            return

        parts = auth_header.strip().split(" ", 1)
        if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1].strip():
            await _send_json_error(
                send,
                status_code=401,
                code="INVALID_TOKEN",
                message="Authorization header must use Bearer token format.",
                include_www_auth=True,
            )
            return

        bearer_token = parts[1].strip()
        settings = get_settings()

        def _authenticate() -> UserContext:
            with get_session_factory()() as session:
                return AuthService(session, settings).authenticate_bearer_token(bearer_token)

        try:
            user_ctx = await anyio.to_thread.run_sync(_authenticate)
        except DomainError as exc:
            await _send_json_error(
                send,
                status_code=exc.status_code,
                code=exc.code,
                message=exc.message,
                include_www_auth=exc.status_code == 401,
            )
            return
        except Exception:
            logger.exception("Unexpected error during MCP bearer authentication")
            await _send_json_error(
                send,
                status_code=500,
                code="AUTH_INTERNAL_ERROR",
                message="Authentication service encountered an internal error.",
            )
            return

        token_reset = _current_mcp_user.set(user_ctx)
        try:
            await self.app(scope, receive, send)
        finally:
            _current_mcp_user.reset(token_reset)
