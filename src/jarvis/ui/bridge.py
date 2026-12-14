"""lets a worker thread (where tools run) ask the ui thread to do something and wait for the answer.
qt widgets and the sqlite connection belong to the ui thread; this is the one door into it.
only an int crosses the thread boundary in the signal, the job itself waits in a locked table."""

from __future__ import annotations

import threading
from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QObject, Qt, Signal, Slot


class UiBridge(QObject):
    _go = Signal(int)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._lock = threading.Lock()
        self._jobs: dict[int, list] = {}
        self._next = 0
        self._go.connect(self._run, Qt.ConnectionType.QueuedConnection)

    def call(self, fn: Callable[[], Any], timeout: float = 20.0) -> Any:
        """run `fn` on the ui thread and return its result (or raise what it raised)."""
        if threading.current_thread() is threading.main_thread():
            return fn()
        done = threading.Event()
        job: list = [fn, done, None, None]
        with self._lock:
            self._next += 1
            job_id = self._next
            self._jobs[job_id] = job
        self._go.emit(job_id)
        if not done.wait(timeout):
            with self._lock:
                self._jobs.pop(job_id, None)
            raise TimeoutError("the window did not answer in time")
        if job[3] is not None:
            raise job[3]
        return job[2]

    @Slot(int)
    def _run(self, job_id: int) -> None:
        with self._lock:
            job = self._jobs.pop(job_id, None)
        if job is None:
            return
        try:
            job[2] = job[0]()
        except BaseException as exc:  # noqa: BLE001 - handed back to the waiting thread
            job[3] = exc
        finally:
            job[1].set()
