"""Authentication routes (current user & session logout).

Note: End-user signup and login are handled directly via Supabase Auth on the
frontend; this backend verifies the resulting Supabase JWTs on every protected call.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.dependencies.auth import get_current_user
from app.core.config import Settings, get_settings
from app.core.database import get_db
from app.core.security import UserContext
from app.models.enums import DietType
from app.schemas.auth import CurrentUserResponse, LogoutResponse
from app.services.auth_service import AuthService
from app.services.profile_service import ProfileService

router = APIRouter(prefix="/api/auth", tags=["auth"])


@router.get("/me", response_model=CurrentUserResponse)
def get_me(
    current_user: Annotated[UserContext, Depends(get_current_user)],
    session: Annotated[Session, Depends(get_db)],
) -> CurrentUserResponse:
    profile = ProfileService(session).get_profile(user_id=current_user.user_id)
    return CurrentUserResponse(
        id=current_user.user_id,
        email=current_user.email,
        display_name=profile.display_name,
        is_eval_user=current_user.is_eval_user,
        auth_method=current_user.auth_method,
        diet=DietType(profile.diet),
        allergens=list(profile.allergens or []),
        default_city=profile.default_city,
        default_budget=profile.default_budget,
    )


@router.post("/logout", response_model=LogoutResponse)
def logout(
    current_user: Annotated[UserContext, Depends(get_current_user)],
    session: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> LogoutResponse:
    revoked = AuthService(session, settings).logout(current_user)
    return LogoutResponse(status="logged_out", revoked_session=revoked)
