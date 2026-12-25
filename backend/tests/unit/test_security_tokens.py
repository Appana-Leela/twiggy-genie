"""Unit tests for JWT cryptographic isolation, alg-none rejection, RS256 JWKS, and allergens."""

from __future__ import annotations

import base64
import json
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock, patch

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from app.core.allergens import normalize_allergens
from app.core.config import Settings
from app.core.exceptions import AuthenticationError
from app.core.security import (
    create_eval_token,
    parse_unverified_issuer,
    verify_eval_token,
    verify_supabase_jwt,
)


def _test_settings(**overrides: object) -> Settings:
    defaults: dict[str, object] = {
        "database_url": "",
        "supabase_url": "https://testproj.supabase.co",
        "supabase_jwt_secret": secrets.token_urlsafe(40),
        "eval_jwt_secret": secrets.token_urlsafe(40),
        "enable_eval_token_endpoint": True,
    }
    defaults.update(overrides)
    return Settings(_env_file=None, **defaults)  # type: ignore[arg-type]


def test_eval_secret_matches_supabase_secret_fails_startup() -> None:
    shared = secrets.token_urlsafe(40)
    s = _test_settings(supabase_jwt_secret=shared, eval_jwt_secret=shared)
    with pytest.raises(ValueError, match="distinct"):
        s.validate_auth_configuration()


def test_short_eval_secret_fails_startup() -> None:
    s = _test_settings(eval_jwt_secret="too-short")
    with pytest.raises(ValueError, match="32 characters"):
        s.validate_auth_configuration()


def test_eval_token_roundtrip_and_isolation() -> None:
    s = _test_settings()
    uid = uuid.uuid4()
    exp = datetime.now(UTC) + timedelta(hours=1)
    token = create_eval_token(user_id=uid, jti="jti-123", expires_at=exp, settings=s)

    assert parse_unverified_issuer(token) == s.eval_jwt_issuer
    claims = verify_eval_token(token, s)
    assert claims.user_id == uid
    assert claims.jti == "jti-123"

    # Eval token MUST NEVER pass Supabase verifier (no cross-domain acceptance).
    with pytest.raises(AuthenticationError):
        verify_supabase_jwt(token, s)

    # Supabase HS256 token MUST NEVER pass Eval verifier.
    supa_token = jwt.encode(
        {
            "sub": str(uuid.uuid4()),
            "aud": s.supabase_jwt_audience,
            "iss": s.effective_supabase_issuer(),
            "exp": int(exp.timestamp()),
            "iat": int(datetime.now(UTC).timestamp()),
        },
        s.supabase_jwt_secret,
        algorithm="HS256",
    )
    with pytest.raises(AuthenticationError):
        verify_eval_token(supa_token, s)


def test_invalid_expired_and_alg_none_tokens_rejected() -> None:
    s = _test_settings()
    uid = uuid.uuid4()
    expired = datetime.now(UTC) - timedelta(minutes=5)
    expired_token = create_eval_token(user_id=uid, jti="exp-jti", expires_at=expired, settings=s)
    with pytest.raises(AuthenticationError):
        verify_eval_token(expired_token, s)

    # Unsigned alg:none token forgery attempt.
    b64 = lambda d: base64.urlsafe_b64encode(json.dumps(d).encode()).rstrip(b"=").decode()
    forged = (
        f"{b64({'alg': 'none', 'typ': 'JWT'})}."
        f"{b64({'sub': str(uid), 'iss': s.eval_jwt_issuer, 'aud': s.eval_jwt_audience, 'typ': 'eval', 'jti': 'x', 'exp': 9999999999, 'iat': 1})}."
    )
    with pytest.raises(AuthenticationError):
        parse_unverified_issuer(forged)
    with pytest.raises(AuthenticationError):
        verify_supabase_jwt(forged, s)


def test_supabase_rs256_jwks_verification_with_ephemeral_keypair() -> None:
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public_key = private_key.public_key()
    s = _test_settings(supabase_jwt_secret="")
    uid = uuid.uuid4()
    now = datetime.now(UTC)

    token = jwt.encode(
        {
            "sub": str(uid),
            "email": "alice@example.com",
            "aud": s.supabase_jwt_audience,
            "iss": s.effective_supabase_issuer(),
            "iat": int(now.timestamp()),
            "exp": int((now + timedelta(minutes=15)).timestamp()),
            "user_metadata": {"full_name": "Alice"},
        },
        private_key,
        algorithm="RS256",
        headers={"kid": "test-kid-1"},
    )

    fake_signing_key = MagicMock()
    fake_signing_key.key = public_key
    fake_client = MagicMock()
    fake_client.get_signing_key_from_jwt.return_value = fake_signing_key

    with patch("app.core.security._get_jwks_client", return_value=fake_client):
        claims = verify_supabase_jwt(token, s)

    assert claims.supabase_user_id == uid
    assert claims.email == "alice@example.com"
    assert claims.display_name == "Alice"


def test_allergen_normalization_aliases() -> None:
    result = normalize_allergens(["Peanuts", "tree nuts", "EGGS", "milk", "prawns", "peanut", " "])
    assert result == ["dairy", "egg", "peanut", "shellfish", "tree_nut"]
