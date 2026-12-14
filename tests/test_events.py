import logging
import threading
from dataclasses import dataclass

from jarvis.core.events import Event, EventBus


@dataclass(frozen=True)
class Ping(Event):
    n: int = 0


@dataclass(frozen=True)
class Pong(Event):
    pass


def test_subscriber_receives_matching_events_only():
    bus, got = EventBus(), []
    bus.subscribe(Ping, got.append)
    assert bus.publish(Ping(1)) == 1
    assert bus.publish(Pong()) == 0
    assert got == [Ping(1)]


def test_base_class_subscription_receives_everything():
    bus, got = EventBus(), []
    bus.subscribe(Event, got.append)
    bus.publish(Ping())
    bus.publish(Pong())
    assert len(got) == 2


def test_unsubscribe_stops_delivery_and_is_safe_twice():
    bus, got = EventBus(), []
    off = bus.subscribe(Ping, got.append)
    off()
    off()
    assert bus.publish(Ping()) == 0
    assert got == []


def test_failing_handler_is_logged_and_does_not_block_others(caplog):
    bus, got = EventBus(), []

    def bad(_event):
        raise RuntimeError("handler broke")

    bus.subscribe(Ping, bad)
    bus.subscribe(Ping, got.append)
    with caplog.at_level(logging.WARNING):
        assert bus.publish(Ping()) == 2
    assert len(got) == 1
    assert any(r.levelno >= logging.ERROR for r in caplog.records)


def test_handler_may_unsubscribe_during_publish():
    bus, got = EventBus(), []
    holder = {}

    def once(event):
        got.append(event)
        holder["off"]()

    holder["off"] = bus.subscribe(Ping, once)
    bus.publish(Ping())
    bus.publish(Ping())
    assert len(got) == 1


def test_publish_from_many_threads_delivers_everything():
    bus, count, lock = EventBus(), [0], threading.Lock()

    def handler(_event):
        with lock:
            count[0] += 1

    bus.subscribe(Ping, handler)
    threads = [
        threading.Thread(target=lambda: [bus.publish(Ping()) for _ in range(200)])
        for _ in range(4)
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert count[0] == 800