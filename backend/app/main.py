"""Twiggy Genie FastAPI application entrypoint.

Mounts REST commerce APIs, Genie AI SSE routes, authentication/eval endpoints,
persistent order lifecycle simulator, and the remote Streamable HTTP MCP server at /mcp.
"""

import asyncio
import logging
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.agent.sanitizer import redact_secrets
from app.api.routes.auth import router as auth_router
from app.api.routes.cart import router as cart_router
from app.api.routes.eval import router as eval_router
from app.api.routes.genie import router as genie_router
from app.api.routes.health import router as health_router
from app.api.routes.orders import router as orders_router
from app.api.routes.profile import router as profile_router
from app.api.routes.restaurants import router as restaurants_router
from app.core.config import get_settings
from app.core.database import reset_engine
from app.core.exceptions import DomainError
from app.core.logging import configure_logging
from app.mcp.server import attach_mcp, create_mcp_server
from app.workers.order_lifecycle import run_lifecycle_worker

logger = logging.getLogger("twiggy_genie.app")


def create_app() -> FastAPI:
    settings = get_settings()
    mcp_instance = create_mcp_server()

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        cur_settings = get_settings()
        configure_logging(cur_settings.log_level)
        cur_settings.validate_auth_configuration()
        logger.info(
            "Starting %s v%s (env=%s)",
            cur_settings.app_name,
            cur_settings.app_version,
            cur_settings.app_env,
        )
        stop_event = asyncio.Event()
        worker_task: asyncio.Task[None] | None = None
        if cur_settings.enable_lifecycle_worker:
            worker_task = asyncio.create_task(run_lifecycle_worker(stop_event))
        try:
            async with mcp_instance.session_manager.run():
                yield
        finally:
            stop_event.set()
            if worker_task is not None:
                await worker_task
            reset_engine()
            logger.info("Shutting down %s", cur_settings.app_name)

    application = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        description=(
            "Twiggy Genie AI-powered food commerce platform with remote MCP server at /mcp."
        ),
        lifespan=lifespan,
    )

    application.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["X-CSRF-Token", "X-Request-ID"],
    )

    @application.middleware("http")
    async def request_logging_middleware(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        request_id = request.headers.get("X-Request-ID") or str(uuid.uuid4())
        start = time.perf_counter()
        response = await call_next(request)
        duration_ms = round((time.perf_counter() - start) * 1000, 2)
        response.headers["X-Request-ID"] = request_id
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        logger.info(
            "http_request",
            extra={
                "request_id": request_id,
                "method": request.method,
                "path": request.url.path,
                "status_code": response.status_code,
                "duration_ms": duration_ms,
            },
        )
        return response

    @application.exception_handler(DomainError)
    async def domain_error_handler(_request: Request, exc: DomainError) -> JSONResponse:
        headers = {"WWW-Authenticate": "Bearer"} if exc.status_code == 401 else None
        return JSONResponse(
            status_code=exc.status_code,
            content={"detail": redact_secrets(exc.message), "code": exc.code},
            headers=headers,
        )

    application.include_router(health_router)
    application.include_router(auth_router)
    application.include_router(eval_router)
    application.include_router(profile_router)
    application.include_router(restaurants_router)
    application.include_router(cart_router)
    application.include_router(orders_router)
    application.include_router(genie_router)
    attach_mcp(application, mcp_instance)
    return application


app = create_app()
