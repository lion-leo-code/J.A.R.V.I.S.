"""structured logging with secret redaction.

- file log: json lines, rotated (1 mb x 3), in the logs folder
- console log: short human-readable lines (optional)
- every message, traceback and extra field passes through redact() before it is written
"""

from __future__ import annotations

import json
import logging
import re
import sys
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path

from jarvis.core import paths

LOGGER_NAME = "jarvis"
_HANDLER_TAG = "_jarvis_handler"
REDACTED = "[redacted]"

_SENSITIVE_KEYS = (
    "api_key", "apikey", "api-key", "token", "secret", "password", "passwd",
    "authorization", "client_secret", "refresh_token", "access_token",
)  # fmt: skip

_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"(?i)\bbearer\s+[A-Za-z0-9\-._~+/]+=*"), "bearer " + REDACTED),
    (
        re.compile(
            r"(?i)(\b(?:api[_-]?key|token|secret|password|passwd|authorization|"
            r"client[_-]?secret|refresh[_-]?token|access[_-]?token)\b[\"']?\s*[=:]\s*[\"']?)"
            r"[^\s\"',;&}]+"
        ),
        r"\1" + REDACTED,
    ),
    (re.compile(r"\bsk-[A-Za-z0-9_\-]{16,}"), REDACTED),
    (re.compile(r"\bAIza[0-9A-Za-z_\-]{30,}"), REDACTED),
    (re.compile(r"\bya29\.[0-9A-Za-z_\-]+"), REDACTED),
    (re.compile(r"\b1//[0-9A-Za-z_\-]{20,}"), REDACTED),
    (re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}"), REDACTED),
    (re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}"), "[email]"),
]

_STANDARD_ATTRS = set(
    logging.LogRecord("x", 0, "x", 0, "", (), None).__dict__
) | {"message", "asctime", "taskName"}


def redact(text: str) -> str:
    for pattern, replacement in _PATTERNS:
        text = pattern.sub(replacement, text)
    return text


def _clean_extra(key: str, value: object) -> object:
    if any(s in key.lower() for s in _SENSITIVE_KEYS):
        return REDACTED
    if isinstance(value, (int, float, bool)) or value is None:
        return value
    return redact(str(value))


def _extras(record: logging.LogRecord) -> dict[str, object]:
    return {
        k: _clean_extra(k, v)
        for k, v in record.__dict__.items()
        if k not in _STANDARD_ATTRS and not k.startswith("_")
    }


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        entry: dict[str, object] = {
            "ts": datetime.fromtimestamp(record.created, timezone.utc).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "msg": redact(record.getMessage()),
        }
        if record.exc_info:
            entry["exc"] = redact(self.formatException(record.exc_info))
        extras = _extras(record)
        if extras:
            entry["extra"] = extras
        return json.dumps(entry, ensure_ascii=False, default=str)


class ConsoleFormatter(logging.Formatter):
    def __init__(self) -> None:
        super().__init__("%(asctime)s %(levelname)-7s %(name)s: %(message)s", "%H:%M:%S")

    def format(self, record: logging.LogRecord) -> str:
        return redact(super().format(record))


def shutdown_logging() -> None:
    """remove and close the handlers installed by setup_logging."""
    logger = logging.getLogger(LOGGER_NAME)
    for handler in list(logger.handlers):
        if getattr(handler, _HANDLER_TAG, False):
            logger.removeHandler(handler)
            handler.close()


def setup_logging(
    log_dir: Path | None = None, level: str = "INFO", console: bool = True
) -> logging.Logger:
    """idempotent: calling it again replaces the handlers instead of duplicating them."""
    shutdown_logging()
    folder = log_dir or paths.log_dir()
    folder.mkdir(parents=True, exist_ok=True)

    logger = logging.getLogger(LOGGER_NAME)
    logger.setLevel(getattr(logging, level.upper(), logging.INFO))
    logger.propagate = False

    file_handler = RotatingFileHandler(
        folder / "jarvis.log", maxBytes=1_000_000, backupCount=3, encoding="utf-8"
    )
    file_handler.setFormatter(JsonFormatter())
    setattr(file_handler, _HANDLER_TAG, True)
    logger.addHandler(file_handler)

    if console:
        console_handler = logging.StreamHandler(sys.stderr)
        console_handler.setFormatter(ConsoleFormatter())
        setattr(console_handler, _HANDLER_TAG, True)
        logger.addHandler(console_handler)
    return logger


def get_logger(name: str) -> logging.Logger:
    """get_logger('ai.ollama') -> logger named 'jarvis.ai.ollama'."""
    return logging.getLogger(f"{LOGGER_NAME}.{name}")