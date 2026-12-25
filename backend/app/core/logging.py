"""Structured JSON logging configuration with automatic secret/credential redaction."""

import json
import logging
import sys
from datetime import UTC, datetime
from typing import Any

from app.agent.sanitizer import redact_secrets


class SecretRedactingFilter(logging.Filter):
    """Scrubs database URLs, passwords, JWTs, bearer tokens, and API keys from logs."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = redact_secrets(record.msg)
        if record.args:
            if isinstance(record.args, tuple):
                record.args = tuple(
                    redact_secrets(str(a)) if isinstance(a, str) else a for a in record.args
                )
            elif isinstance(record.args, dict):
                record.args = {
                    k: redact_secrets(v) if isinstance(v, str) else v
                    for k, v in record.args.items()
                }
        return True


class JsonFormatter(logging.Formatter):
    """Formats log records as single-line JSON with redacted messages and exceptions."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.now(UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": redact_secrets(record.getMessage()),
        }
        if record.exc_info:
            payload["exception"] = redact_secrets(self.formatException(record.exc_info))
        for key in ("request_id", "method", "path", "status_code", "duration_ms"):
            if hasattr(record, key):
                val = getattr(record, key)
                payload[key] = redact_secrets(val) if isinstance(val, str) else val
        return json.dumps(payload, default=str)


def configure_logging(level: str = "INFO") -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    handler.addFilter(SecretRedactingFilter())

    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.addFilter(SecretRedactingFilter())
    root.setLevel(getattr(logging, level.upper(), logging.INFO))
    # Never allow SQLAlchemy or psycopg debug logs to dump DSNs or bind params.
    logging.getLogger("sqlalchemy.engine").setLevel(logging.WARNING)
    logging.getLogger("psycopg").setLevel(logging.WARNING)
