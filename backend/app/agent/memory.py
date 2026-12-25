"""Explicit user_id-scoped preference memory manager.

Security invariant: Preference memory stores SOFT ordering hints ONLY and is strictly
allowlisted so it can NEVER overwrite safety-critical `diet` or `allergens`.
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.exceptions import SafetyViolationError
from app.models.user import UserPreference

ALLOWED_MEMORY_KEYS: frozenset[str] = frozenset(
    {
        "favorite_cuisine",
        "preferred_spice_level",
        "preferred_city",
        "preferred_price_band",
        "meal_notes",
    }
)


class PreferenceMemoryManager:
    def __init__(self, session: Session) -> None:
        self.session = session

    def get_preferences(self, *, user_id: uuid.UUID) -> dict[str, Any]:
        rows = self.session.scalars(
            select(UserPreference).where(UserPreference.user_id == user_id)
        ).all()
        return {
            row.pref_key: row.pref_value
            for row in rows
            if row.pref_key in ALLOWED_MEMORY_KEYS
        }

    def set_preference(
        self,
        *,
        user_id: uuid.UUID,
        key: str,
        value: Any,
        source: str = "explicit",
        confidence: float = 1.0,
    ) -> UserPreference:
        normalized_key = key.strip().lower()
        if normalized_key not in ALLOWED_MEMORY_KEYS:
            raise SafetyViolationError(
                f"Preference key '{key}' is not permitted in preference memory. "
                "Safety settings (diet, allergens) must be updated via /api/profile.",
                code="DISALLOWED_PREFERENCE_KEY",
            )
        existing = self.session.scalar(
            select(UserPreference).where(
                UserPreference.user_id == user_id,
                UserPreference.pref_key == normalized_key,
            )
        )
        if existing is not None:
            existing.pref_value = value
            existing.source = source
            existing.confidence = confidence
            row = existing
        else:
            row = UserPreference(
                user_id=user_id,
                pref_key=normalized_key,
                pref_value=value,
                source=source,
                confidence=confidence,
            )
            self.session.add(row)
        self.session.commit()
        self.session.refresh(row)
        return row
