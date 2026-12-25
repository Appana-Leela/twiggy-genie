"""Strict, isolated JWT creation and verification for Supabase Auth and Eval tokens.

Security invariants:
1. Eval JWTs and Supabase JWTs use SEPARATE cryptographic secrets/JWKS and issuers.
2. There is NO fallback between verifiers — an eval token is never accepted by the
   Supabase verifier, and a Supabase JWT is never accepted by the eval verifier.
3. Explicit algorithm allowlists reject `alg: none` and algorithm confusion attacks.
4. `parse_unverified_issuer` is used SOLELY to route to the correct verifier and is
   NEVER trusted for authentication or authorization.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import lru_cache
from typing import Any, Literal

import jwt
from jwt import InvalidTokenError, PyJWKClient

from app.core.config import Settings
from app.core.exceptions import AuthenticationError

EVAL_JWT_ALGORITHMS = ["HS256"]
SUPABASE_SYMMETRIC_ALGORITHMS = ["HS256"]
SUPABASE_ASYMMETRIC_ALGORITHMS = ["RS256", "ES256"]


@dataclass(frozen=True)
class UserContext:
    """Verified authenticated identity attached to every protected request."""

    user_id: uuid.UUID
    supabase_user_id: uuid.UUID | None
    is_eval_user: bool
    auth_method: Literal["supabase", "eval"]
    session_id: uuid.UUID | None = None
    token_jti: str | None = None
    email: str | None = None
    display_name: str | None = None


@dataclass(frozen=True)
class VerifiedSupabaseClaims:
    supabase_user_id: uuid.UUID
    email: str | None
    display_name: str | None
    jti: str | None
    exp: datetime | None


@dataclass(frozen=True)
class VerifiedEvalClaims:
    user_id: uuid.UUID
    jti: str
    exp: datetime


@lru_cache(maxsize=4)
def _get_jwks_client(jwks_url: str) -> PyJWKClient:
    return PyJWKClient(jwks_url, cache_keys=True, lifespan=300)


def parse_unverified_issuer(token: str) -> str | None:
    """Inspect ONLY the unverified `iss` claim to select the verifier trust domain."""
    try:
        header = jwt.get_unverified_header(token)
    except InvalidTokenError as exc:
        raise AuthenticationError("Malformed bearer token header.", code="INVALID_TOKEN") from exc

    alg = str(header.get("alg", "")).upper()
    if not alg or alg == "NONE":
        raise AuthenticationError("Unsupported token algorithm.", code="INVALID_TOKEN")

    try:
        payload = jwt.decode(
            token,
            options={"verify_signature": False, "verify_exp": False, "verify_aud": False},
        )
    except InvalidTokenError as exc:
        raise AuthenticationError("Malformed bearer token payload.", code="INVALID_TOKEN") from exc

    iss = payload.get("iss")
    return str(iss) if iss is not None else None


def create_eval_token(
    *,
    user_id: uuid.UUID,
    jti: str,
    expires_at: datetime,
    settings: Settings,
) -> str:
    """Sign an isolated competition evaluation JWT using `EVAL_JWT_SECRET`."""
    secret = settings.eval_jwt_secret.strip()
    if len(secret) < 32:
        raise ValueError("EVAL_JWT_SECRET must be at least 32 characters.")
    if settings.supabase_jwt_secret.strip() and secret == settings.supabase_jwt_secret.strip():
        raise ValueError("EVAL_JWT_SECRET must be distinct from SUPABASE_JWT_SECRET.")

    now = datetime.now(UTC)
    payload: dict[str, Any] = {
        "iss": settings.eval_jwt_issuer,
        "aud": settings.eval_jwt_audience,
        "typ": "eval",
        "sub": str(user_id),
        "jti": jti,
        "iat": int(now.timestamp()),
        "nbf": int(now.timestamp()),
        "exp": int(expires_at.timestamp()),
    }
    return jwt.encode(payload, secret, algorithm="HS256")


def verify_eval_token(token: str, settings: Settings) -> VerifiedEvalClaims:
    """Verify an evaluation bearer token strictly against the eval trust domain."""
    secret = settings.eval_jwt_secret.strip()
    if not secret:
        raise AuthenticationError("Eval token verification is not configured.", code="INVALID_TOKEN")
    if settings.supabase_jwt_secret.strip() and secret == settings.supabase_jwt_secret.strip():
        raise AuthenticationError("Insecure JWT configuration.", code="AUTH_MISCONFIGURED")

    try:
        payload = jwt.decode(
            token,
            secret,
            algorithms=EVAL_JWT_ALGORITHMS,
            issuer=settings.eval_jwt_issuer,
            audience=settings.eval_jwt_audience,
            options={"require": ["exp", "iat", "iss", "aud", "sub", "jti"]},
        )
    except InvalidTokenError as exc:
        raise AuthenticationError("Invalid or expired evaluation token.", code="INVALID_TOKEN") from exc

    if payload.get("typ") != "eval":
        raise AuthenticationError("Invalid evaluation token type.", code="INVALID_TOKEN")

    try:
        user_id = uuid.UUID(str(payload["sub"]))
    except ValueError as exc:
        raise AuthenticationError("Invalid evaluation token subject.", code="INVALID_TOKEN") from exc

    jti = str(payload["jti"]).strip()
    if not jti:
        raise AuthenticationError("Missing evaluation token identifier.", code="INVALID_TOKEN")

    exp = datetime.fromtimestamp(int(payload["exp"]), tz=UTC)
    return VerifiedEvalClaims(user_id=user_id, jti=jti, exp=exp)


def verify_supabase_jwt(token: str, settings: Settings) -> VerifiedSupabaseClaims:
    """Verify a production Supabase Auth JWT strictly via JWKS (RS256/ES256) or secret (HS256)."""
    try:
        header = jwt.get_unverified_header(token)
    except InvalidTokenError as exc:
        raise AuthenticationError("Malformed token header.", code="INVALID_TOKEN") from exc

    alg = str(header.get("alg", "")).upper()
    if alg == "NONE" or alg not in (*SUPABASE_SYMMETRIC_ALGORITHMS, *SUPABASE_ASYMMETRIC_ALGORITHMS):
        raise AuthenticationError("Disallowed token signing algorithm.", code="INVALID_TOKEN")

    expected_issuer = settings.effective_supabase_issuer() or None
    decode_kwargs: dict[str, Any] = {
        "audience": settings.supabase_jwt_audience,
        "options": {"require": ["exp", "sub"]},
    }
    if expected_issuer:
        decode_kwargs["issuer"] = expected_issuer

    try:
        if alg in SUPABASE_ASYMMETRIC_ALGORITHMS:
            jwks_url = settings.effective_supabase_jwks_url()
            if not jwks_url:
                raise AuthenticationError(
                    "Supabase JWKS verification is not configured.",
                    code="AUTH_MISCONFIGURED",
                )
            signing_key = _get_jwks_client(jwks_url).get_signing_key_from_jwt(token)
            payload = jwt.decode(
                token,
                signing_key.key,
                algorithms=SUPABASE_ASYMMETRIC_ALGORITHMS,
                **decode_kwargs,
            )
        else:
            secret = settings.supabase_jwt_secret.strip()
            if not secret:
                raise AuthenticationError(
                    "Supabase HS256 verification is not configured.",
                    code="AUTH_MISCONFIGURED",
                )
            if settings.eval_jwt_secret.strip() and secret == settings.eval_jwt_secret.strip():
                raise AuthenticationError("Insecure JWT configuration.", code="AUTH_MISCONFIGURED")
            payload = jwt.decode(
                token,
                secret,
                algorithms=SUPABASE_SYMMETRIC_ALGORITHMS,
                **decode_kwargs,
            )
    except AuthenticationError:
        raise
    except InvalidTokenError as exc:
        raise AuthenticationError("Invalid or expired authentication token.", code="INVALID_TOKEN") from exc
    except Exception as exc:  # pragma: no cover - defensive JWKS network error mapping
        raise AuthenticationError(
            "Unable to verify token signing key.", code="AUTH_VERIFICATION_FAILED"
        ) from exc

    # Double-check eval issuer can never pass through Supabase verifier.
    if str(payload.get("iss", "")) == settings.eval_jwt_issuer:
        raise AuthenticationError("Token issuer mismatch.", code="INVALID_TOKEN")

    try:
        supabase_user_id = uuid.UUID(str(payload["sub"]))
    except ValueError as exc:
        raise AuthenticationError("Invalid token subject.", code="INVALID_TOKEN") from exc

    user_meta = payload.get("user_metadata") if isinstance(payload.get("user_metadata"), dict) else {}
    display_name = user_meta.get("full_name") or user_meta.get("name")
    email = payload.get("email")
    jti = payload.get("jti")
    exp_raw = payload.get("exp")
    exp = datetime.fromtimestamp(int(exp_raw), tz=UTC) if exp_raw is not None else None

    return VerifiedSupabaseClaims(
        supabase_user_id=supabase_user_id,
        email=str(email) if email else None,
        display_name=str(display_name) if display_name else None,
        jti=str(jti) if jti else None,
        exp=exp,
    )
