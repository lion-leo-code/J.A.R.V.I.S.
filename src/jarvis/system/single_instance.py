"""only one jarvis at a time. a second launch tells the first one to show itself and exits,
instead of opening a second copy with its own database handle and tray icon."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtNetwork import QLocalServer, QLocalSocket

DEFAULT_NAME = "jarvis-single-instance"


class SingleInstance:
    def __init__(self, on_show: Callable[[], None], name: str = DEFAULT_NAME) -> None:
        self._on_show = on_show
        self._name = name
        self._server: QLocalServer | None = None

    def claim(self) -> bool:
        """True when this is the only copy. False when another is running (it has been asked to show)."""
        probe = QLocalSocket()
        probe.connectToServer(self._name)
        if probe.waitForConnected(300):
            probe.write(b"show\n")
            probe.flush()
            probe.waitForBytesWritten(300)
            probe.disconnectFromServer()
            return False
        QLocalServer.removeServer(self._name)  # a crashed copy can leave a stale name behind
        self._server = QLocalServer()
        self._server.newConnection.connect(self._on_connection)
        return self._server.listen(self._name)

    def release(self) -> None:
        if self._server is not None:
            self._server.close()
            self._server = None

    def _on_connection(self) -> None:
        if self._server is None:
            return
        while (socket := self._server.nextPendingConnection()) is not None:
            socket.waitForReadyRead(200)
            socket.readAll()
            socket.disconnectFromServer()
            self._on_show()
