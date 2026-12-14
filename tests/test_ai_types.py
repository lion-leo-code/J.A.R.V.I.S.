import threading

import pytest

from jarvis.ai.types import CancelToken, ChatMessage, GenerationOptions, ProviderStatus, Usage


def test_message_roles_are_checked():
    assert ChatMessage("user", "hi").role == "user"
    with pytest.raises(ValueError):
        ChatMessage("robot", "hi")  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "kwargs", [{"temperature": -0.1}, {"temperature": 2.5}, {"num_ctx": 100}, {"num_predict": 0}]
)
def test_options_reject_nonsense(kwargs):
    with pytest.raises(ValueError):
        GenerationOptions(**kwargs)


def test_usage_total():
    assert Usage(10, 5).total_tokens == 15


def test_status_ready_only_when_ready():
    assert ProviderStatus("ready").ready and not ProviderStatus("unreachable").ready


def test_cancel_token_runs_callbacks_once():
    token, calls = CancelToken(), []
    token.on_cancel(lambda: calls.append(1))
    assert not token.cancelled
    token.cancel()
    token.cancel()
    assert token.cancelled and calls == [1]


def test_cancel_token_callback_after_cancel_runs_immediately():
    token, calls = CancelToken(), []
    token.cancel()
    token.on_cancel(lambda: calls.append("late"))
    assert calls == ["late"]


def test_withdrawn_callback_does_not_run():
    token, calls = CancelToken(), []
    withdraw = token.on_cancel(lambda: calls.append(1))
    withdraw()
    token.cancel()
    assert calls == []


def test_a_failing_callback_does_not_break_cancel():
    token, calls = CancelToken(), []

    def boom():
        raise RuntimeError

    token.on_cancel(boom)
    token.on_cancel(lambda: calls.append("after"))
    token.cancel()
    assert token.cancelled and calls == ["after"]


def test_cancel_works_across_threads():
    token = CancelToken()
    t = threading.Thread(target=token.cancel)
    t.start()
    t.join()
    assert token.cancelled
