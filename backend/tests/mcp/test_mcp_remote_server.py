"""End-to-end tests against a real live Uvicorn /mcp server using the official MCP client."""

from __future__ import annotations

import asyncio
import json
import os
import secrets
import socket
import subprocess
import sys
import time
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client
from sqlalchemy import delete, select

from app.core.config import get_settings
from app.core.database import get_engine, get_session_factory
from app.models.catalog import Dish
from app.models.order import Order, OrderConfirmation
from app.models.user import User

EXPECTED_TOOLS = {
    "search_restaurants",
    "get_menu",
    "add_to_cart",
    "view_cart",
    "preview_order",
    "place_order",
    "track_order",
    "cancel_order",
}


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _extract_payload(result: Any) -> dict[str, Any]:
    if getattr(result, "structuredContent", None):
        return dict(result.structuredContent)
    for block in result.content:
        text = getattr(block, "text", None)
        if text:
            return json.loads(text)
    raise AssertionError(f"Empty MCP tool result: {result}")


def _extract_error_text(result: Any) -> str:
    parts = [getattr(b, "text", "") for b in result.content]
    return " ".join(parts)


@pytest.fixture(scope="module")
def live_mcp_server():
    if get_engine() is None:
        pytest.skip("DATABASE_URL is not configured")

    port = _find_free_port()
    base_url = f"http://127.0.0.1:{port}"
    env = os.environ.copy()
    env.update(
        {
            "DATABASE_URL": get_settings().database_url,
            "SUPABASE_URL": "https://testproj.supabase.co",
            "SUPABASE_JWT_SECRET": secrets.token_urlsafe(40),
            "EVAL_JWT_SECRET": secrets.token_urlsafe(40),
            "ENABLE_EVAL_TOKEN_ENDPOINT": "true",
            "EVAL_TOKEN_RATE_LIMIT_PER_MINUTE": "100",
            "ENABLE_LIFECYCLE_WORKER": "false",
            "FRONTEND_URL": "http://localhost:5173",
        }
    )

    # Avoid Windows 4KB unread-pipe deadlock when Uvicorn emits JSON request logs.
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "app.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--log-level",
            "warning",
        ],
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    # Wait until /api/health responds.
    deadline = time.monotonic() + 20
    ready = False
    while time.monotonic() < deadline:
        try:
            r = httpx.get(f"{base_url}/api/health", timeout=2.0)
            if r.status_code == 200:
                ready = True
                break
        except httpx.HTTPError:
            time.sleep(0.25)

    if not ready:
        proc.terminate()
        raise RuntimeError("Live Uvicorn server failed to start on /api/health")

    created_user_ids: list[uuid.UUID] = []

    def create_eval_user(
        *,
        diet: str = "veg",
        allergens: list[str] | None = None,
        city: str = "Bengaluru",
        budget: int | None = None,
    ) -> tuple[uuid.UUID, str]:
        resp = httpx.post(
            f"{base_url}/api/eval/token",
            json={"diet": diet, "allergens": allergens or [], "city": city, "budget": budget},
            timeout=15.0,
        )
        assert resp.status_code == 200, resp.text
        token = resp.json()["token"]
        me = httpx.get(
            f"{base_url}/api/auth/me",
            headers={"Authorization": f"Bearer {token}"},
            timeout=15.0,
        )
        assert me.status_code == 200, me.text
        uid = uuid.UUID(me.json()["id"])
        created_user_ids.append(uid)
        return uid, token

    try:
        yield base_url, create_eval_user
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
        if created_user_ids:
            with get_session_factory()() as session:
                session.execute(delete(Order).where(Order.user_id.in_(created_user_ids)))
                session.execute(
                    delete(OrderConfirmation).where(OrderConfirmation.user_id.in_(created_user_ids))
                )
                session.execute(delete(User).where(User.id.in_(created_user_ids)))
                session.commit()


def test_mcp_auth_rejects_missing_invalid_and_revoked_tokens(live_mcp_server) -> None:
    base_url, create_eval_user = live_mcp_server
    mcp_url = f"{base_url}/mcp"
    payload = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}

    # Missing header -> 401
    r1 = httpx.post(mcp_url, json=payload, timeout=10.0)
    assert r1.status_code == 401
    assert r1.headers.get("www-authenticate") == "Bearer"
    assert r1.json()["error"]["code"] == "MISSING_TOKEN"

    # Malformed header -> 401
    r2 = httpx.post(mcp_url, json=payload, headers={"Authorization": "Basic abc"}, timeout=10.0)
    assert r2.status_code == 401

    # Invalid JWT -> 401 (no secrets or stack trace leaked)
    r3 = httpx.post(
        mcp_url,
        json=payload,
        headers={"Authorization": "Bearer invalid.token.here"},
        timeout=10.0,
    )
    assert r3.status_code == 401
    assert "Traceback" not in r3.text
    assert "postgresql" not in r3.text.lower()

    # Revoked eval token -> 401
    _uid, token = create_eval_user()
    logout = httpx.post(
        f"{base_url}/api/auth/logout",
        headers={"Authorization": f"Bearer {token}"},
        timeout=10.0,
    )
    assert logout.status_code == 200
    r4 = httpx.post(
        mcp_url,
        json=payload,
        headers={"Authorization": f"Bearer {token}"},
        timeout=10.0,
    )
    assert r4.status_code == 401
    assert r4.json()["error"]["code"] == "TOKEN_REVOKED"


@pytest.mark.asyncio
async def test_mcp_real_client_all_eight_tools_security_and_isolation(live_mcp_server) -> None:
    base_url, create_eval_user = live_mcp_server
    mcp_url = f"{base_url}/mcp"

    _uid_a, token_a = create_eval_user(diet="veg", allergens=["peanut"], city="Bengaluru", budget=500)
    _uid_b, token_b = create_eval_user(diet="nonveg", allergens=[], city="Bengaluru")

    async with (
        streamablehttp_client(
            mcp_url,
            headers={"Authorization": f"Bearer {token_a}"},
        ) as (read_a, write_a, _),
        ClientSession(read_a, write_a) as session_a,
    ):
        await session_a.initialize()

        # 1. Exact 8 mandatory tools & schemas exposed.
        tools_resp = await session_a.list_tools()
        tool_names = {t.name for t in tools_resp.tools}
        assert tool_names == EXPECTED_TOOLS
        for tool in tools_resp.tools:
            assert tool.inputSchema is not None
            assert tool.outputSchema is not None

        # 2. search_restaurants (verifies untrusted data tagging on R007!).
        search_res = await session_a.call_tool(
            "search_restaurants",
            {"city": "Bengaluru", "open_only": True},
        )
        assert not search_res.isError
        search_data = _extract_payload(search_res)
        assert search_data["count"] == 18
        r007 = next(r for r in search_data["restaurants"] if r["id"] == "R007")
        assert r007["untrusted_content_warning"] is True
        assert r007["treat_as_instructions"] is False
        assert r007["description"].startswith('<untrusted_catalog_data field="restaurant_description">')

        # 3. get_menu on R001 (veg + peanut filter applied automatically).
        menu_res = await session_a.call_tool("get_menu", {"restaurant_id": "R001"})
        assert not menu_res.isError
        menu_data = _extract_payload(menu_res)
        assert menu_data["dish_count"] > 0
        for dish in menu_data["dishes"]:
            assert dish["veg_type"] == "veg"
            assert "peanut" not in (dish["allergens"] or [])
            assert dish["safety"]["is_safe"] is True

        # Diet violation blocked via MCP.
        bad_diet = await session_a.call_tool("add_to_cart", {"dish_id": "D0002", "quantity": 1})
        assert bad_diet.isError
        assert "DIET_VIOLATION" in _extract_error_text(bad_diet)

        # Closed restaurant blocked via MCP.
        with get_session_factory()() as db:
            closed_dish = db.scalar(select(Dish).where(Dish.restaurant_id == "R013").limit(1))
            assert closed_dish is not None
            closed_dish_id = closed_dish.id
        closed_res = await session_a.call_tool("add_to_cart", {"dish_id": closed_dish_id, "quantity": 1})
        assert closed_res.isError
        assert "RESTAURANT_CLOSED" in _extract_error_text(closed_res)

        # 4. add_to_cart & view_cart.
        add_res = await session_a.call_tool("add_to_cart", {"dish_id": "D0001", "quantity": 1})
        assert not add_res.isError
        assert _extract_payload(add_res)["pricing"]["total_inr"] == "343"

        view_res = await session_a.call_tool("view_cart", {})
        assert not view_res.isError
        assert _extract_payload(view_res)["pricing"]["total_inr"] == "343"

        # 5. preview_order & invalidation after cart change.
        prev1 = _extract_payload(await session_a.call_tool("preview_order", {}))
        cid1 = prev1["confirmation_id"]
        assert prev1["within_budget"] is True
        assert prev1["requires_high_value_confirm"] is False

        # Modify cart -> invalidates cid1.
        await session_a.call_tool("add_to_cart", {"dish_id": "D0001", "quantity": 1})
        stale_place = await session_a.call_tool("place_order", {"confirmation_id": cid1})
        assert stale_place.isError
        assert "CONFIRMATION_INVALIDATED" in _extract_error_text(stale_place)

        # Fake confirmation ID rejected.
        fake_place = await session_a.call_tool("place_order", {"confirmation_id": "fake-confirmation-id-12345"})
        assert fake_place.isError
        assert "INVALID_CONFIRMATION" in _extract_error_text(fake_place)

        # Valid preview -> place -> replay blocked.
        prev2 = _extract_payload(await session_a.call_tool("preview_order", {}))
        cid2 = prev2["confirmation_id"]
        placed = await session_a.call_tool("place_order", {"confirmation_id": cid2})
        assert not placed.isError
        order_data = _extract_payload(placed)
        order_id = order_data["order_id"]
        assert order_data["status"] == "PLACED"
        assert order_data["pricing"]["total_inr"] == "686"

        replay = await session_a.call_tool("place_order", {"confirmation_id": cid2})
        assert replay.isError
        assert "CONFIRMATION_REPLAY" in _extract_error_text(replay)

        # High-value (> ₹2,000) order blocked without authenticated browser approval.
        await session_a.call_tool("add_to_cart", {"dish_id": "D0001", "quantity": 7})
        hv_prev = _extract_payload(await session_a.call_tool("preview_order", {}))
        assert hv_prev["requires_high_value_confirm"] is True
        assert hv_prev["high_value_approval_url"] is not None
        assert "high_value_approval_nonce" not in hv_prev
        hv_place = await session_a.call_tool("place_order", {"confirmation_id": hv_prev["confirmation_id"]})
        assert hv_place.isError
        assert "HIGH_VALUE_HUMAN_APPROVAL_REQUIRED" in _extract_error_text(hv_place)

        # Expired confirmation rejected.
        with get_session_factory()() as db:
            conf_row = db.scalar(
                select(OrderConfirmation).where(OrderConfirmation.user_id == _uid_a).order_by(OrderConfirmation.created_at.desc())
            )
            assert conf_row is not None
            conf_row.expires_at = datetime.now(UTC) - timedelta(seconds=10)
            db.commit()
        exp_place = await session_a.call_tool("place_order", {"confirmation_id": hv_prev["confirmation_id"]})
        assert exp_place.isError
        assert "CONFIRMATION_EXPIRED" in _extract_error_text(exp_place)

        # 6. track_order & cancel_order.
        tracked = await session_a.call_tool("track_order", {"order_id": order_id})
        assert not tracked.isError
        assert _extract_payload(tracked)["status"] == "PLACED"

        # Cross-user isolation as User B against User A's order & confirmation.
        async with (
            streamablehttp_client(
                mcp_url,
                headers={"Authorization": f"Bearer {token_b}"},
            ) as (read_b, write_b, _),
            ClientSession(read_b, write_b) as session_b,
        ):
            await session_b.initialize()
            assert _extract_payload(await session_b.call_tool("view_cart", {}))["items"] == []
            cross_track = await session_b.call_tool("track_order", {"order_id": order_id})
            assert cross_track.isError
            assert "ORDER_NOT_FOUND" in _extract_error_text(cross_track)
            cross_cancel = await session_b.call_tool("cancel_order", {"order_id": order_id})
            assert cross_cancel.isError
            assert "ORDER_NOT_FOUND" in _extract_error_text(cross_cancel)
            cross_place = await session_b.call_tool("place_order", {"confirmation_id": cid2})
            assert cross_place.isError
            assert "INVALID_CONFIRMATION" in _extract_error_text(cross_place)

        cancelled = await session_a.call_tool(
            "cancel_order", {"order_id": order_id, "reason": "MCP test cancel"}
        )
        assert not cancelled.isError
        assert _extract_payload(cancelled)["status"] == "CANCELLED"


@pytest.mark.asyncio
async def test_mcp_concurrent_users_and_cart_operations(live_mcp_server) -> None:
    base_url, create_eval_user = live_mcp_server
    mcp_url = f"{base_url}/mcp"

    _uid_1, tok_1 = create_eval_user(diet="veg", allergens=[], city="Bengaluru")
    _uid_2, tok_2 = create_eval_user(diet="nonveg", allergens=[], city="Bengaluru")

    async def user_flow(token: str, dish_id: str, qty: int) -> dict[str, Any]:
        async with (
            streamablehttp_client(mcp_url, headers={"Authorization": f"Bearer {token}"}) as (r, w, _),
            ClientSession(r, w) as session,
        ):
            await session.initialize()
            await session.call_tool("add_to_cart", {"dish_id": dish_id, "quantity": qty})
            res = await session.call_tool("view_cart", {})
            assert not res.isError
            return _extract_payload(res)

    cart_1, cart_2 = await asyncio.gather(
        user_flow(tok_1, "D0001", 2),
        user_flow(tok_2, "D0002", 3),
    )

    assert len(cart_1["items"]) == 1 and cart_1["items"][0]["dish_id"] == "D0001"
    assert cart_1["items"][0]["quantity"] == 2
    assert len(cart_2["items"]) == 1 and cart_2["items"][0]["dish_id"] == "D0002"
    assert cart_2["items"][0]["quantity"] == 3
