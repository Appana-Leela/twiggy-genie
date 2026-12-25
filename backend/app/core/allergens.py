"""Canonical allergen normalization helpers shared across profile, catalog, and safety layers."""

from collections.abc import Iterable

from app.models.enums import CANONICAL_ALLERGENS

ALLERGEN_ALIASES: dict[str, str] = {
    "dairy": "dairy",
    "milk": "dairy",
    "lactose": "dairy",
    "cheese": "dairy",
    "butter": "dairy",
    "ghee": "dairy",
    "paneer": "dairy",
    "egg": "egg",
    "eggs": "egg",
    "gluten": "gluten",
    "wheat": "gluten",
    "peanut": "peanut",
    "peanuts": "peanut",
    "groundnut": "peanut",
    "groundnuts": "peanut",
    "shellfish": "shellfish",
    "prawn": "shellfish",
    "prawns": "shellfish",
    "shrimp": "shellfish",
    "crab": "shellfish",
    "lobster": "shellfish",
    "soy": "soy",
    "soya": "soy",
    "soybean": "soy",
    "soybeans": "soy",
    "tree_nut": "tree_nut",
    "tree nut": "tree_nut",
    "tree nuts": "tree_nut",
    "tree_nuts": "tree_nut",
    "almond": "tree_nut",
    "almonds": "tree_nut",
    "cashew": "tree_nut",
    "cashews": "tree_nut",
    "walnut": "tree_nut",
    "walnuts": "tree_nut",
    "pistachio": "tree_nut",
    "nuts": "tree_nut",
}


def normalize_allergens(raw_allergens: Iterable[str] | None) -> list[str]:
    """Normalize user-supplied allergen strings to lowercase canonical names (deduped, sorted)."""
    if not raw_allergens:
        return []
    normalized: set[str] = set()
    for item in raw_allergens:
        key = item.strip().lower()
        if not key:
            continue
        canonical = ALLERGEN_ALIASES.get(key, key.replace(" ", "_"))
        normalized.add(canonical)
    return sorted(normalized)


def is_canonical_allergen(value: str) -> bool:
    return value in CANONICAL_ALLERGENS
