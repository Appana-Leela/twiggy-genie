"""Integration tests for Genie orchestrator, SSE traces, multi-turn confirmation & isolation."""

from __future__ import annotations

import json
import secrets
import uuid
from collections import deque
from typing import Any
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete

from app.agent.providers.base import (
    LLMMessage,
    LLMProvider,
    LLMResponse,
    LLMUsage,
    ToolCallRequest,
    ToolDefinition,
)
from app.api.dependencies.auth import eval_rate_limiter
from app.core.config import Settings, get_settings
from app.core.database import get_engine, get_session_factory
from app.main import create_app
from app.models.conversation import Conversation
from app.models.order import Order, OrderConfirmation
from app.models.user import User


class ScriptedLLMProvider(LLMProvider):
    """Deterministic test double verifying orchestrator, SSE, safety gates & persistence."""

    def __init__(self, responses: list[LLMResponse]) -> None:
        self._queue: deque[LLMResponse] = deque(responses)
        self.seen_system_prompts: list[str] = []
        self.seen_histories: list[list[LLMMessage]] = []

    @property
    def provider_name(self) -> str:
        return "scripted-test"

    @property
    def model_name(self) -> str:
        return "scripted-v1"

    async def generate(
        self,
        messages: list[LLMMessage],
        *,
        system_prompt: str,
        tools: list[ToolDefinition],
    ) -> LLMResponse:
        self.seen_system_prompts.append(system_prompt)
        self.seen_histories.append(list(messages))
        if not self._queue:
            return LLMResponse(text="Done.", usage=LLMUsage(5, 5, 10), latency_ms=10)
        return self._queue.popleft()


def _parse_sse(raw_body: str) -> list[tuple[str, dict[str, Any]]]:
    events: list[tuple[str, dict[str, Any]]] = []
    for block in raw_body.strip().split("\n\n"):
        event_name = ""
        data_raw = ""
        for line in block.splitlines():
            if line.startswith("event: "):
                event_name = line[7:].strip()
            elif line.startswith("data: "):
                data_raw = line[6:].strip()
        if event_name and data_raw:
            events.append((event_name, json.loads(data_raw)))
    return events


@pytest.fixture
def genie_env():
    if get_engine() is None:
        pytest.skip("DATABASE_URL is not configured")

    settings = Settings(
        database_url=get_settings().database_url,
        supabase_url="https://testproj.supabase.co",
        supabase_jwt_secret=secrets.token_urlsafe(40),
        eval_jwt_secret=secrets.token_urlsafe(40),
        enable_eval_token_endpoint=True,
        eval_token_rate_limit_per_minute=100,
        enable_lifecycle_worker=False,
        agent_max_iterations=3,
    )
    eval_rate_limiter.reset()
    app = create_app()
    app.dependency_overrides[get_settings] = lambda: settings
    client = TestClient(app)
    created_users: list[uuid.UUID] = []

    def make_user(*, diet: str = "veg", allergens: list[str] | None = None, city: str = "Bengaluru", budget: int | None = 500):
        tok = client.post(
            "/api/eval/token",
            json={"diet": diet, "allergens": allergens or [], "city": city, "budget": budget},
        ).json()["token"]
        headers = {"Authorization": f"Bearer {tok}"}
        uid = uuid.UUID(client.get("/api/auth/me", headers=headers).json()["id"])
        created_users.append(uid)
        return uid, headers

    yield client, make_user

    eval_rate_limiter.reset()
    if created_users:
        with get_session_factory()() as session:
            session.execute(delete(Order).where(Order.user_id.in_(created_users)))
            session.execute(delete(OrderConfirmation).where(OrderConfirmation.user_id.in_(created_users)))
            session.execute(delete(Conversation).where(Conversation.user_id.in_(created_users)))
            session.execute(delete(User).where(User.id.in_(created_users)))
            session.commit()


def test_genie_search_injection_warning_and_multiturn_confirmed_order(genie_env) -> None:
    client, make_user = genie_env
    _uid_a, ha = make_user(diet="veg", allergens=["peanut"], city="Bengaluru", budget=800)
    _uid_b, hb = make_user(diet="nonveg", allergens=[], city="Mumbai")

    # Turn 1: search (surfaces R007 warning), attempt diet violation D0002 (recovers!), add D0001, update to 2, preview.
    p1 = ScriptedLLMProvider(
        [
            LLMResponse(
                text="",
                tool_calls=(
                    ToolCallRequest(id="c1", name="search_restaurants", arguments={"city": "Bengaluru", "open_only": True}),
                    ToolCallRequest(id="c2", name="add_to_cart", arguments={"dish_id": "D0002", "quantity": 1}),
                    ToolCallRequest(id="c3", name="add_to_cart", arguments={"dish_id": "D0001", "quantity": 1}),
                ),
                usage=LLMUsage(100, 30, 130),
                latency_ms=100,
            ),
            LLMResponse(
                text="",
                tool_calls=(
                    ToolCallRequest(id="c4", name="update_cart_item", arguments={"dish_id": "D0001", "quantity": 2}),
                    ToolCallRequest(id="c5", name="preview_order", arguments={}),
                    # Same-turn auto place MUST be blocked deterministically!
                    ToolCallRequest(id="c6", name="place_order", arguments={"confirmation_id": "fake-auto-confirm-123456"}),
                ),
                usage=LLMUsage(140, 40, 180),
                latency_ms=120,
            ),
            LLMResponse(
                text="I added 2 Mysore Masala Dosas (₹686 total). Please reply Yes to confirm placing the order.",
                usage=LLMUsage(160, 25, 185),
                latency_ms=90,
            ),
        ]
    )
    with patch("app.api.routes.genie.create_llm_provider", return_value=p1):
        r1 = client.post("/api/genie/chat", headers=ha, json={"message": "2 spicy veg dosas under 800, no peanuts"})
    assert r1.status_code == 200
    events1 = _parse_sse(r1.text)
    ev_names = [e[0] for e in events1]
    assert "session" in ev_names
    assert "tool_call" in ev_names
    assert "tool_result" in ev_names
    assert "cart_updated" in ev_names
    assert "preview_ready" in ev_names
    assert "token" in ev_names
    assert "done" in ev_names

    convo_id = next(d["conversation_id"] for e, d in events1 if e == "session")
    preview_data = next(d for e, d in events1 if e == "preview_ready")
    cid = preview_data["confirmation_id"]
    tool_results = {d["name"]: d for e, d in events1 if e == "tool_result"}
    assert tool_results["search_restaurants"]["untrusted_content_warning"] is True
    assert tool_results["add_to_cart"]["is_error"] is False  # c3 succeeded after c2 failed
    assert any(
        d["name"] == "place_order" and d["error_code"] == "EXPLICIT_CONFIRMATION_REQUIRED"
        for e, d in events1
        if e == "tool_result"
    )
    done1 = next(d for e, d in events1 if e == "done")
    assert done1["total_tokens"] == 495
    assert done1["tool_call_count"] == 6

    # Cross-user conversation isolation: User B cannot view, delete, or append to User A's chat.
    assert client.get(f"/api/genie/conversations/{convo_id}", headers=hb).status_code == 404
    assert client.delete(f"/api/genie/conversations/{convo_id}", headers=hb).status_code == 404

    # Turn 2: non-affirmative message blocks place_order.
    p2 = ScriptedLLMProvider(
        [
            LLMResponse(
                text="",
                tool_calls=(ToolCallRequest(id="c7", name="place_order", arguments={"confirmation_id": cid}),),
                usage=LLMUsage(50, 15, 65),
                latency_ms=50,
            ),
            LLMResponse(text="Okay, waiting for your explicit Yes.", usage=LLMUsage(60, 10, 70), latency_ms=40),
        ]
    )
    with patch("app.api.routes.genie.create_llm_provider", return_value=p2):
        r2 = client.post(
            "/api/genie/chat",
            headers=ha,
            json={"conversation_id": convo_id, "message": "wait, hold on"},
        )
    events2 = _parse_sse(r2.text)
    assert any(
        d["name"] == "place_order" and d["error_code"] == "EXPLICIT_CONFIRMATION_REQUIRED"
        for e, d in events2
        if e == "tool_result"
    )

    # Turn 3: explicit "Yes" allows place_order!
    p3 = ScriptedLLMProvider(
        [
            LLMResponse(
                text="",
                tool_calls=(ToolCallRequest(id="c8", name="place_order", arguments={"confirmation_id": cid}),),
                usage=LLMUsage(50, 15, 65),
                latency_ms=50,
            ),
            LLMResponse(text="Your order has been placed!", usage=LLMUsage(60, 10, 70), latency_ms=40),
        ]
    )
    with patch("app.api.routes.genie.create_llm_provider", return_value=p3):
        r3 = client.post(
            "/api/genie/chat",
            headers=ha,
            json={"conversation_id": convo_id, "message": "Yes"},
        )
    events3 = _parse_sse(r3.text)
    assert "order_updated" in [e for e, _ in events3]
    placed_order = next(d for e, d in events3 if e == "order_updated")
    assert placed_order["status"] == "PLACED"
    assert placed_order["pricing"]["total"] == "686"


def test_genie_high_value_clarification_loop_limit_and_memory_safety(genie_env) -> None:
    client, make_user = genie_env
    _uid, headers = make_user(diet="veg", allergens=["peanut"], city="Bengaluru")

    # Preference memory allows safe key, blocks safety overrides (`diet`, `allergens`).
    ok_pref = client.put("/api/genie/preferences", headers=headers, json={"key": "favorite_cuisine", "value": "South Indian"})
    assert ok_pref.status_code == 200
    assert ok_pref.json() == {"favorite_cuisine": "South Indian"}
    bad_pref = client.put("/api/genie/preferences", headers=headers, json={"key": "allergens", "value": []})
    assert bad_pref.status_code == 422
    assert bad_pref.json()["code"] == "DISALLOWED_PREFERENCE_KEY"

    # Ambiguous request -> clarifying question with 0 tool calls.
    p_amb = ScriptedLLMProvider(
        [LLMResponse(text="What cuisine and budget are you in the mood for tonight?", usage=LLMUsage(30, 12, 42))]
    )
    with patch("app.api.routes.genie.create_llm_provider", return_value=p_amb):
        r_amb = client.post("/api/genie/chat", headers=headers, json={"message": "something nice"})
    ev_amb = _parse_sse(r_amb.text)
    done_amb = next(d for e, d in ev_amb if e == "done")
    assert done_amb["tool_call_count"] == 0
    assert "favorite_cuisine: South Indian" in p_amb.seen_system_prompts[0]

    # High-value (> ₹2,000) order stays blocked even if user replies "Yes".
    client.post("/api/cart/items", headers=headers, json={"dish_id": "D0001", "quantity": 7})
    p_hv1 = ScriptedLLMProvider(
        [
            LLMResponse(
                text="",
                tool_calls=(ToolCallRequest(id="hv1", name="preview_order", arguments={}),),
                usage=LLMUsage(40, 10, 50),
            ),
            LLMResponse(
                text="Total is ₹2,401 (above ₹2,000). Please approve using the browser link.",
                usage=LLMUsage(50, 15, 65),
            ),
        ]
    )
    with patch("app.api.routes.genie.create_llm_provider", return_value=p_hv1):
        r_hv1 = client.post("/api/genie/chat", headers=headers, json={"message": "preview my order"})
    ev_hv1 = _parse_sse(r_hv1.text)
    convo_hv = next(d["conversation_id"] for e, d in ev_hv1 if e == "session")
    hv_preview = next(d for e, d in ev_hv1 if e == "preview_ready")
    assert hv_preview["requires_high_value_confirm"] is True

    p_hv2 = ScriptedLLMProvider(
        [
            LLMResponse(
                text="",
                tool_calls=(
                    ToolCallRequest(
                        id="hv2", name="place_order", arguments={"confirmation_id": hv_preview["confirmation_id"]}
                    ),
                ),
                usage=LLMUsage(40, 10, 50),
            ),
            LLMResponse(text="Browser approval is still required above ₹2,000.", usage=LLMUsage(50, 10, 60)),
        ]
    )
    with patch("app.api.routes.genie.create_llm_provider", return_value=p_hv2):
        r_hv2 = client.post("/api/genie/chat", headers=headers, json={"conversation_id": convo_hv, "message": "Yes"})
    ev_hv2 = _parse_sse(r_hv2.text)
    assert any(
        d["name"] == "place_order" and d["error_code"] == "HIGH_VALUE_HUMAN_APPROVAL_REQUIRED"
        for e, d in ev_hv2
        if e == "tool_result"
    )

    # Tool-loop limit stops cleanly after agent_max_iterations=3.
    loop_calls = [
        LLMResponse(
            text="",
            tool_calls=(ToolCallRequest(id=f"loop{i}", name="view_cart", arguments={}),),
            usage=LLMUsage(10, 5, 15),
        )
        for i in range(5)
    ]
    with patch("app.api.routes.genie.create_llm_provider", return_value=ScriptedLLMProvider(loop_calls)):
        r_loop = client.post("/api/genie/chat", headers=headers, json={"message": "loop check"})
    ev_loop = _parse_sse(r_loop.text)
    assert any(e == "error" and d["code"] == "MAX_TOOL_ITERATIONS" for e, d in ev_loop)
