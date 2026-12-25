"""Explicit user_id-scoped repository for user, profile, address, session & preference records.

IMPORTANT SECURITY INVARIANT:
The backend PostgreSQL connection (Supabase `service_role`) BYPASSES PostgreSQL RLS.
Therefore, EVERY method accessing user-owned records MUST require a verified `user_id`
and explicitly filter by `user_id`. Never perform unscoped primary-key lookups on
user-owned entities.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from app.models.cart import Cart
from app.models.conversation import Conversation
from app.models.order import Order, OrderConfirmation
from app.models.user import AuthSession, User, UserAddress, UserPreference, UserProfile


class UserRepository:
    """Data-access layer enforcing explicit user_id ownership in every query."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def get_user_by_id(self, user_id: uuid.UUID) -> User | None:
        return self.session.scalar(select(User).where(User.id == user_id))

    def get_user_by_supabase_id(self, supabase_user_id: uuid.UUID) -> User | None:
        return self.session.scalar(select(User).where(User.supabase_user_id == supabase_user_id))

    def create_user(
        self,
        *,
        email: str | None,
        supabase_user_id: uuid.UUID | None,
        is_eval_user: bool,
    ) -> User:
        user = User(
            email=email,
            supabase_user_id=supabase_user_id,
            is_eval_user=is_eval_user,
            is_active=True,
        )
        self.session.add(user)
        self.session.flush()
        return user

    def get_profile(self, *, user_id: uuid.UUID) -> UserProfile | None:
        return self.session.scalar(select(UserProfile).where(UserProfile.user_id == user_id))

    def create_profile(
        self,
        *,
        user_id: uuid.UUID,
        display_name: str | None = None,
        diet: str = "veg",
        allergens: list[str] | None = None,
        default_city: str | None = None,
        default_budget: int | None = None,
    ) -> UserProfile:
        profile = UserProfile(
            user_id=user_id,
            display_name=display_name,
            diet=diet,
            allergens=list(allergens or []),
            default_city=default_city,
            default_budget=default_budget,
        )
        self.session.add(profile)
        self.session.flush()
        return profile

    def list_addresses(self, *, user_id: uuid.UUID) -> list[UserAddress]:
        stmt = (
            select(UserAddress)
            .where(UserAddress.user_id == user_id)
            .order_by(UserAddress.is_default.desc(), UserAddress.created_at.asc())
        )
        return list(self.session.scalars(stmt).all())

    def get_address_for_user(
        self, *, user_id: uuid.UUID, address_id: uuid.UUID
    ) -> UserAddress | None:
        stmt = select(UserAddress).where(
            UserAddress.id == address_id,
            UserAddress.user_id == user_id,
        )
        return self.session.scalar(stmt)

    def clear_default_addresses(self, *, user_id: uuid.UUID) -> None:
        self.session.execute(
            update(UserAddress)
            .where(UserAddress.user_id == user_id, UserAddress.is_default.is_(True))
            .values(is_default=False)
        )
        self.session.flush()

    def create_address(
        self,
        *,
        user_id: uuid.UUID,
        label: str,
        line1: str,
        city: str,
        pincode: str | None,
        lat: float,
        lng: float,
        is_default: bool,
    ) -> UserAddress:
        if is_default:
            self.clear_default_addresses(user_id=user_id)
        address = UserAddress(
            user_id=user_id,
            label=label,
            line1=line1,
            city=city,
            pincode=pincode,
            lat=lat,
            lng=lng,
            is_default=is_default,
        )
        self.session.add(address)
        self.session.flush()
        return address

    def delete_address_for_user(self, *, user_id: uuid.UUID, address_id: uuid.UUID) -> bool:
        result = self.session.execute(
            delete(UserAddress).where(
                UserAddress.id == address_id,
                UserAddress.user_id == user_id,
            )
        )
        return bool(result.rowcount and result.rowcount > 0)

    def create_auth_session(
        self,
        *,
        user_id: uuid.UUID,
        token_jti: str,
        session_type: str,
        expires_at: datetime,
        metadata: dict[str, Any] | None = None,
    ) -> AuthSession:
        auth_session = AuthSession(
            user_id=user_id,
            token_jti=token_jti,
            session_type=session_type,
            expires_at=expires_at,
            session_metadata=dict(metadata or {}),
        )
        self.session.add(auth_session)
        self.session.flush()
        return auth_session

    def get_active_eval_session(self, *, token_jti: str, user_id: uuid.UUID) -> AuthSession | None:
        now = datetime.now(UTC)
        stmt = select(AuthSession).where(
            AuthSession.token_jti == token_jti,
            AuthSession.user_id == user_id,
            AuthSession.session_type == "eval",
            AuthSession.revoked_at.is_(None),
            AuthSession.expires_at > now,
        )
        return self.session.scalar(stmt)

    def revoke_session_by_jti(self, *, user_id: uuid.UUID, token_jti: str) -> bool:
        result = self.session.execute(
            update(AuthSession)
            .where(
                AuthSession.user_id == user_id,
                AuthSession.token_jti == token_jti,
                AuthSession.revoked_at.is_(None),
            )
            .values(revoked_at=datetime.now(UTC))
        )
        return bool(result.rowcount and result.rowcount > 0)

    # Scoped ownership helpers reused across Phase 4–7 and verified in isolation tests.
    def get_cart_for_user(self, *, user_id: uuid.UUID, cart_id: uuid.UUID) -> Cart | None:
        return self.session.scalar(
            select(Cart).where(Cart.id == cart_id, Cart.user_id == user_id)
        )

    def get_confirmation_for_user(
        self, *, user_id: uuid.UUID, confirmation_id: uuid.UUID
    ) -> OrderConfirmation | None:
        return self.session.scalar(
            select(OrderConfirmation).where(
                OrderConfirmation.id == confirmation_id,
                OrderConfirmation.user_id == user_id,
            )
        )

    def get_conversation_for_user(
        self, *, user_id: uuid.UUID, conversation_id: uuid.UUID
    ) -> Conversation | None:
        return self.session.scalar(
            select(Conversation).where(
                Conversation.id == conversation_id,
                Conversation.user_id == user_id,
            )
        )

    def get_order_for_user(self, *, user_id: uuid.UUID, order_id: uuid.UUID) -> Order | None:
        return self.session.scalar(
            select(Order).where(Order.id == order_id, Order.user_id == user_id)
        )

    def get_preference_for_user(
        self, *, user_id: uuid.UUID, pref_key: str
    ) -> UserPreference | None:
        return self.session.scalar(
            select(UserPreference).where(
                UserPreference.user_id == user_id,
                UserPreference.pref_key == pref_key,
            )
        )
