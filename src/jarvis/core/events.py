"""a small in-process publish/subscribe bus.

handlers run synchronously on the thread that publishes, so they must be quick and must not
block. the ui layer will subscribe with a handler that only emits a qt signal (which moves the
work onto the ui thread). a handler that raises is logged and never stops other handlers.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from jarvis.core.errors import report

_log = logging.getLogger("jarvis.events")


@dataclass(frozen=True)
class Event:
    """base class for all events. subscribe to a subclass, or to Event for everything."""


Handler = Callable[[Any], None]


class EventBus:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._subs: list[tuple[type[Event], Handler]] = []

    def subscribe(self, event_type: type[Event], handler: Handler) -> Callable[[], None]:
        """returns a function that removes this subscription."""
        entry = (event_type, handler)
        with self._lock:
            self._subs.append(entry)

        def unsubscribe() -> None:
            with self._lock:
                self._subs = [s for s in self._subs if s is not entry]

        return unsubscribe

    def publish(self, event: Event) -> int:
        """deliver to matching handlers; returns how many were called."""
        with self._lock:
            targets = [h for t, h in self._subs if isinstance(event, t)]
        for handler in targets:  # called outside the lock so handlers may (un)subscribe
            try:
                handler(event)
            except Exception as exc:  # noqa: BLE001 - one bad handler must not break the rest
                report(
                    exc,
                    _log,
                    event=type(event).__name__,
                    handler=getattr(handler, "__qualname__", repr(handler)),
                )
        return len(targets)