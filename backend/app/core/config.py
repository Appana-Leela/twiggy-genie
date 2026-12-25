"""Application configuration via Pydantic Settings.

All secrets, pricing policies, database URLs, and LLM provider options are
supplied via environment variables (see `.env.example`).
"""

from decimal import ROUND_HALF_UP, Decimal
from functools import lru_cache
from typing import Literal

from pydantic import BaseModel, Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class PricingConfig(BaseModel):
    """Configurable pricing policy using Decimal math. Approved initial eval defaults are ₹0 / 0%."""

    delivery_fee_inr: Decimal = Field(default=Decimal(0), ge=Decimal(0))
    free_delivery_threshold_inr: Decimal = Field(default=Decimal(0), ge=Decimal(0))
    platform_fee_inr: Decimal = Field(default=Decimal(0), ge=Decimal(0))
    tax_rate_percent: Decimal = Field(default=Decimal(0), ge=Decimal(0), le=Decimal(100))
    high_value_threshold_inr: Decimal = Field(default=Decimal(2000), gt=Decimal(0))

    def calculate(self, subtotal: int | Decimal) -> dict[str, int | float | str]:
        sub = Decimal(str(subtotal))
        if sub < 0:
            raise ValueError("subtotal must be non-negative")
        sub_rounded = int(sub.quantize(Decimal(1), rounding=ROUND_HALF_UP))
        sub_dec = Decimal(sub_rounded)
        delivery_dec = (
            Decimal(0)
            if self.free_delivery_threshold_inr > 0 and sub_dec >= self.free_delivery_threshold_inr
            else self.delivery_fee_inr
        ).quantize(Decimal(1), rounding=ROUND_HALF_UP)
        platform_dec = self.platform_fee_inr.quantize(Decimal(1), rounding=ROUND_HALF_UP)
        tax_dec = (sub_dec * self.tax_rate_percent / Decimal(100)).quantize(
            Decimal(1), rounding=ROUND_HALF_UP
        )
        total_dec = sub_dec + delivery_dec + platform_dec + tax_dec
        return {
            "subtotal": int(sub_dec),
            "delivery_fee": int(delivery_dec),
            "platform_fee": int(platform_dec),
            "tax": int(tax_dec),
            "total": int(total_dec),
            "currency": "INR",
            "policy_note": (
                f"Delivery fee ₹{int(delivery_dec)}, platform fee ₹{int(platform_dec)}, "
                f"tax {self.tax_rate_percent.normalize():f}%"
            ),
        }


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # Application
    app_name: str = "Twiggy Genie"
    app_version: str = "0.1.0"
    app_env: Literal["development", "staging", "production", "test"] = "development"
    log_level: str = "INFO"
    frontend_url: str = "http://localhost:5173"
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    # Database (Supabase PostgreSQL primary; local PostgreSQL 16 for dev/tests)
    database_url: str = ""
    db_pool_size: int = Field(default=5, ge=1, le=50)
    db_max_overflow: int = Field(default=10, ge=0, le=50)

    # Supabase Auth (service_role stays backend-only)
    supabase_url: str = ""
    supabase_anon_key: str = ""
    supabase_service_role_key: str = ""
    supabase_jwt_secret: str = ""
    supabase_jwks_url: str = ""
    supabase_jwt_audience: str = "authenticated"

    # Competition eval token (strictly isolated from Supabase Auth; disabled by default)
    enable_eval_token_endpoint: bool = False
    eval_jwt_secret: str = ""
    eval_jwt_issuer: str = "twiggy-genie-eval"
    eval_jwt_audience: str = "twiggy-genie-api"
    eval_token_ttl_hours: int = Field(default=24, ge=1, le=168)
    eval_token_rate_limit_per_minute: int = Field(default=20, ge=1, le=600)

    # Pricing policy (env-driven, approved ₹0 / 0% eval defaults)
    delivery_fee_inr: int = Field(default=0, ge=0)
    free_delivery_threshold_inr: int = Field(default=0, ge=0)
    platform_fee_inr: int = Field(default=0, ge=0)
    tax_rate_percent: float = Field(default=0.0, ge=0.0, le=100.0)
    high_value_threshold_inr: int = Field(default=2000, gt=0)

    # Order lifecycle simulator
    enable_lifecycle_worker: bool = True
    order_lifecycle_step_seconds: int = Field(default=20, ge=1, le=3600)
    order_lifecycle_poll_seconds: int = Field(default=5, ge=1, le=300)
    confirmation_ttl_minutes: int = Field(default=10, ge=1, le=60)
    high_value_approval_ttl_minutes: int = Field(default=5, ge=1, le=30)

    # LLM Provider Adapter (first concrete provider: Google Gemini)
    llm_provider: str = "gemini"
    llm_model: str = "gemini-2.5-flash"
    llm_temperature: float = Field(default=0.2, ge=0.0, le=2.0)
    agent_max_iterations: int = Field(default=8, ge=1, le=20)
    gemini_api_key: str = ""

    @field_validator("database_url")
    @classmethod
    def reject_sqlite(cls, value: str) -> str:
        if value and value.strip().lower().startswith("sqlite"):
            raise ValueError(
                "SQLite is not permitted. Use Supabase PostgreSQL or local PostgreSQL."
            )
        return value.strip()

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    def effective_supabase_jwks_url(self) -> str:
        if self.supabase_jwks_url:
            return self.supabase_jwks_url.strip()
        if self.supabase_url:
            return f"{self.supabase_url.rstrip('/')}/auth/v1/.well-known/jwks.json"
        return ""

    def effective_supabase_issuer(self) -> str:
        if self.supabase_url:
            return f"{self.supabase_url.rstrip('/')}/auth/v1"
        return ""

    def validate_auth_configuration(self) -> None:
        """Fail fast on weak or shared JWT secrets between Supabase Auth and eval tokens."""
        eval_secret = self.eval_jwt_secret.strip()
        supa_secret = self.supabase_jwt_secret.strip()
        if eval_secret and supa_secret and eval_secret == supa_secret:
            raise ValueError(
                "EVAL_JWT_SECRET must be distinct from SUPABASE_JWT_SECRET."
            )
        if self.enable_eval_token_endpoint and len(eval_secret) < 32:
            raise ValueError(
                "EVAL_JWT_SECRET must be at least 32 characters when "
                "ENABLE_EVAL_TOKEN_ENDPOINT is enabled."
            )

    @property
    def pricing(self) -> PricingConfig:
        return PricingConfig(
            delivery_fee_inr=Decimal(str(self.delivery_fee_inr)),
            free_delivery_threshold_inr=Decimal(str(self.free_delivery_threshold_inr)),
            platform_fee_inr=Decimal(str(self.platform_fee_inr)),
            tax_rate_percent=Decimal(str(self.tax_rate_percent)),
            high_value_threshold_inr=Decimal(str(self.high_value_threshold_inr)),
        )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
