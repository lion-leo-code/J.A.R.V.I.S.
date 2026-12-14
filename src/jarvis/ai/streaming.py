"""run a blocking provider stream on a worker thread, so cancel returns at once on every os.

the caller polls a queue; a blocked socket read cannot always be interrupted (windows), so the
worker is left to be aborted in the background while the caller moves on.
"""

from __future__ import annotations

import queue
import threading
from collections.abc import Callable, Iterator
from typing import Any

from jarvis.ai.types import CancelToken, Chunk

POLL_SECONDS = 0.05  # how often a waiting caller looks at its cancel token


def threaded_stream(
    blocking: Callable[[CancelToken], Iterator[Chunk]], cancel: CancelToken | None, name: str
) -> Iterator[Chunk]:
    """`blocking(inner_token)` does the real work. `inner` is cancelled when the outer token is,
    or when the caller stops reading, so the worker always winds down."""
    inner = CancelToken()
    withdraw = cancel.on_cancel(inner.cancel) if cancel is not None else (lambda: None)
    results: queue.Queue[tuple[str, Any]] = queue.Queue()

    def work() -> None:
        try:
            for chunk in blocking(inner):
                results.put(("chunk", chunk))
            results.put(("end", None))
        except BaseException as exc:  # noqa: BLE001 - handed to the caller's thread
            results.put(("error", exc))

    threading.Thread(target=work, name=name, daemon=True).start()
    try:
        while True:
            if cancel is not None and cancel.cancelled:
                return
            try:
                kind, value = results.get(timeout=POLL_SECONDS)
            except queue.Empty:
                continue
            if kind == "chunk":
                yield value
            elif kind == "error":
                raise value
            else:
                return
    finally:
        withdraw()
        inner.cancel()
