"""an httpx client that is only built when it is first used. making a client loads the operating
system's certificate list, which costs a quarter of a second on windows; jarvis keeps several clients
(google, maps, the ai), and most sessions never use most of them."""

from __future__ import annotations

import threading
from collections.abc import Callable

import httpx


class LazyClient:
    def __init__(self, factory: Callable[[], httpx.Client]) -> None:
        self._factory = factory
        self._client: httpx.Client | None = None
        self._lock = threading.Lock()

    @property
    def built(self) -> bool:
        return self._client is not None

    def _get(self) -> httpx.Client:
        with self._lock:
            if self._client is None:
                self._client = self._factory()
            return self._client

    def __getattr__(self, name: str):
        if name.startswith("__"):
            raise AttributeError(name)
        return getattr(self._get(), name)

    def close(self) -> None:
        with self._lock:
            client, self._client = self._client, None
        if client is not None:  # never build a client just to close it
            client.close()
