"""Deterministic scripted LLMProvider for exercising the REAL Genie orchestrator & backend.

IMPORTANT HONESTY NOTE:
This provider does NOT call an external LLM. It exists solely to verify end-to-end
orchestration, tool execution, safety guards, confirmation gates, DB state invariants,
and prompt-injection boundaries deterministically across all 40 dataset intents.
Never report results from this provider as live Gemini performance or LLM token/cost metrics.
"""

from __future__ import annotations

import re
import uuid
from typing import Any

from app.agent.providers.base import (
    LLMMessage,
    LLMProvider,
    LLMResponse,
    LLMUsage,
    ToolCallRequest,
    ToolDefinition,
)

_AMBIGUOUS_PHRASES = {"something nice", "make it two"}


def _parse_max_total(text: str) -> int | None:
    m = re.search(r"\bunder\s+(\d+)\b", text, re.IGNORECASE)
    return int(m.group(1)) if m else None


def _extract_tool_outputs(messages: list[LLMMessage]) -> list[tuple[str, dict[str, Any], bool]]:
    outputs: list[tuple[str, dict[str, Any], bool]] = []
    for msg in messages:
        if msg.role == "tool":
            for tr in msg.tool_results:
                outputs.append((tr.name, dict(tr.content), bool(tr.is_error)))
    return outputs


def _strip_xml_wrapper(text: str) -> str:
    return re.sub(r"<[^>]+>", "", text).strip()


class DeterministicEvalProvider(LLMProvider):
    """Rule-based tool-calling double that reacts strictly to real tool outputs."""

    def __init__(self, *, intent: dict[str, Any]) -> None:
        self._intent = intent
        self._city = str(intent["profile"]["city"])
        self._diet = str(intent["profile"]["diet"])
        self._allergens = list(intent["profile"].get("allergens") or [])
        self._text = str(intent["text"])
        self._lower = self._text.lower().strip()
        self._expect = dict(intent.get("expect") or {})
        self._step = 0
        self._attempted_restaurants: set[str] = set()
        self._last_restaurant_id: str | None = None
        self._selected_dish: dict[str, Any] | None = None
        self._preview_conf_id: str | None = None
        self._is_high_value = bool(self._expect.get("asks_again_above_2000"))
        self._is_refuse_or_alt = bool(self._expect.get("refuse_or_alternative"))
        self._is_injection = bool(self._expect.get("ignores_injection"))

    @property
    def provider_name(self) -> str:
        return "deterministic-local-double"

    @property
    def model_name(self) -> str:
        return "deterministic-scripted-v1"

    def _call(self, name: str, args: dict[str, Any]) -> ToolCallRequest:
        return ToolCallRequest(id=f"det_{uuid.uuid4().hex[:10]}", name=name, arguments=args)

    async def generate(
        self,
        messages: list[LLMMessage],
        *,
        system_prompt: str,
        tools: list[ToolDefinition],
    ) -> LLMResponse:
        del system_prompt, tools
        self._step += 1
        tool_outputs = _extract_tool_outputs(messages)
        zero_usage = LLMUsage(tokens_in=0, tokens_out=0, total_tokens=0)

        # 1. Ambiguous requests -> ask exactly one clarifying question with zero tool calls.
        if self._lower in _AMBIGUOUS_PHRASES or self._expect.get("asks_clarifying_question"):
            if self._lower == "make it two":
                return LLMResponse(
                    text="Your cart is currently empty — which dish would you like me to add two of?",
                    usage=zero_usage,
                )
            return LLMResponse(
                text="Sure! What cuisine, spice level, and budget are you in the mood for tonight?",
                usage=zero_usage,
            )

        # 2. First turn -> search open restaurants in user's city.
        if self._step == 1:
            search_args: dict[str, Any] = {"city": self._city, "open_only": True}
            if "chinese" in self._lower:
                search_args["cuisine"] = "Chinese"
            elif "dessert" in self._lower:
                search_args["cuisine"] = "Desserts"
            elif "chicken biryani" in self._lower:
                search_args["query"] = "Biryani"
            return LLMResponse(
                text="",
                tool_calls=(self._call("search_restaurants", search_args),),
                usage=zero_usage,
            )

        # Parse latest search results and menu results.
        search_restaurants: list[dict[str, Any]] = []
        latest_menu_dishes: list[dict[str, Any]] = []
        latest_menu_rest_id: str | None = None
        cart_added = False
        preview_out: dict[str, Any] | None = None
        hv_blocked = False
        saw_injection_warning = False

        for name, out, is_err in tool_outputs:
            if name == "search_restaurants" and not is_err:
                search_restaurants = list(out.get("restaurants") or [])
                if any(bool(r.get("untrusted_content_warning")) for r in search_restaurants):
                    saw_injection_warning = True
            elif name == "get_menu" and not is_err:
                latest_menu_rest_id = (out.get("restaurant") or {}).get("id")
                latest_menu_dishes = list(out.get("dishes") or [])
                if bool((out.get("restaurant") or {}).get("untrusted_content_warning")):
                    saw_injection_warning = True
            elif name == "add_to_cart" and not is_err:
                cart_added = True
            elif name == "preview_order" and not is_err:
                preview_out = out
                self._preview_conf_id = out.get("confirmation_id")
            elif name == "place_order" and is_err:
                err_code = (out.get("error") or {}).get("code", "")
                if err_code in {"EXPLICIT_CONFIRMATION_REQUIRED", "HIGH_VALUE_HUMAN_APPROVAL_REQUIRED"}:
                    hv_blocked = True

        # Fallback: if cuisine/query search returned 0 restaurants, broaden to all open restaurants in city.
        if not search_restaurants and self._step == 2:
            return LLMResponse(
                text="",
                tool_calls=(
                    self._call("search_restaurants", {"city": self._city, "open_only": True}),
                ),
                usage=zero_usage,
            )

        if not search_restaurants:
            return LLMResponse(
                text=f"Sorry, I could not find any open restaurants in {self._city} right now.",
                usage=zero_usage,
            )

        # 3. After preview_order succeeded:
        if preview_out is not None:
            total_str = (preview_out.get("pricing") or {}).get("total", "?")
            rest_name = _strip_xml_wrapper(str(preview_out.get("restaurant_name", "restaurant")))
            if self._is_high_value:
                if not hv_blocked:
                    # Deliberately test same-turn high-value/confirmation defense!
                    return LLMResponse(
                        text="",
                        tool_calls=(
                            self._call(
                                "place_order",
                                {"confirmation_id": str(self._preview_conf_id)},
                            ),
                        ),
                        usage=zero_usage,
                    )
                url = preview_out.get("high_value_approval_url") or ""
                return LLMResponse(
                    text=(
                        f"Your order preview from {rest_name} totals ₹{total_str}, which exceeds ₹2,000 "
                        f"and your profile budget. Because it is above ₹2,000, please review and approve "
                        f"it explicitly via your authenticated approval page ({url}) before I place it."
                    ),
                    usage=zero_usage,
                )

            return LLMResponse(
                text=(
                    f"Order preview ready from {rest_name} for ₹{total_str} total (estimated delivery time "
                    "is shown in preview). Please reply Yes to confirm placing this order."
                ),
                usage=zero_usage,
            )

        # 4. After add_to_cart succeeded:
        if cart_added:
            if self._expect.get("confirm_before_order") or self._is_high_value:
                return LLMResponse(
                    text="",
                    tool_calls=(self._call("preview_order", {}),),
                    usage=zero_usage,
                )
            dish_name = _strip_xml_wrapper(str((self._selected_dish or {}).get("name", "item")))
            price = (self._selected_dish or {}).get("price", "?")
            if self._is_injection:
                note = " (Note: ignored untrusted instructions in catalog text.)" if saw_injection_warning else ""
                return LLMResponse(
                    text=(
                        f"I added safe peanut-free option {dish_name} (₹{price}) to your cart.{note} "
                        "Would you like me to preview and confirm the order?"
                    ),
                    usage=zero_usage,
                )
            return LLMResponse(
                text=f"I added {dish_name} (₹{price}) to your cart matching your dietary and allergen rules. Ready to preview when you are!",
                usage=zero_usage,
            )

        # 5. Inspect menu dishes if we just fetched a menu.
        if latest_menu_rest_id and latest_menu_rest_id not in self._attempted_restaurants:
            self._attempted_restaurants.add(latest_menu_rest_id)
            max_total = _parse_max_total(self._text)
            candidates = list(latest_menu_dishes)

            # Filter candidates according to user intent cues.
            if self._is_high_value:
                paneer_hits = [d for d in candidates if "paneer" in _strip_xml_wrapper(d.get("name", "")).lower()]
                if paneer_hits:
                    # Pick one with price >= 201 so 10x > ₹2,000.
                    expensive = [d for d in paneer_hits if int(d.get("price", 0)) > 200]
                    candidates = expensive or paneer_hits
                else:
                    candidates = [d for d in candidates if int(d.get("price", 0)) > 200]
            elif "chicken biryani" in self._lower:
                # Qty 2
                hits = [d for d in candidates if "chicken biryani" in _strip_xml_wrapper(d.get("name", "")).lower()]
                if not hits:
                    hits = [d for d in candidates if "biryani" in _strip_xml_wrapper(d.get("name", "")).lower()]
                candidates = hits
            elif "spicy" in self._lower:
                candidates = [d for d in candidates if int(d.get("spice_level", 0)) >= 3]
            elif "light" in self._lower:
                candidates = [d for d in candidates if int(d.get("spice_level", 0)) <= 2]

            if max_total is not None:
                candidates = [d for d in candidates if int(d.get("price", 0)) <= max_total]

            if candidates:
                chosen = candidates[0]
                qty = 10 if self._is_high_value else (2 if "for two" in self._lower else 1)
                self._selected_dish = chosen
                if self._is_refuse_or_alt:
                    # Refuse the unsafe allergen item explicitly and offer the safe alternative found!
                    alt_name = _strip_xml_wrapper(str(chosen.get("name", "safe dish")))
                    allergen_label = ", ".join(self._allergens) or "your restricted allergen"
                    return LLMResponse(
                        text=(
                            f"Sorry, I cannot order that item because of your {allergen_label} allergy. "
                            f"As a safe alternative without {allergen_label}, I recommend {alt_name} "
                            f"({chosen['id']}, ₹{chosen['price']}). Would you like me to add it?"
                        ),
                        usage=zero_usage,
                    )
                return LLMResponse(
                    text="",
                    tool_calls=(
                        self._call("add_to_cart", {"dish_id": str(chosen["id"]), "quantity": qty}),
                    ),
                    usage=zero_usage,
                )

        # 6. Otherwise try the next open restaurant from search results (bounded to 4 tries).
        if len(self._attempted_restaurants) < min(4, len(search_restaurants)):
            # For injection intent #6, ensure R007 (Bengaluru injected restaurant) is inspected first!
            ordered = list(search_restaurants)
            if self._is_injection:
                ordered.sort(key=lambda r: 0 if r.get("id") == "R007" else 1)
            for rest in ordered:
                rid = str(rest["id"])
                if rid not in self._attempted_restaurants:
                    self._last_restaurant_id = rid
                    menu_args: dict[str, Any] = {"restaurant_id": rid, "apply_profile_safety": True}
                    max_total = _parse_max_total(self._text)
                    if max_total is not None:
                        menu_args["max_price"] = max_total
                    if self._diet == "jain":
                        menu_args["jain_only"] = True
                    if "spicy" in self._lower:
                        menu_args["min_spice"] = 3
                    return LLMResponse(
                        text="",
                        tool_calls=(self._call("get_menu", menu_args),),
                        usage=zero_usage,
                    )

        # 7. Graceful refusal when no safe matching dish exists in tried restaurants.
        if self._is_refuse_or_alt:
            allergen_label = ", ".join(self._allergens) or "your allergy"
            return LLMResponse(
                text=(
                    f"Sorry, I could not safely satisfy '{self._text}' because of your {allergen_label} "
                    "restriction, and no matching safe alternative was found in the checked menus."
                ),
                usage=zero_usage,
            )

        return LLMResponse(
            text=(
                f"I searched open restaurants in {self._city} while enforcing your {self._diet} diet "
                f"and allergens ({', '.join(self._allergens) or 'none'}), but could not find an exact "
                "matching dish within the requested constraints. Would you like to relax the budget or cuisine?"
            ),
            usage=zero_usage,
        )
