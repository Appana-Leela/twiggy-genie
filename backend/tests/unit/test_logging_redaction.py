"""Unit test confirming DB credentials and passwords are scrubbed from logs."""

from __future__ import annotations

import logging

from app.agent.sanitizer import redact_secrets
from app.core.logging import JsonFormatter, SecretRedactingFilter


def test_secret_redacting_filter_and_json_formatter_scrub_passwords() -> None:
    record = logging.LogRecord(
        name="test",
        level=logging.ERROR,
        pathname=__file__,
        lineno=1,
        msg="Failed params={'password': 'MySuperSecretPassword123', 'host': 'db'} url=postgresql+psycopg://u:p@h:5432/db",
        args=(),
        exc_info=None,
    )
    SecretRedactingFilter().filter(record)
    assert "MySuperSecretPassword123" not in record.msg
    assert "u:p@h" not in record.msg

    formatted = JsonFormatter().format(record)
    assert "MySuperSecretPassword123" not in formatted
    assert "[REDACTED_DB_URL]" in formatted

    assert "secret123" not in redact_secrets("conn password=secret123 sslmode=require")
