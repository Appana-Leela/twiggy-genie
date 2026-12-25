"""User profile and delivery address CRUD routes (explicitly user_id-scoped)."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy.orm import Session

from app.api.dependencies.auth import get_current_user
from app.core.database import get_db
from app.core.security import UserContext
from app.schemas.profile import (
    AddressCreateRequest,
    AddressResponse,
    AddressUpdateRequest,
    ProfileResponse,
    ProfileUpdateRequest,
)
from app.services.profile_service import ProfileService

router = APIRouter(prefix="/api", tags=["profile"])


@router.get("/profile", response_model=ProfileResponse)
def get_profile(
    current_user: Annotated[UserContext, Depends(get_current_user)],
    session: Annotated[Session, Depends(get_db)],
) -> ProfileResponse:
    profile = ProfileService(session).get_profile(user_id=current_user.user_id)
    return ProfileResponse.model_validate(profile)


@router.put("/profile", response_model=ProfileResponse)
def update_profile(
    payload: ProfileUpdateRequest,
    current_user: Annotated[UserContext, Depends(get_current_user)],
    session: Annotated[Session, Depends(get_db)],
) -> ProfileResponse:
    profile = ProfileService(session).update_profile(
        user_id=current_user.user_id,
        payload=payload,
    )
    return ProfileResponse.model_validate(profile)


@router.get("/addresses", response_model=list[AddressResponse])
def list_addresses(
    current_user: Annotated[UserContext, Depends(get_current_user)],
    session: Annotated[Session, Depends(get_db)],
) -> list[AddressResponse]:
    addresses = ProfileService(session).list_addresses(user_id=current_user.user_id)
    return [AddressResponse.model_validate(addr) for addr in addresses]


@router.post("/addresses", response_model=AddressResponse, status_code=status.HTTP_201_CREATED)
def create_address(
    payload: AddressCreateRequest,
    current_user: Annotated[UserContext, Depends(get_current_user)],
    session: Annotated[Session, Depends(get_db)],
) -> AddressResponse:
    address = ProfileService(session).create_address(
        user_id=current_user.user_id,
        payload=payload,
    )
    return AddressResponse.model_validate(address)


@router.get("/addresses/{address_id}", response_model=AddressResponse)
def get_address(
    address_id: uuid.UUID,
    current_user: Annotated[UserContext, Depends(get_current_user)],
    session: Annotated[Session, Depends(get_db)],
) -> AddressResponse:
    address = ProfileService(session).get_address(
        user_id=current_user.user_id,
        address_id=address_id,
    )
    return AddressResponse.model_validate(address)


@router.put("/addresses/{address_id}", response_model=AddressResponse)
def update_address(
    address_id: uuid.UUID,
    payload: AddressUpdateRequest,
    current_user: Annotated[UserContext, Depends(get_current_user)],
    session: Annotated[Session, Depends(get_db)],
) -> AddressResponse:
    address = ProfileService(session).update_address(
        user_id=current_user.user_id,
        address_id=address_id,
        payload=payload,
    )
    return AddressResponse.model_validate(address)


@router.delete("/addresses/{address_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_address(
    address_id: uuid.UUID,
    current_user: Annotated[UserContext, Depends(get_current_user)],
    session: Annotated[Session, Depends(get_db)],
) -> Response:
    ProfileService(session).delete_address(
        user_id=current_user.user_id,
        address_id=address_id,
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)
