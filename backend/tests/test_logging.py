"""Structured logging redaction and exception safety."""

import json
import logging
import sys

from app.core.logging import JsonFormatter, set_request_id


def test_nested_log_extras_are_redacted_case_insensitively():
    record = logging.LogRecord("test", logging.INFO, __file__, 1, "safe event", (), None)
    record.details = {
        "items": [{"PaSsWoRd": "private password"}, ({"Evidence_Path": "private path"},)],
        "primary": {"EMAIL": "private email", "display": "visible"},
        "Access_TOKEN": "private token",
    }
    set_request_id("test-request-id")
    try:
        output = json.loads(JsonFormatter().format(record))
    finally:
        set_request_id("")
    assert output["request_id"] == "test-request-id"
    assert output["details"] == {
        "items": [{"PaSsWoRd": "[REDACTED]"}, [{"Evidence_Path": "[REDACTED]"}]],
        "primary": {"EMAIL": "[REDACTED]", "display": "visible"},
        "Access_TOKEN": "[REDACTED]",
    }


def test_exception_logging_drops_message_arguments_and_traceback():
    try:
        raise RuntimeError("synthetic-private-exception /evidence/private")
    except RuntimeError:
        record = logging.LogRecord(
            "uvicorn.error", logging.ERROR, __file__, 1,
            "Error on %s", ("synthetic-private-request-path",), sys.exc_info(),
        )

    serialized = JsonFormatter().format(record)
    assert json.loads(serialized)["exception_type"] == "RuntimeError"
    assert "synthetic-private" not in serialized
    assert "Traceback" not in serialized
