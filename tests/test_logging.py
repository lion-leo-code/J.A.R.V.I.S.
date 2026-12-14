import json
import logging

import pytest

from jarvis.core import logging_setup as ls


@pytest.fixture(autouse=True)
def _close_handlers():
    yield
    ls.shutdown_logging()  # windows cannot delete a log file that is still open


@pytest.mark.parametrize(
    "secret",
    [
        "sk-abcdefghijklmnopqrstuvwxyz123456",
        "AIza" + "a" * 35,
        "ya29.a0AfH6SMBxxxxxxxxxxxxxxxx",
        "1//0gABCDEFGHIJKLMNOPQRSTUVWXYZ",
        "ghp_" + "a" * 30,
    ],
)
def test_known_token_shapes_are_redacted(secret):
    assert secret not in ls.redact(f"calling api with {secret} now")


def test_key_value_and_bearer_redaction():
    out = ls.redact("api_key=abc123 password: hunter2 Authorization: Bearer xyz.789")
    for leaked in ("abc123", "hunter2", "xyz.789"):
        assert leaked not in out
    assert out.count(ls.REDACTED) >= 3


def test_json_style_secret_is_redacted_and_quotes_survive():
    out = ls.redact('{"refresh_token": "abc123", "ok": 1}')
    assert "abc123" not in out
    assert '"ok": 1' in out


def test_email_is_masked_but_normal_text_is_kept():
    out = ls.redact("sent to someone@example.com about the meeting")
    assert "someone@example.com" not in out
    assert "about the meeting" in out


def test_file_log_is_json_lines_with_redaction(tmp_path):
    logger = ls.setup_logging(tmp_path, console=False)
    log = ls.get_logger("test")
    log.info("hello token=SECRETVALUE", extra={"api_key": "K123", "task_id": 7})
    for h in logger.handlers:
        h.flush()
    lines = (tmp_path / "jarvis.log").read_text(encoding="utf-8").splitlines()
    entry = json.loads(lines[-1])
    assert entry["logger"] == "jarvis.test"
    assert entry["level"] == "INFO"
    assert "SECRETVALUE" not in entry["msg"]
    assert entry["extra"] == {"api_key": ls.REDACTED, "task_id": 7}
    assert "K123" not in lines[-1]


def test_tracebacks_are_redacted(tmp_path):
    ls.setup_logging(tmp_path, console=False)
    try:
        raise RuntimeError("failed with password=topsecret")
    except RuntimeError:
        ls.get_logger("test").exception("boom")
    text = (tmp_path / "jarvis.log").read_text(encoding="utf-8")
    assert "topsecret" not in text
    assert "RuntimeError" in text


def test_setup_is_idempotent(tmp_path):
    ls.setup_logging(tmp_path, console=True)
    logger = ls.setup_logging(tmp_path, console=True)
    ours = [h for h in logger.handlers if getattr(h, ls._HANDLER_TAG, False)]
    assert len(ours) == 2


def test_level_is_respected(tmp_path):
    logger = ls.setup_logging(tmp_path, level="WARNING", console=False)
    assert logger.level == logging.WARNING