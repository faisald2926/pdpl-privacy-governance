"""JSON log lines: one object per line, Arabic kept readable, sensitive keys redacted."""

from __future__ import annotations

import json
import logging

import pytest
import structlog

from app.core.logging import REDACTED, configure_logging, exception_fields


def test_json_lines_redact_sensitive_values(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging("INFO", "json")
    try:
        structlog.get_logger("test").info(
            "login_attempt", username="sara", password="hunter2-hunter2", value="0551234567"
        )
        logging.getLogger("uvicorn.error").info("stdlib line ميزان")
        lines = [json.loads(line) for line in capsys.readouterr().out.splitlines() if line]
    finally:
        configure_logging("WARNING", "console")
    event = next(line for line in lines if line["event"] == "login_attempt")
    assert event["password"] == REDACTED
    assert event["value"] == REDACTED
    assert event["username"] == "sara"
    assert event["level"] == "info"
    assert any(line["event"] == "stdlib line ميزان" for line in lines)


def test_exception_fields_hide_the_message() -> None:
    try:
        raise ValueError("Key (email)=(someone@example.test) already exists")
    except ValueError as exc:
        fields = exception_fields(exc)
    assert fields["error_type"] == "ValueError"
    assert "someone" not in str(fields)
    assert "test_logging.py" in fields["error_at"]
