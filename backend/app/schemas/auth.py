"""Pydantic schemas for authentication and the competition eval-token contract."""

from __future__ import annotations

import uuid

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.allergens import normalize_allergens
from app.models.enums import DietType


class EvalTokenRequest(BaseModel):
    """Exact competition contract: POST /api/eval/token.

    `extra="forbid"` rejects any attempt to inject `user_id`, `role`, `email`, or
    `is_eval_user=false`.
    """

    model_config = ConfigDict(extra="forbid")

    diet: DietType = DietType.VEG
    allergens: list[str] = Field(default_factory=list, max_length=20)
    city: str = Field(default="Bengaluru", min_length=2, max_length=80)
    budget: int | None = Field(default=None, ge=0, le=100_000)

    @field_validator("allergens")
    @classmethod
    def _normalize(cls, values: list[str]) -> list[str]:
        return normalize_allergens(values)

    @field_validator("city")
    @classmethod
    def _strip_city(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("city must not be empty")
        return stripped


class EvalTokenResponse(BaseModel):
    token: str


class CurrentUserResponse(BaseModel):
    id: uuid.UUID
    email: str | None = None
    display_name: str | None = None
    is_eval_user: bool
    auth_method: str
    diet: DietType
    allergens: list[str]
    default_city: str | None = None
    default_budget: int | None = None


class LogoutResponse(BaseModel):
    status: str
    revoked_session: bool
