"""error types and classification.

every failure is described as an ErrorInfo: a category, a stable code, a safe user message and a
technical detail for the log. user messages are lowercase and never contain raw exception text or
tracebacks. recurrence ("is this a repeat?") is tracked later using ErrorInfo.fingerprint.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from enum import Enum
from typing import Any


class ErrorCategory(str, Enum):
    TRANSIENT = "transient"  # network blip, timeout, rate limit: a retry may help
    ENVIRONMENT = "environment"  # service down, bad credentials, missing dependency or setup
    PERMISSION = "permission"  # not allowed (os or jarvis permission model)
    INPUT = "input"  # bad or missing input from the user or from data
    DEFECT = "defect"  # a bug in jarvis: unexpected exception type
    CANCELLED = "cancelled"  # stopped on purpose


_USER_MESSAGES = {
    ErrorCategory.TRANSIENT: "something failed temporarily. you can try again.",
    ErrorCategory.ENVIRONMENT: "a required service or setting is unavailable. check the setup.",
    ErrorCategory.PERMISSION: "this action is not permitted.",
    ErrorCategory.INPUT: "the input could not be used. check it and try again.",
    ErrorCategory.DEFECT: "an internal error occurred. details were saved to the log.",
    ErrorCategory.CANCELLED: "the operation was cancelled.",
}

_RETRYABLE = {ErrorCategory.TRANSIENT}


class JarvisError(Exception):
    """base class. subclasses set code and category; callers may add context."""

    code = "jarvis.error"
    category = ErrorCategory.DEFECT
    user_message: str | None = None  # override with a specific lowercase message

    def __init__(self, detail: str = "", **context: Any) -> None:
        super().__init__(detail or self.code)
        self.detail = detail or self.code
        self.context = context


class ProviderUnavailableError(JarvisError):
    code = "provider.unavailable"
    category = ErrorCategory.ENVIRONMENT
    user_message = "the ai provider is not reachable. check that it is running."


class NetworkError(JarvisError):
    code = "network.error"
    category = ErrorCategory.TRANSIENT
    user_message = "the network request failed. you can try again."


class RateLimitedError(JarvisError):
    code = "network.rate_limited"
    category = ErrorCategory.TRANSIENT
    user_message = "the service is rate limiting requests. try again shortly."


class AuthError(JarvisError):
    code = "auth.invalid"
    category = ErrorCategory.ENVIRONMENT
    user_message = "the credentials were rejected. they may be invalid or expired."


class PermissionDeniedError(JarvisError):
    code = "permission.denied"
    category = ErrorCategory.PERMISSION


class InvalidInputError(JarvisError):
    code = "input.invalid"
    category = ErrorCategory.INPUT


class ConfigError(JarvisError):
    code = "config.invalid"
    category = ErrorCategory.ENVIRONMENT
    user_message = "a setting is invalid or missing."


class ToolFailedError(JarvisError):
    """a tool ran and reported failure. pick the category that matches the real cause."""

    code = "tool.failed"

    def __init__(
        self,
        detail: str = "",
        category: ErrorCategory = ErrorCategory.ENVIRONMENT,
        **context: Any,
    ) -> None:
        super().__init__(detail, **context)
        self.category = category


class OperationCancelledError(JarvisError):
    code = "operation.cancelled"
    category = ErrorCategory.CANCELLED


@dataclass(frozen=True)
class ErrorInfo:
    code: str
    category: ErrorCategory
    user_message: str
    detail: str  # technical; goes to the log only (the logger redacts secrets)
    exc_type: str
    retryable: bool

    @property
    def fingerprint(self) -> str:
        """stable id used later to recognise a recurring problem."""
        return f"{self.code}:{self.exc_type}"


def _info(code: str, category: ErrorCategory, exc: BaseException, message: str | None = None):
    return ErrorInfo(
        code=code,
        category=category,
        user_message=message or _USER_MESSAGES[category],
        detail=f"{type(exc).__name__}: {exc}",
        exc_type=type(exc).__name__,
        retryable=category in _RETRYABLE,
    )


def classify(exc: BaseException) -> ErrorInfo:
    """map any exception to an ErrorInfo. unknown exception types are treated as defects."""
    if isinstance(exc, JarvisError):
        return ErrorInfo(
            code=exc.code,
            category=exc.category,
            user_message=exc.user_message or _USER_MESSAGES[exc.category],
            detail=f"{type(exc).__name__}: {exc.detail}",
            exc_type=type(exc).__name__,
            retryable=exc.category in _RETRYABLE,
        )
    if isinstance(exc, (asyncio.CancelledError, KeyboardInterrupt)):
        return _info("operation.cancelled", ErrorCategory.CANCELLED, exc)
    if isinstance(exc, TimeoutError):
        return _info("network.timeout", ErrorCategory.TRANSIENT, exc)
    if isinstance(exc, ConnectionError):
        return _info("network.connection", ErrorCategory.TRANSIENT, exc)
    if isinstance(exc, PermissionError):
        return _info("os.permission", ErrorCategory.PERMISSION, exc)
    if isinstance(exc, FileNotFoundError):
        return _info("os.not_found", ErrorCategory.INPUT, exc, "the file or folder was not found.")
    if isinstance(exc, OSError):
        return _info("os.error", ErrorCategory.ENVIRONMENT, exc)
    if isinstance(exc, ValueError):  # includes json decode errors and pydantic validation errors
        return _info("input.invalid", ErrorCategory.INPUT, exc)
    return _info("defect.unexpected", ErrorCategory.DEFECT, exc)


def report(exc: BaseException, logger: logging.Logger | None = None, **context: Any) -> ErrorInfo:
    """classify an exception and log it at a level that fits its category."""
    info = classify(exc)
    log = logger or logging.getLogger("jarvis.errors")
    extra = {
        "error_code": info.code,
        "error_category": info.category.value,
        "fingerprint": info.fingerprint,
        **context,
    }
    if info.category is ErrorCategory.CANCELLED:
        log.info("operation cancelled", extra=extra)
    elif info.category is ErrorCategory.DEFECT:
        log.error("unexpected error: %s", info.detail, exc_info=exc, extra=extra)
    else:
        log.warning("%s: %s", info.code, info.detail, extra=extra)
    return info