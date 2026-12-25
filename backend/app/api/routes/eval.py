"""Competition evaluation token endpoint: POST /api/eval/token."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.dependencies.auth import enforce_eval_rate_limit
from app.core.config import Settings, get_settings
from app.core.database import get_db
from app.schemas.auth import EvalTokenRequest, EvalTokenResponse
from app.services.auth_service import AuthService

router = APIRouter(prefix="/api/eval", tags=["evaluation"])


@router.post(
    "/token",
    response_model=EvalTokenResponse,
    dependencies=[Depends(enforce_eval_rate_limit)],
    summary="Issue an isolated evaluation bearer token",
)
def create_eval_token_endpoint(
    payload: EvalTokenRequest,
    session: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> EvalTokenResponse:
    token = AuthService(session, settings).issue_eval_token(payload)
    return EvalTokenResponse(token=token)
