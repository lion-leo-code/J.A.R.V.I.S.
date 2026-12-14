"""the interface every ai provider implements."""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from typing import Protocol

from jarvis.ai.types import (
    CancelToken,
    ChatMessage,
    Chunk,
    GenerationOptions,
    ModelInfo,
    ProviderStatus,
)


class AIProvider(Protocol):
    name: str

    def health(self, model: str) -> ProviderStatus:
        """is the provider reachable and is `model` available? never raises."""
        ...

    def list_models(self) -> list[ModelInfo]:
        """installed models. raises a jarvis error if the provider cannot be reached."""
        ...

    def stream_chat(
        self,
        messages: Sequence[ChatMessage],
        model: str,
        options: GenerationOptions | None = None,
        cancel: CancelToken | None = None,
        tools: Sequence[dict] | None = None,
    ) -> Iterator[Chunk]:
        """yield the reply piece by piece, ending with a chunk that has done=True.
        if `cancel` is cancelled the stream just stops (no error, no done chunk)."""
        ...

    def close(self) -> None: ...
