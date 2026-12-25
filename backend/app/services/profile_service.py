"""User profile and delivery address service with explicit user_id ownership checks."""

from __future__ import annotations

import uuid

from sqlalchemy.orm import Session

from app.core.cities import canonical_city_name
from app.core.exceptions import NotFoundError
from app.models.user import UserAddress, UserProfile
from app.repositories.user_repository import UserRepository
from app.schemas.profile import AddressCreateRequest, AddressUpdateRequest, ProfileUpdateRequest


class ProfileService:
    def __init__(self, session: Session) -> None:
        self.session = session
        self.repo = UserRepository(session)

    def get_profile(self, *, user_id: uuid.UUID) -> UserProfile:
        profile = self.repo.get_profile(user_id=user_id)
        if profile is None:
            profile = self.repo.create_profile(user_id=user_id)
            self.session.commit()
        return profile

    def update_profile(
        self, *, user_id: uuid.UUID, payload: ProfileUpdateRequest
    ) -> UserProfile:
        profile = self.repo.get_profile(user_id=user_id)
        if profile is None:
            profile = self.repo.create_profile(user_id=user_id)

        fields = payload.model_fields_set
        if "display_name" in fields:
            profile.display_name = payload.display_name
        if "diet" in fields and payload.diet is not None:
            profile.diet = payload.diet.value
        if "allergens" in fields and payload.allergens is not None:
            profile.allergens = payload.allergens
        if "default_city" in fields:
            profile.default_city = canonical_city_name(payload.default_city)
        if "default_budget" in fields:
            profile.default_budget = payload.default_budget

        self.session.commit()
        self.session.refresh(profile)
        return profile

    def list_addresses(self, *, user_id: uuid.UUID) -> list[UserAddress]:
        return self.repo.list_addresses(user_id=user_id)

    def get_address(self, *, user_id: uuid.UUID, address_id: uuid.UUID) -> UserAddress:
        address = self.repo.get_address_for_user(user_id=user_id, address_id=address_id)
        if address is None:
            raise NotFoundError("Address not found.", code="ADDRESS_NOT_FOUND")
        return address

    def create_address(
        self, *, user_id: uuid.UUID, payload: AddressCreateRequest
    ) -> UserAddress:
        existing = self.repo.list_addresses(user_id=user_id)
        make_default = payload.is_default or len(existing) == 0
        address = self.repo.create_address(
            user_id=user_id,
            label=payload.label.strip(),
            line1=payload.line1.strip(),
            city=canonical_city_name(payload.city) or payload.city.strip(),
            pincode=payload.pincode.strip() if payload.pincode else None,
            lat=payload.lat,
            lng=payload.lng,
            is_default=make_default,
        )
        self.session.commit()
        self.session.refresh(address)
        return address

    def update_address(
        self,
        *,
        user_id: uuid.UUID,
        address_id: uuid.UUID,
        payload: AddressUpdateRequest,
    ) -> UserAddress:
        address = self.repo.get_address_for_user(user_id=user_id, address_id=address_id)
        if address is None:
            raise NotFoundError("Address not found.", code="ADDRESS_NOT_FOUND")

        fields = payload.model_fields_set
        if "label" in fields and payload.label is not None:
            address.label = payload.label.strip()
        if "line1" in fields and payload.line1 is not None:
            address.line1 = payload.line1.strip()
        if "city" in fields and payload.city is not None:
            address.city = canonical_city_name(payload.city) or payload.city.strip()
        if "pincode" in fields:
            address.pincode = payload.pincode.strip() if payload.pincode else None
        if "lat" in fields and payload.lat is not None:
            address.lat = payload.lat
        if "lng" in fields and payload.lng is not None:
            address.lng = payload.lng
        if "is_default" in fields and payload.is_default is True:
            self.repo.clear_default_addresses(user_id=user_id)
            address.is_default = True
        elif "is_default" in fields and payload.is_default is False:
            address.is_default = False

        self.session.commit()
        self.session.refresh(address)
        return address

    def delete_address(self, *, user_id: uuid.UUID, address_id: uuid.UUID) -> None:
        address = self.repo.get_address_for_user(user_id=user_id, address_id=address_id)
        if address is None:
            raise NotFoundError("Address not found.", code="ADDRESS_NOT_FOUND")
        was_default = address.is_default
        self.repo.delete_address_for_user(user_id=user_id, address_id=address_id)
        if was_default:
            remaining = self.repo.list_addresses(user_id=user_id)
            if remaining:
                remaining[0].is_default = True
        self.session.commit()
