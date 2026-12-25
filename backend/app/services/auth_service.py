"""Authentication & eval-token business service (shared across REST, MCP, and Genie)."""

from __future__ import annotations

import secrets
from datetime import UTC, datetime, timedelta

from sqlalchemy.orm import Session

from app.core.cities import canonical_city_name, get_city_centroid
from app.core.config import Settings
from app.core.exceptions import AuthenticationError, ForbiddenError
from app.core.security import (
    UserContext,
    create_eval_token,
    parse_unverified_issuer,
    verify_eval_token,
    verify_supabase_jwt,
)
from app.repositories.user_repository import UserRepository
from app.schemas.auth import EvalTokenRequest


class AuthService:
    def __init__(self, session: Session, settings: Settings) -> None:
        self.session = session
        self.settings = settings
        self.repo = UserRepository(session)

    def authenticate_bearer_token(self, token: str) -> UserContext:
        """Verify bearer token with strict trust-domain separation (zero fallback)."""
        if not token or not token.strip():
            raise AuthenticationError("Missing bearer token.", code="MISSING_TOKEN")

        raw = token.strip()
        issuer = parse_unverified_issuer(raw)

        if issuer == self.settings.eval_jwt_issuer:
            claims = verify_eval_token(raw, self.settings)
            user = self.repo.get_user_by_id(claims.user_id)
            if user is None or not user.is_active or not user.is_eval_user:
                raise AuthenticationError("Evaluation user not found or inactive.", code="INVALID_TOKEN")

            eval_session = self.repo.get_active_eval_session(
                token_jti=claims.jti,
                user_id=user.id,
            )
            if eval_session is None:
                raise AuthenticationError(
                    "Evaluation token is revoked or expired.",
                    code="TOKEN_REVOKED",
                )

            profile = self.repo.get_profile(user_id=user.id)
            return UserContext(
                user_id=user.id,
                supabase_user_id=None,
                is_eval_user=True,
                auth_method="eval",
                session_id=eval_session.id,
                token_jti=claims.jti,
                email=None,
                display_name=profile.display_name if profile else None,
            )

        # Production Supabase Auth path (never accepts eval issuer or eval secret).
        supa_claims = verify_supabase_jwt(raw, self.settings)
        user = self.repo.get_user_by_supabase_id(supa_claims.supabase_user_id)
        if user is None:
            user = self.repo.create_user(
                email=supa_claims.email,
                supabase_user_id=supa_claims.supabase_user_id,
                is_eval_user=False,
            )
            self.repo.create_profile(
                user_id=user.id,
                display_name=supa_claims.display_name,
                diet="veg",
                allergens=[],
            )
            self.session.commit()
        elif not user.is_active or user.is_eval_user:
            raise AuthenticationError("User account is inactive or invalid.", code="INVALID_TOKEN")
        else:
            # Ensure profile exists even if manually created row lacked one.
            if self.repo.get_profile(user_id=user.id) is None:
                self.repo.create_profile(
                    user_id=user.id,
                    display_name=supa_claims.display_name,
                    diet="veg",
                    allergens=[],
                )
                self.session.commit()

        profile = self.repo.get_profile(user_id=user.id)
        return UserContext(
            user_id=user.id,
            supabase_user_id=user.supabase_user_id,
            is_eval_user=False,
            auth_method="supabase",
            session_id=None,
            token_jti=supa_claims.jti,
            email=user.email,
            display_name=profile.display_name if profile else supa_claims.display_name,
        )

    def issue_eval_token(self, req: EvalTokenRequest) -> str:
        """Create an isolated eval user/profile/address/session and return a signed Eval JWT."""
        if not self.settings.enable_eval_token_endpoint:
            raise ForbiddenError(
                "Evaluation token endpoint is disabled.",
                code="EVAL_ENDPOINT_DISABLED",
            )

        city = canonical_city_name(req.city) or req.city
        expires_at = datetime.now(UTC) + timedelta(hours=self.settings.eval_token_ttl_hours)
        jti = secrets.token_urlsafe(24)

        user = self.repo.create_user(
            email=None,
            supabase_user_id=None,
            is_eval_user=True,
        )
        self.repo.create_profile(
            user_id=user.id,
            display_name=f"Eval User ({city})",
            diet=req.diet.value,
            allergens=req.allergens,
            default_city=city,
            default_budget=req.budget,
        )

        centroid = get_city_centroid(city)
        if centroid is not None:
            self.repo.create_address(
                user_id=user.id,
                label="Eval Default",
                line1=f"{centroid.city} City Center (Deterministic Eval Location)",
                city=centroid.city,
                pincode=None,
                lat=centroid.lat,
                lng=centroid.lng,
                is_default=True,
            )

        self.repo.create_auth_session(
            user_id=user.id,
            token_jti=jti,
            session_type="eval",
            expires_at=expires_at,
            metadata={"city": city, "diet": req.diet.value, "budget": req.budget},
        )
        token = create_eval_token(
            user_id=user.id,
            jti=jti,
            expires_at=expires_at,
            settings=self.settings,
        )
        self.session.commit()
        return token

    def logout(self, user_ctx: UserContext) -> bool:
        """Revoke persisted eval session immediately on logout."""
        if user_ctx.auth_method == "eval" and user_ctx.token_jti:
            revoked = self.repo.revoke_session_by_jti(
                user_id=user_ctx.user_id,
                token_jti=user_ctx.token_jti,
            )
            self.session.commit()
            return revoked
        return False
