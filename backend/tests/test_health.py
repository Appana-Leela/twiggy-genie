"""Phase 1 tests for health checks and configuration guardrails."""

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.core.config import PricingConfig, Settings, get_settings
from app.core.database import reset_engine
from app.main import create_app


@pytest.fixture
def clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("DELIVERY_FEE_INR", raising=False)
    monkeypatch.delenv("PLATFORM_FEE_INR", raising=False)
    monkeypatch.delenv("TAX_RATE_PERCENT", raising=False)
    get_settings.cache_clear()
    reset_engine()
    yield
    get_settings.cache_clear()
    reset_engine()


def test_health_liveness_returns_ok(clean_env: None) -> None:
    client = TestClient(create_app())
    response = client.get("/api/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ok"
    assert data["service"] == "Twiggy Genie"
    assert data["phase"] == "release-0.1.0"
    assert "phase-7-genie" not in str(data)
    assert "database_url" not in str(data).lower()
    assert "secret" not in str(data).lower()
    assert "X-Request-ID" in response.headers


def test_health_readiness_returns_503_when_db_not_configured(
    clean_env: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Override .env file explicitly with empty DATABASE_URL.
    monkeypatch.setenv("DATABASE_URL", "")
    get_settings.cache_clear()
    reset_engine()
    client = TestClient(create_app())
    response = client.get("/api/health/ready")
    assert response.status_code == 503
    data = response.json()
    assert data["status"] == "not_ready"
    assert data["database"] == "not_configured"
    assert data["pricing_defaults"] == {
        "delivery_fee_inr": 0,
        "platform_fee_inr": 0,
        "tax_rate_percent": 0.0,
        "high_value_threshold_inr": 2000,
    }


def test_health_readiness_returns_503_when_postgres_unreachable(
    clean_env: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(
        "DATABASE_URL",
        "postgresql+psycopg://invalid:invalid@127.0.0.1:1/nonexistent",
    )
    get_settings.cache_clear()
    reset_engine()

    client = TestClient(create_app())
    response = client.get("/api/health/ready")
    assert response.status_code == 503
    data = response.json()
    assert data["status"] == "not_ready"
    assert data["database"] == "unreachable"


def test_sqlite_database_url_is_rejected() -> None:
    with pytest.raises(ValidationError, match="SQLite is not permitted"):
        Settings(database_url="sqlite:///./local.db")


def test_pricing_config_eval_defaults_and_custom_rates() -> None:
    default_pricing = PricingConfig()
    assert default_pricing.calculate(343) == {
        "subtotal": 343,
        "delivery_fee": 0,
        "platform_fee": 0,
        "tax": 0,
        "total": 343,
        "currency": "INR",
        "policy_note": "Delivery fee ₹0, platform fee ₹0, tax 0%",
    }

    custom_pricing = PricingConfig(
        delivery_fee_inr=30,
        free_delivery_threshold_inr=500,
        platform_fee_inr=5,
        tax_rate_percent=5.0,
    )
    below = custom_pricing.calculate(200)
    assert below["delivery_fee"] == 30
    assert below["platform_fee"] == 5
    assert below["tax"] == 10
    assert below["total"] == 245

    above = custom_pricing.calculate(500)
    assert above["delivery_fee"] == 0
    assert above["platform_fee"] == 5
    assert above["tax"] == 25
    assert above["total"] == 530


def test_eval_endpoint_disabled_by_default(clean_env: None) -> None:
    settings = get_settings()
    assert settings.enable_eval_token_endpoint is False
    assert settings.llm_provider == "gemini"
