import asyncio
import json
import logging

import pytest
from pydantic import ValidationError

from jarvis.core import errors as e
from jarvis.core.config import AI
from jarvis.core.errors import ErrorCategory as C


@pytest.mark.parametrize(
    ("exc", "category", "retryable"),
    [
        (TimeoutError("slow"), C.TRANSIENT, True),
        (ConnectionResetError("reset"), C.TRANSIENT, True),
        (PermissionError("no"), C.PERMISSION, False),
        (FileNotFoundError("missing.txt"), C.INPUT, False),
        (OSError("disk full"), C.ENVIRONMENT, False),
        (ValueError("bad"), C.INPUT, False),
        (json.JSONDecodeError("x", "doc", 0), C.INPUT, False),
        (asyncio.CancelledError(), C.CANCELLED, False),
        (KeyboardInterrupt(), C.CANCELLED, False),
        (KeyError("k"), C.DEFECT, False),
        (AttributeError("a"), C.DEFECT, False),
    ],
)
def test_stdlib_exceptions_are_classified(exc, category, retryable):
    info = e.classify(exc)
    assert info.category is category
    assert info.retryable is retryable


def test_pydantic_validation_error_is_input():
    with pytest.raises(ValidationError) as caught:
        AI(ollama_url="nope")
    assert e.classify(caught.value).category is C.INPUT


def test_jarvis_errors_keep_their_code_and_category():
    info = e.classify(e.ProviderUnavailableError("connection refused on 127.0.0.1:11434"))
    assert info.code == "provider.unavailable"
    assert info.category is C.ENVIRONMENT
    assert "connection refused" in info.detail
    assert "127.0.0.1" not in info.user_message


def test_rate_limit_is_retryable_and_auth_is_not():
    assert e.classify(e.RateLimitedError()).retryable is True
    assert e.classify(e.AuthError()).retryable is False


def test_tool_failed_uses_given_category():
    err = e.ToolFailedError("calendar api said no", category=C.PERMISSION, tool="calendar")
    info = e.classify(err)
    assert info.category is C.PERMISSION
    assert err.context == {"tool": "calendar"}


def test_user_messages_are_lowercase_and_never_leak_exception_text():
    samples = [
        TimeoutError("SECRET-DETAIL"), PermissionError("SECRET-DETAIL"),
        OSError("SECRET-DETAIL"), ValueError("SECRET-DETAIL"), KeyError("SECRET-DETAIL"),
        asyncio.CancelledError(), FileNotFoundError("SECRET-DETAIL"),
        e.NetworkError("SECRET-DETAIL"), e.PermissionDeniedError("SECRET-DETAIL"),
        e.InvalidInputError("SECRET-DETAIL"), e.ConfigError("SECRET-DETAIL"),
        e.ToolFailedError("SECRET-DETAIL"), e.OperationCancelledError("SECRET-DETAIL"),
        e.JarvisError("SECRET-DETAIL"),
    ]  # fmt: skip
    for exc in samples:
        message = e.classify(exc).user_message
        assert message == message.lower()
        assert "SECRET-DETAIL" not in message
        assert "traceback" not in message.lower()


def test_fingerprint_is_stable_for_same_failure():
    a = e.classify(TimeoutError("one"))
    b = e.classify(TimeoutError("two"))
    assert a.fingerprint == b.fingerprint == "network.timeout:TimeoutError"
    assert a.fingerprint != e.classify(KeyError("x")).fingerprint


def test_report_logs_defects_as_errors_with_traceback(caplog):
    with caplog.at_level(logging.INFO, logger="jarvis.errors"):
        try:
            {}["missing"]
        except KeyError as exc:
            info = e.report(exc, task_id=5)
    record = caplog.records[-1]
    assert record.levelno == logging.ERROR
    assert record.exc_info is not None
    assert record.error_code == "defect.unexpected"
    assert record.task_id == 5
    assert info.category is C.DEFECT


def test_report_logs_environment_as_warning_and_cancel_as_info(caplog):
    with caplog.at_level(logging.INFO, logger="jarvis.errors"):
        e.report(e.ProviderUnavailableError("down"))
        assert caplog.records[-1].levelno == logging.WARNING
        e.report(asyncio.CancelledError())
        assert caplog.records[-1].levelno == logging.INFO