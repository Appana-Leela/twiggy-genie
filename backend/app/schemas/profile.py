"""Pydantic schemas for user profiles and delivery addresses."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.allergens import normalize_allergens
from app.models.enums import DietType


class ProfileResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    user_id: uuid.UUID
    display_name: str | None = None
    diet: DietType
    allergens: list[str]
    default_city: str | None = None
    default_budget: int | None = None
    updated_at: datetime


class ProfileUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    display_name: str | None = Field(default=None, max_length=120)
    diet: DietType | None = None
    allergens: list[str] | None = Field(default=None, max_length=20)
    default_city: str | None = Field(default=None, max_length=80)
    default_budget: int | None = Field(default=None, ge=0, le=100_000)

    @field_validator("allergens")
    @classmethod
    def _normalize(cls, values: list[str] | None) -> list[str] | None:
        if values is None:
            return None
        return normalize_allergens(values)


class AddressCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label: str = Field(default="Home", min_length=1, max_length=60)
    line1: str = Field(..., min_length=2, max_length=300)
    city: str = Field(..., min_length=2, max_length=80)
    pincode: str | None = Field(default=None, max_length=16)
    lat: float = Field(..., ge=-90, le=90)
    lng: float = Field(..., ge=-180, le=180)
    is_default: bool = False


class AddressUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label: str | None = Field(default=None, min_length=1, max_length=60)
    line1: str | None = Field(default=None, min_length=2, max_length=300)
    city: str | None = Field(default=None, min_length=2, max_length=80)
    pincode: str | None = Field(default=None, max_length=16)
    lat: float | None = Field(default=None, ge=-90, le=90)
    lng: float | None = Field(default=None, ge=-180, le=180)
    is_default: bool | None = None


class AddressResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    user_id: uuid.UUID
    label: str
    line1: str
    city: str
    pincode: str | None = None
    lat: float
    lng: float
    is_default: bool
    created_at: datetime
    updated_at: datetime
