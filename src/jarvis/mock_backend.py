"""a fake assistant for trying the interface with no model (python -m jarvis --mock).

it thinks for a moment, then streams a canned reply in small pieces, like a real model will.
replaced by the real provider in phase 5.
"""

from __future__ import annotations

from PySide6.QtCore import QObject, QTimer, Signal


def mock_reply(prompt: str) -> str:
    return (
        "This is a mock reply, no model is connected yet. "
        f"You said: {prompt.strip()}"
    )


class MockBackend(QObject):
    started = Signal()  # the "thinking" pause is over, text is about to arrive
    chunk = Signal(str)
    finished = Signal()

    def __init__(self, delay_ms: int = 600, chunk_ms: int = 25, chunk_size: int = 4) -> None:
        super().__init__()
        self._delay = delay_ms
        self._chunk_ms = chunk_ms
        self._size = chunk_size
        self._pending = ""
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._running = False

    @property
    def running(self) -> bool:
        return self._running

    def reply(self, prompt: str) -> None:
        if self._running:
            return
        self._running = True
        self._pending = mock_reply(prompt)
        QTimer.singleShot(self._delay, self._begin)

    def cancel(self) -> None:
        self._timer.stop()
        self._pending = ""
        self._running = False

    def _begin(self) -> None:
        if not self._running:
            return
        self.started.emit()
        self._timer.start(self._chunk_ms)

    def _tick(self) -> None:
        if not self._pending:
            self._timer.stop()
            self._running = False
            self.finished.emit()
            return
        piece, self._pending = self._pending[: self._size], self._pending[self._size :]
        self.chunk.emit(piece)