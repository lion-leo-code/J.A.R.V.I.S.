import os

# qt must not open real windows during tests
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest


@pytest.fixture(scope="session")
def qapp():
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    yield app


@pytest.fixture(autouse=True)
def _clean_up_widgets():
    """delete every window a test left behind. otherwise they pile up, and each style sheet change
    in a later test has to re-polish all of them, which made the suite slower and slower."""
    from PySide6.QtCore import QCoreApplication, QEvent
    from PySide6.QtWidgets import QApplication

    qt_app = QApplication.instance()
    before = {id(w) for w in qt_app.topLevelWidgets()} if qt_app else set()  # e.g. module-scoped fixtures
    yield
    if qt_app is None:
        return
    for widget in qt_app.topLevelWidgets():
        if id(widget) not in before:
            widget.close()
            widget.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    qt_app.processEvents()
