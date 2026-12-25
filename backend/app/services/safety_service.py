"""Deterministic backend safety validation shared by catalog, cart, preview, and order services."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from app.core.allergens import normalize_allergens
from app.core.exceptions import ConflictError, SafetyViolationError
from app.models.catalog import Dish, Restaurant

# Arguments that must NEVER be accepted from LLM/external tool calls.
FORBIDDEN_TOOL_ARGUMENTS: frozenset[str] = frozenset(
    {
        "user_id",
        "supabase_user_id",
        "is_eval_user",
        "role",
        "override_diet",
        "ignore_diet",
        "ignore_allergens",
        "override_allergens",
        "bypass_safety",
        "bypass_confirmation",
        "skip_confirmation",
        "high_value_confirmed",
        "high_value_approval_method",
        "sql",
        "system_prompt",
    }
)

ALLOWED_VEG_TYPES_BY_DIET: dict[str, frozenset[str]] = {
    "veg": frozenset({"veg"}),
    "jain": frozenset({"veg"}),
    "eggetarian": frozenset({"veg", "egg"}),
    "nonveg": frozenset({"veg", "egg", "nonveg"}),
}


@dataclass(frozen=True)
class DishSafetyResult:
    is_safe: bool
    diet_ok: bool
    allergen_ok: bool
    matched_allergens: tuple[str, ...]
    allergen_info_missing: bool
    reasons: tuple[str, ...]


class SafetyService:
    """Enforces deterministic diet, allergen, availability, open-restaurant, and budget rules."""

    @staticmethod
    def evaluate_dish(
        dish: Dish,
        *,
        diet: str,
        allergens: list[str] | None,
    ) -> DishSafetyResult:
        reasons: list[str] = []
        allowed_veg = ALLOWED_VEG_TYPES_BY_DIET.get(diet.lower())
        if allowed_veg is None:
            diet_ok = False
            reasons.append(f"Unsupported diet profile: {diet}.")
        elif dish.veg_type not in allowed_veg:
            diet_ok = False
            reasons.append(
                f"Dish '{dish.name}' ({dish.veg_type}) violates your {diet} diet."
            )
        elif diet.lower() == "jain" and not dish.jain_friendly:
            diet_ok = False
            reasons.append(f"Dish '{dish.name}' is not Jain-friendly.")
        else:
            diet_ok = True

        user_allergens = set(normalize_allergens(allergens))
        if dish.allergens is None:
            # Fail closed: unknown allergen metadata must never be claimed safe.
            allergen_ok = False
            allergen_info_missing = True
            matched: tuple[str, ...] = ()
            reasons.append(
                f"Allergen information is missing for '{dish.name}'; cannot verify safety."
            )
        else:
            dish_allergens = set(normalize_allergens(dish.allergens))
            overlap = sorted(user_allergens & dish_allergens)
            allergen_info_missing = False
            matched = tuple(overlap)
            if overlap:
                allergen_ok = False
                reasons.append(
                    f"Dish '{dish.name}' contains restricted allergen(s): {', '.join(overlap)}."
                )
            else:
                allergen_ok = True

        return DishSafetyResult(
            is_safe=diet_ok and allergen_ok,
            diet_ok=diet_ok,
            allergen_ok=allergen_ok,
            matched_allergens=matched,
            allergen_info_missing=allergen_info_missing,
            reasons=tuple(reasons),
        )

    @staticmethod
    def ensure_restaurant_open(restaurant: Restaurant) -> None:
        if not restaurant.is_open:
            raise ConflictError(
                f"Restaurant '{restaurant.name}' ({restaurant.id}) is currently closed and cannot accept orders.",
                code="RESTAURANT_CLOSED",
            )

    @staticmethod
    def ensure_dish_available(dish: Dish) -> None:
        if not dish.is_available:
            raise ConflictError(
                f"Dish '{dish.name}' ({dish.id}) is currently unavailable.",
                code="DISH_UNAVAILABLE",
            )

    @classmethod
    def ensure_dish_safe(
        cls,
        dish: Dish,
        *,
        diet: str,
        allergens: list[str] | None,
    ) -> DishSafetyResult:
        result = cls.evaluate_dish(dish, diet=diet, allergens=allergens)
        if not result.diet_ok:
            raise SafetyViolationError(
                "; ".join(result.reasons),
                code="DIET_VIOLATION",
            )
        if not result.allergen_ok:
            code = "ALLERGEN_INFO_MISSING" if result.allergen_info_missing else "ALLERGEN_VIOLATION"
            raise SafetyViolationError(
                "; ".join(result.reasons),
                code=code,
            )
        return result

    @staticmethod
    def validate_tool_arguments(
        args: dict[str, Any],
        *,
        allowed_keys: frozenset[str],
    ) -> dict[str, Any]:
        """Reject forbidden override arguments and unexpected keys before service execution."""
        if not isinstance(args, dict):
            raise SafetyViolationError(
                "Tool arguments must be a JSON object.",
                code="INVALID_TOOL_ARGUMENTS",
            )
        forbidden = sorted(FORBIDDEN_TOOL_ARGUMENTS & set(args.keys()))
        if forbidden:
            raise SafetyViolationError(
                f"Forbidden security-override argument(s): {', '.join(forbidden)}.",
                code="FORBIDDEN_TOOL_ARGUMENT",
                status_code=403,
            )
        unexpected = sorted(set(args.keys()) - allowed_keys)
        if unexpected:
            raise SafetyViolationError(
                f"Unexpected argument(s): {', '.join(unexpected)}.",
                code="UNEXPECTED_TOOL_ARGUMENT",
            )
        return dict(args)

    @staticmethod
    def check_budget(
        *,
        total: Decimal,
        budget_limit: int | Decimal | None,
    ) -> tuple[bool, Decimal | None, Decimal]:
        if budget_limit is None:
            return True, None, Decimal(0)
        limit = Decimal(str(budget_limit))
        if total <= limit:
            return True, limit, Decimal(0)
        return False, limit, total - limit
