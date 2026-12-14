"""the chat service, driven by a fake provider (no network, no real model)."""

import threading
import time

import pytest
from PySide6.QtTest import QTest

from jarvis.ai.errors import ModelNotFoundError, ProviderTimeoutError, ProviderUnavailableError
from jarvis.ai.types import MODEL_MISSING, READY, UNREACHABLE, Chunk, ProviderStatus, Usage
from jarvis.core.config import AI
from jarvis.core.events import EventBus
from jarvis.core.state import AppState
from jarvis.core.state import AssistantState as S
from jarvis.services.chat_service import ChatService
from jarvis.storage import db
from jarvis.storage.conversations import ConversationStore
from jarvis.ui.text import is_clean


class FakeProvider:
    def __init__(self, pieces=("hello", " there"), error=None, status=None, block=False, block_at=0, prompt_tokens=0, errors_by_model=None):
        self.pieces, self.error, self.block, self.block_at = pieces, error, block, block_at
        self.prompt_tokens = prompt_tokens
        self.errors_by_model = errors_by_model or {}
        self.models = []
        self.status = status or ProviderStatus(READY)
        self.seen = []
        self.release = threading.Event()
        self.closed = False
        self.warmed = []

    def health(self, model=None):
        return self.status

    def list_models(self):
        return []

    def stream_chat(self, messages, model, options, cancel):
        self.seen.append(list(messages))
        self.models.append(model)
        if model in self.errors_by_model:
            raise self.errors_by_model[model]
        if self.error:
            raise self.error
        for index, piece in enumerate(self.pieces):
            if self.block and index >= self.block_at:
                while not self.release.is_set() and not cancel.cancelled:
                    time.sleep(0.01)
            if cancel.cancelled:
                return
            yield Chunk(text=piece)
        yield Chunk(done=True, usage=Usage(prompt_tokens=self.prompt_tokens, completion_tokens=7))

    def warm_up(self, model):
        self.warmed.append(model)
        return True

    def close(self):
        self.closed = True


def wait(qapp, predicate, ms=4000):
    for _ in range(ms // 10):
        qapp.processEvents()
        if predicate():
            return True
        QTest.qWait(10)
    return predicate()


_made: list = []


@pytest.fixture()
def parts(tmp_path):
    result = db.open_database(tmp_path / "t.db", tmp_path / "bk")
    state = AppState(EventBus())
    state.set(S.INITIALISING)
    state.set(S.IDLE)
    yield state, ConversationStore(result.connection)
    while _made:  # a probe thread must not outlive the service it reports to
        _made.pop().stop()
    result.connection.close()


def make(parts, backend, **ai):
    state, store = parts
    ai.setdefault("provider", "ollama")
    service = ChatService(backend, store, state, AI(**ai))
    _made.append(service)
    service.COMPLETED_PULSE_MS = 20
    service.ERROR_HOLD_MS = 20
    return service


def record(service):
    log = {"chunks": [], "finished": [], "failed": [], "notice": [], "status": []}
    service.reply_chunk.connect(log["chunks"].append)
    service.reply_finished.connect(log["finished"].append)
    service.reply_failed.connect(log["failed"].append)
    service.notice.connect(log["notice"].append)
    service.status_changed.connect(log["status"].append)
    return log


def test_streams_saves_and_completes(qapp, parts):
    state, store = parts
    service = make(parts, FakeProvider())
    log = record(service)
    assert service.submit("hi")
    assert service.busy and state.state is S.THINKING
    assert wait(qapp, lambda: log["finished"])
    assert "".join(log["chunks"]) == "hello there" and log["finished"] == ["complete"]
    assert not service.busy
    saved = store.messages(service.conversation_id)
    assert [(m.role, m.content, m.status) for m in saved] == [("user", "hi", "complete"), ("assistant", "hello there", "complete")]
    assert saved[1].tokens == 7
    assert wait(qapp, lambda: state.state is S.IDLE)


def test_history_is_sent_with_the_next_message(qapp, parts):
    provider = FakeProvider()
    service = make(parts, provider)
    log = record(service)
    service.submit("one")
    assert wait(qapp, lambda: log["finished"])
    service.submit("two")
    assert wait(qapp, lambda: len(log["finished"]) == 2)
    texts = [m.content for m in provider.seen[1]]
    assert "one" in texts and "hello there" in texts and texts[-1] == "two"


def test_cannot_send_while_busy_or_empty(qapp, parts):
    service = make(parts, FakeProvider(block=True))
    assert not service.submit("   ")
    assert service.submit("a")
    assert not service.submit("b")
    service.cancel()


def test_cancel_keeps_partial_text_and_goes_idle(qapp, parts):
    state, store = parts
    provider = FakeProvider(pieces=("part", "more"), block=True, block_at=1)
    service = make(parts, provider)
    log = record(service)
    service.submit("go")
    assert wait(qapp, lambda: log["chunks"])
    assert service.cancel()
    assert log["finished"] == ["cancelled"] and not service.busy and state.state is S.IDLE
    last = store.messages(service.conversation_id)[-1]
    assert last.status == "cancelled" and last.content.startswith("part")
    qapp.processEvents()
    QTest.qWait(100)
    qapp.processEvents()
    assert log["finished"] == ["cancelled"]  # nothing stale arrives afterwards
    assert not service.cancel()


def test_ollama_down_goes_offline_with_a_lowercase_note(qapp, parts):
    state, _ = parts
    service = make(parts, FakeProvider(error=ProviderUnavailableError("x"), status=ProviderStatus(UNREACHABLE)))
    log = record(service)
    service.submit("hi")
    assert wait(qapp, lambda: log["failed"])
    assert "ollama is not running" in log["failed"][0] and is_clean(log["failed"][0])
    assert state.state is S.OFFLINE and not service.busy
    assert log["status"][-1].state == UNREACHABLE
    service.stop()


def test_recovers_when_ollama_comes_back(qapp, parts):
    state, _ = parts
    provider = FakeProvider(status=ProviderStatus(UNREACHABLE))
    service = make(parts, provider)
    service.HEALTH_POLL_MS = 30
    service.check_health()
    assert wait(qapp, lambda: state.state is S.OFFLINE)
    provider.status = ProviderStatus(READY)
    assert wait(qapp, lambda: state.state is S.IDLE)
    service.stop()


def test_sending_while_offline_reconnects(qapp, parts):
    state, _ = parts
    state.set(S.OFFLINE)
    service = make(parts, FakeProvider())
    log = record(service)
    service.submit("hi")
    assert wait(qapp, lambda: log["finished"])


def test_missing_model_note_names_the_model(qapp, parts):
    service = make(parts, FakeProvider(error=ModelNotFoundError("x")), model="Foo:1b")
    log = record(service)
    service.submit("hi")
    assert wait(qapp, lambda: log["failed"])
    assert "Foo:1b" in log["failed"][0] and "ollama pull" in log["failed"][0]
    assert log["status"][-1].state == MODEL_MISSING
    service.stop()


def test_timeout_and_empty_reply_are_errors(qapp, parts):
    state, _ = parts
    service = make(parts, FakeProvider(error=ProviderTimeoutError("x")))
    log = record(service)
    service.submit("hi")
    assert wait(qapp, lambda: log["failed"])
    assert "too long" in log["failed"][0] and is_clean(log["failed"][0])
    assert wait(qapp, lambda: state.state is S.IDLE)
    service2 = make(parts, FakeProvider(pieces=()))
    log2 = record(service2)
    service2.submit("hi")
    assert wait(qapp, lambda: log2["failed"])
    assert "empty" in log2["failed"][0]


def test_failed_reply_is_saved_as_error_and_left_out_of_history(qapp, parts):
    _, store = parts
    service = make(parts, FakeProvider(error=ProviderTimeoutError("x")))
    log = record(service)
    service.submit("hi")
    assert wait(qapp, lambda: log["failed"])
    assert store.messages(service.conversation_id)[-1].status == "error"
    assert [m.content for m in store.chat_history(service.conversation_id)] == ["hi"]


def test_old_messages_trigger_one_trimming_notice(qapp, parts):
    service = make(parts, FakeProvider(), context_tokens=512, reply_reserve_tokens=64)
    log = record(service)
    big = "word " * 300
    for i in range(3):
        service.submit(big)
        assert wait(qapp, lambda n=i + 1: len(log["finished"]) == n)
    assert len(log["notice"]) == 1 and is_clean(log["notice"][0])


def test_load_latest_and_new_conversation(qapp, parts):
    service = make(parts, FakeProvider())
    log = record(service)
    assert service.load_latest() == []
    service.submit("hi")
    assert wait(qapp, lambda: log["finished"])
    first = service.conversation_id
    other = make(parts, FakeProvider())
    assert [m.content for m in other.load_latest()] == ["hi", "hello there"]
    assert other.conversation_id == first
    assert other.new_conversation() and other.conversation_id is None


def test_new_conversation_is_ignored_while_busy(qapp, parts):
    service = make(parts, FakeProvider(block=True))
    service.submit("hi")
    assert not service.new_conversation()
    service.cancel()


def test_interrupted_replies_are_recovered_on_start(qapp, parts):
    _, store = parts
    conv = store.create().id
    store.add_message(conv, "user", "q")
    msg = store.add_message(conv, "assistant", "half", status="streaming")
    service = make(parts, FakeProvider())
    service.start()
    assert [m.status for m in store.messages(conv)][-1] == "interrupted"
    assert msg.id
    service.stop()


def test_cloud_notes_are_specific_and_lowercase(qapp, parts):
    from jarvis.core.errors import AuthError

    state, _ = parts
    service = make(parts, FakeProvider(error=AuthError("x")), provider="cloud")
    log = record(service)
    service.submit("hi")
    assert wait(qapp, lambda: log["failed"])
    assert "api key" in log["failed"][0] and is_clean(log["failed"][0])
    assert wait(qapp, lambda: state.state is S.OFFLINE)
    service.stop()
    service2 = make(parts, FakeProvider(error=ProviderUnavailableError("x")), provider="cloud")
    log2 = record(service2)
    service2.submit("hi")
    assert wait(qapp, lambda: log2["failed"])
    assert "cloud service" in log2["failed"][0] and "ollama" not in log2["failed"][0]
    service2.stop()


def test_usage_uses_real_counts_when_the_provider_gives_them(qapp, parts):
    service = make(parts, FakeProvider(prompt_tokens=100), context_tokens=2048)
    seen = []
    service.usage_changed.connect(lambda used, budget, speed: seen.append((used, budget, speed)))
    service.submit("hi")
    assert wait(qapp, lambda: seen)
    assert seen[0][:2] == (107, 2048)


def test_usage_falls_back_to_an_estimate(qapp, parts):
    service = make(parts, FakeProvider(), context_tokens=2048)
    seen = []
    service.usage_changed.connect(lambda used, budget, speed: seen.append((used, budget)))
    service.submit("hi")
    assert wait(qapp, lambda: seen)
    assert 7 < seen[0][0] < 200 and seen[0][1] == 2048


def test_a_new_conversation_resets_usage(qapp, parts):
    service = make(parts, FakeProvider(), context_tokens=2048)
    seen = []
    service.usage_changed.connect(lambda used, budget, speed: seen.append(used))
    service.new_conversation()
    assert seen == [0]


def test_the_model_is_loaded_once_at_start(qapp, parts):
    provider = FakeProvider()
    service = make(parts, provider, model="Foo:1b")
    seen = []
    service.warming_changed.connect(seen.append)
    service.check_health()
    assert wait(qapp, lambda: seen == [True, False])
    service.check_health()
    qapp_wait = wait(qapp, lambda: False, 150)
    assert not qapp_wait and provider.warmed == ["Foo:1b"]
    service.stop()


def test_warm_up_can_be_turned_off_and_is_skipped_for_the_cloud(qapp, parts):
    for ai in ({"warm_up": False}, {"provider": "cloud"}):
        provider = FakeProvider()
        service = make(parts, provider, **ai)
        service.check_health()
        wait(qapp, lambda s=service: s.status is not None)
        wait(qapp, lambda: False, 100)
        assert provider.warmed == []
        service.stop()


def test_a_restarted_server_is_warmed_again(qapp, parts):
    provider = FakeProvider()
    service = make(parts, provider)
    service.HEALTH_POLL_MS = 30
    seen = []
    service.warming_changed.connect(seen.append)
    service.check_health()
    assert wait(qapp, lambda: seen == [True, False])
    provider.status = ProviderStatus(UNREACHABLE)
    service.check_health()
    assert wait(qapp, lambda: service.status.state == UNREACHABLE)
    provider.status = ProviderStatus(READY)  # the poll notices the server is back
    assert wait(qapp, lambda: seen == [True, False, True, False])
    service.stop()


# -- automatic model switching ----------------------------------------------------------------------------


def cloud(parts, provider, **ai):
    return make(parts, provider, provider="cloud", **ai)


def test_a_rate_limited_model_hands_over_to_the_next(qapp, parts):
    from jarvis.core.errors import RateLimitedError

    provider = FakeProvider(errors_by_model={"openai/gpt-oss-20b": RateLimitedError("429")})
    service = cloud(parts, provider)
    log = record(service)
    seen = []
    service.model_changed.connect(seen.append)
    service.submit("hi")
    assert wait(qapp, lambda: log["finished"])
    assert provider.models == ["openai/gpt-oss-20b", "openai/gpt-oss-120b"]
    assert "".join(log["chunks"]) == "hello there" and not log["failed"]
    assert seen[-1] == "openai/gpt-oss-120b" and service.model == "openai/gpt-oss-120b"


def test_when_every_model_fails_the_error_is_reported(qapp, parts):
    from jarvis.core.errors import RateLimitedError

    err = RateLimitedError("429")
    provider = FakeProvider(errors_by_model={"openai/gpt-oss-20b": err, "openai/gpt-oss-120b": err})
    service = cloud(parts, provider)
    log = record(service)
    service.submit("hi")
    assert wait(qapp, lambda: log["failed"])
    assert provider.models == ["openai/gpt-oss-20b", "openai/gpt-oss-120b"] and is_clean(log["failed"][0])


def test_there_is_no_switching_once_a_model_has_started_answering(qapp, parts):
    from jarvis.core.errors import RateLimitedError

    class Cuts(FakeProvider):
        def stream_chat(self, messages, model, options, cancel):
            self.models.append(model)
            yield Chunk(text="partial")
            raise RateLimitedError("429")

    provider = Cuts()
    service = cloud(parts, provider)
    log = record(service)
    service.submit("hi")
    assert wait(qapp, lambda: log["failed"])
    assert provider.models == ["openai/gpt-oss-20b"]


def test_demanding_requests_start_with_the_stronger_model(qapp, parts):
    provider = FakeProvider()
    service = cloud(parts, provider)
    log = record(service)
    service.submit("write a detailed essay about rivers")
    assert wait(qapp, lambda: log["finished"])
    assert provider.models == ["openai/gpt-oss-120b"]
    off = cloud(parts, FakeProvider(), smart_routing=False)
    log2 = record(off)
    off.submit("write a detailed essay about rivers")
    assert wait(qapp, lambda: log2["finished"])
    assert off._provider.models == ["openai/gpt-oss-20b"]


def test_ollama_never_switches_models(qapp, parts):
    from jarvis.core.errors import RateLimitedError

    provider = FakeProvider(errors_by_model={"llama3.2:3b": RateLimitedError("429")})
    service = make(parts, provider)
    log = record(service)
    service.submit("hi")
    assert wait(qapp, lambda: log["failed"]) and provider.models == ["llama3.2:3b"]


def test_the_provider_can_be_switched_on_while_running(qapp, parts):
    service = make(parts, None, provider="cloud")
    log = record(service)
    service.submit("hi")
    assert wait(qapp, lambda: log["failed"]) and "no ai model" in log["failed"][0]
    provider = FakeProvider()
    service.set_provider(provider)
    service.submit("hi again")
    assert wait(qapp, lambda: log["finished"]) and provider.seen
    service.set_provider(None, "the ai is off.")
    service.submit("and again")
    assert wait(qapp, lambda: len(log["failed"]) == 2) and log["failed"][1] == "the ai is off."
    assert provider.closed


def test_a_retired_main_model_is_skipped_automatically(qapp, parts):
    offered = ("openai/gpt-oss-120b", "openai/gpt-oss-20b")
    provider = FakeProvider(status=ProviderStatus(MODEL_MISSING, models=offered))
    service = cloud(parts, provider, cloud_model="llama-3.1-8b-instant")
    log = record(service)
    service.check_health()
    assert wait(qapp, lambda: log["status"])
    assert log["status"][-1].state == READY and service.model == "openai/gpt-oss-120b"
    service.submit("hi")
    assert wait(qapp, lambda: log["finished"])
    assert provider.models == ["openai/gpt-oss-120b"]  # the retired model is never even tried
    service.stop()


def test_nothing_usable_in_the_chain_is_reported_as_missing(qapp, parts):
    provider = FakeProvider(status=ProviderStatus(MODEL_MISSING, models=("some/other-model",)))
    service = cloud(parts, provider)
    log = record(service)
    service.check_health()
    assert wait(qapp, lambda: log["status"]) and log["status"][-1].state == MODEL_MISSING
    service.stop()


def test_a_stopped_service_drops_late_thread_results(parts, qapp):
    service = make(parts, None)
    seen = []
    service._relay.health.connect(lambda: seen.append(1))
    service.stop()
    service._relay.safe(service._relay.health)
    qapp.processEvents()
    assert seen == []
