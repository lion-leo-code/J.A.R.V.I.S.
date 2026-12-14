"""sliding switches, the ui-thread bridge, the custom style, and jarvis changing its own settings."""

import threading

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from jarvis.tools.executor import Approval, ToolExecutor
from jarvis.tools.registry import ToolRegistry
from jarvis.tools.settings import CHANGEABLE, register_settings
from jarvis.ui.bridge import UiBridge
from jarvis.ui.mods import KEEP_VERSIONS, MAX_CHARS, ModStore, validate
from jarvis.ui.page_kit import Toggle
from test_chat_app import make_app  # noqa: F401 - fixture
from test_chat_service import FakeProvider


class Approver:
    def __init__(self, answer):
        self.answer, self.requests = answer, []

    def request(self, request):
        self.requests.append(request)
        return self.answer


# -- the switch --------------------------------------------------------------------------------


def test_a_switch_flips_and_announces_only_real_changes(qapp):
    toggle = Toggle(False)
    seen = []
    toggle.flipped.connect(seen.append)
    toggle.show()
    toggle.click()
    assert toggle.isChecked() and seen == [True]
    toggle.set_on(False)  # showing a state is not a change
    assert not toggle.isChecked() and seen == [True] and toggle.knob == 0.0
    toggle.click()
    toggle.click()
    assert seen == [True, True, False]


def test_a_switch_works_from_the_keyboard(qapp):
    toggle = Toggle(False)
    toggle.show()
    toggle.setFocus()
    QTest.keyClick(toggle, Qt.Key.Key_Space)
    assert toggle.isChecked()


def test_a_switch_looks_different_on_and_off(qapp):
    off, on = Toggle(False), Toggle(True)
    assert off.grab().toImage() != on.grab().toImage()
    knob_off = off.grab().toImage().pixelColor(12, 13)
    knob_on = on.grab().toImage().pixelColor(34, 13)
    assert knob_off.alpha() > 0 and knob_on.lightness() > 200  # the knob is at the left, then at the right


# -- the bridge ----------------------------------------------------------------------------------


def run_in_thread(qapp, fn):
    box = {}
    thread = threading.Thread(target=lambda: box.update(fn()), daemon=True)
    thread.start()
    while thread.is_alive():
        qapp.processEvents()
        thread.join(0.01)
    return box


def test_a_worker_thread_can_run_code_on_the_ui_thread(qapp):
    bridge = UiBridge()
    where = []
    result = run_in_thread(qapp, lambda: {"v": bridge.call(lambda: where.append(threading.current_thread()) or 42)})
    assert result["v"] == 42 and where == [threading.main_thread()]


def test_an_error_on_the_ui_thread_reaches_the_caller(qapp):
    bridge = UiBridge()

    def boom():
        raise ValueError("bad")

    def attempt():
        try:
            bridge.call(boom)
        except ValueError as exc:
            return {"err": str(exc)}
        return {}

    assert run_in_thread(qapp, attempt) == {"err": "bad"}


def test_the_bridge_gives_up_instead_of_hanging(qapp):
    bridge = UiBridge()

    def attempt():
        try:
            bridge.call(lambda: 1, timeout=0.05)  # nothing is processing events during this wait
        except TimeoutError:
            return {"timeout": True}
        return {}

    box = {}
    thread = threading.Thread(target=lambda: box.update(attempt()))
    thread.start()
    thread.join(5)
    assert box == {"timeout": True}


def test_called_on_the_ui_thread_it_just_runs(qapp):
    assert UiBridge().call(lambda: 7) == 7


# -- the custom style ----------------------------------------------------------------------------


@pytest.mark.parametrize("css", ["", "   ", "QFrame { color: red;", "QFrame { background: url(http://x/y.png); }",
                                 "@import 'x.qss';", "x" * (MAX_CHARS + 1), "QFrame { }\x00"])
def test_unsafe_or_broken_styles_are_refused(css):
    assert validate(css)


def test_a_plain_style_is_accepted():
    assert validate('QPushButton[variant="primary"] { background: #087BCE; border-radius: 12px; }') == ""


def test_the_style_is_saved_versioned_and_resettable(tmp_path):
    store = ModStore(tmp_path / "mods")
    assert store.current() == "" and not store.active and not store.reset()
    for i in range(KEEP_VERSIONS + 3):
        store.save(f"QFrame {{ border-radius: {i}px; }}")
    assert store.active and "7px" in store.current()
    assert len(list((tmp_path / "mods" / "style_history").glob("style-*.qss"))) == KEEP_VERSIONS
    assert store.reset() and not store.active
    with pytest.raises(ValueError):
        store.save("QFrame {")


# -- jarvis changing itself ---------------------------------------------------------------------


class OnWorker:
    """runs tools the way the app does: on a worker thread, while the ui thread keeps processing events."""

    def __init__(self, qapp, executor):
        self._qapp, self._executor = qapp, executor

    def run(self, *args, **kwargs):
        return run_in_thread(self._qapp, lambda: {"r": self._executor.run(*args, **kwargs)})["r"]


@pytest.fixture()
def rig(qapp, make_app):  # noqa: F811
    app = make_app(FakeProvider())
    approver = Approver(Approval.ONCE)
    registry = register_settings(ToolRegistry(), app, app.ui_bridge.call)
    return app, OnWorker(qapp, ToolExecutor(registry, approver=approver)), approver


def test_the_model_can_list_what_it_may_change(rig):
    _app, run, _ = rig
    out = run.run("setting_list").output
    assert "appearance.reduce_motion" in out and "custom style: none" in out
    assert "allow_cloud" not in out and "groq" not in out and "cloud_key" not in out


def test_a_setting_change_asks_first_then_applies(rig):
    app, run, approver = rig
    result = run.run("setting_change", {"name": "appearance.reduce_motion", "value": "on"})
    assert result.ok and app.settings.appearance.reduce_motion is True
    assert approver.requests and "appearance.reduce_motion" in approver.requests[0].summary


def test_a_denied_change_changes_nothing(rig):
    app, run, approver = rig
    approver.answer = Approval.DENY
    assert not run.run("setting_change", {"name": "appearance.reduce_motion", "value": "on"}).ok
    assert app.settings.appearance.reduce_motion is False


@pytest.mark.parametrize("name", ["privacy.allow_cloud_providers", "ai.cloud_url", "ai.cloud_key_env", "nothing.here"])
def test_private_settings_cannot_be_changed_by_the_model(rig, name):
    app, run, approver = rig
    before = app.settings.model_dump()
    assert not run.run("setting_change", {"name": name, "value": "on"}).ok
    assert app.settings.model_dump() == before and approver.requests == []  # refused before even asking
    assert name not in CHANGEABLE


def test_a_bad_value_is_refused_before_asking(rig):
    _app, run, approver = rig
    assert not run.run("setting_change", {"name": "appearance.reduce_motion", "value": "maybe"}).ok
    assert approver.requests == []


def test_the_model_can_restyle_after_the_user_sees_the_exact_text(rig):
    app, run, approver = rig
    css = 'QPushButton[variant="primary"] { border-radius: 4px; }'
    result = run.run("style_set", {"css": css})
    assert result.ok and approver.requests[0].detail == css
    assert app.mods.current() == css and "border-radius: 4px" in app.qt_app.styleSheet()
    assert "custom style: active" in run.run("setting_list").output
    assert run.run("style_show").output == css


def test_a_denied_or_bad_style_changes_nothing(rig):
    app, run, approver = rig
    approver.answer = Approval.DENY
    assert not run.run("style_set", {"css": "QFrame { color: red; }"}).ok
    approver.answer = Approval.ONCE
    approver.requests.clear()
    assert not run.run("style_set", {"css": "QFrame { background: url(http://evil/x.png); }"}).ok
    assert approver.requests == [] and not app.mods.active


def test_the_look_can_always_be_reset_in_chat_settings_and_safe_mode(rig, qapp):
    app, run, _ = rig
    run.run("style_set", {"css": "QFrame { border-radius: 3px; }"})
    app.settings_page.refresh()
    assert app.settings_page.reset_style.isEnabled()
    app.settings_page.action_requested.emit("reset_style")
    assert not app.mods.active and "border-radius: 3px" not in app.qt_app.styleSheet()
    app.mods.save("QFrame { border-radius: 9px; }")
    app.safe_mode = True
    app._apply_style()
    assert "border-radius: 9px" not in app.qt_app.styleSheet()  # safe mode ignores the custom style
    app.safe_mode = False
    assert app.reset_style() == "back to the built-in look."
    assert app.reset_style() == "there is no custom style to reset."


def test_tools_run_on_a_worker_thread_but_change_the_ui_safely(rig):
    app, run, _ = rig
    assert run.run("setting_change", {"name": "performance.low_memory", "value": "off"}).ok
    assert app.settings.performance.low_memory is False


def test_building_the_settings_page_does_not_touch_the_credential_manager(qapp):
    from jarvis.core import config
    from jarvis.ui.settings_page import SettingsPage

    asked = []
    page = SettingsPage(config.Settings(), lambda: asked.append(1) or {})
    assert asked == []  # start-up stays fast and never reads secrets just to build a page
    page.refresh()
    assert asked == [1]
