"""the main window: deep-space frame with three regions that later tasks fill in.

    nav_panel     left    navigation (p3.2): a NavPanel choosing which page the centre shows
    centre_panel  middle  a stack of pages: conversation and command input (p3.3, p3.4)
    system_panel  right   live cpu, memory, network and jarvis's own weight (p3.5)

the side panels sit in a splitter: drag the handles to resize, ctrl+b / ctrl+shift+b to hide
or show them. f6 / shift+f6 move the keyboard focus between the regions. the layout is
reported through layout_changed so the app can remember it.

the window shows the assistant state in its header. it never talks to services directly:
the app layer calls show_state() (on the ui thread) when the state changes.
"""

from __future__ import annotations

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import (
    QKeySequence,
    QLinearGradient,
    QPainter,
    QPaintEvent,
    QRadialGradient,
    QShortcut,
    QShowEvent,
)
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QSplitter,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from jarvis.core.config import NAV_WIDTH_RANGE, SYSTEM_WIDTH_RANGE
from jarvis.core.state import AssistantState
from jarvis.ui.chat_page import ChatPage
from jarvis.ui.components import Label, Panel, Separator
from jarvis.ui.live_reactor import LiveReactor
from jarvis.ui.motion import cancel_fade, fade_in
from jarvis.ui.navigation import NavPanel
from jarvis.ui.painting import qcolor
from jarvis.ui.shortcuts import bind_shortcut
from jarvis.ui.startup_screen import StartupScreen
from jarvis.ui.system_panel import SystemPanel
from jarvis.ui.text import ui_text
from jarvis.ui.tokens import COLORS, REACTOR_COLOR, SPACING

MIN_SIZE = (960, 600)
DEFAULT_SIZE = (1280, 760)
HANDLE_WIDTH = SPACING.md  # the grab area between panels
HEADER_REACTOR_PX = 40



def _placeholder(key: str) -> QWidget:
    page = QWidget()
    layout = QVBoxLayout(page)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.addWidget(Label(key, role="heading"))
    layout.addWidget(Label("this section is not built yet", tone="muted"))
    layout.addStretch(1)
    return page


class MainWindow(QWidget):
    overlay_requested = Signal()
    layout_changed = Signal()  # a panel was shown, hidden or resized
    close_to_tray = False  # set by the app when a tray icon exists to bring the window back

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(ui_text("jarvis"))
        self.setMinimumSize(*MIN_SIZE)
        self.resize(*DEFAULT_SIZE)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
        self.motion_enabled = True
        self.startup: StartupScreen | None = None
        self._state = AssistantState.OFFLINE
        self._sized = False
        self._widths = {"nav": 220, "system": 280}

        root = QVBoxLayout(self)
        root.setContentsMargins(SPACING.lg, SPACING.md, SPACING.lg, SPACING.lg)
        root.setSpacing(SPACING.md)

        self.title_label = Label("jarvis", role="heading", tone="accent")
        self.state_label = Label("offline", role="data", tone="muted")
        self.state_label.setAccessibleName("assistant state")
        self.header_reactor = LiveReactor(AssistantState.OFFLINE)
        self.header_reactor.setFixedSize(HEADER_REACTOR_PX, HEADER_REACTOR_PX)
        header = QHBoxLayout()
        header.setSpacing(SPACING.md)
        header.addWidget(self.header_reactor)
        header.addWidget(self.title_label)
        header.addStretch(1)
        header.addWidget(self.state_label)
        root.addLayout(header)
        root.addWidget(Separator())

        self.nav_panel = NavPanel()
        self.nav_panel.setMinimumWidth(NAV_WIDTH_RANGE[0])
        self.nav_panel.setMaximumWidth(NAV_WIDTH_RANGE[1])
        self.centre_panel = Panel("panel")
        self.system_panel = SystemPanel()
        self.system_panel.setMinimumWidth(SYSTEM_WIDTH_RANGE[0])
        self.system_panel.setMaximumWidth(SYSTEM_WIDTH_RANGE[1])
        layout = QVBoxLayout(self.centre_panel)
        layout.setContentsMargins(SPACING.lg, SPACING.lg, SPACING.lg, SPACING.lg)
        layout.setSpacing(SPACING.md)

        self.stack = QStackedWidget()
        self._pages: dict[str, QWidget] = {}
        self.centre_panel.layout().addWidget(self.stack)
        for key in self.nav_panel.keys:
            self.set_page(key, _placeholder(key))
        self.chat = ChatPage()
        self.conversation = self.chat.conversation
        self.set_page("chat", self.chat)
        self.nav_panel.selected.connect(self.show_page)
        for index, key in enumerate(self.nav_panel.keys, start=1):
            shortcut = QShortcut(QKeySequence(f"Ctrl+{index}"), self)
            shortcut.activated.connect(lambda key=key: self.nav_panel.select(key))
        self.nav_panel.select(self.nav_panel.keys[0])

        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.setHandleWidth(HANDLE_WIDTH)
        self.splitter.setChildrenCollapsible(False)
        self.splitter.addWidget(self.nav_panel)
        self.splitter.addWidget(self.centre_panel)
        self.splitter.addWidget(self.system_panel)
        self.splitter.setStretchFactor(0, 0)
        self.splitter.setStretchFactor(1, 1)
        self.splitter.setStretchFactor(2, 0)
        self.splitter.splitterMoved.connect(self._on_splitter_moved)
        root.addWidget(self.splitter, 1)

        bind_shortcut(self, "Ctrl+B", self.toggle_nav)
        bind_shortcut(self, "Ctrl+Shift+B", self.toggle_system)
        bind_shortcut(self, "F6", lambda: self.cycle_focus(False))
        bind_shortcut(self, "Shift+F6", lambda: self.cycle_focus(True))

    # -- pages -----------------------------------------------------------------

    def set_page(self, key: str, page: QWidget) -> None:
        """install (or replace) the page shown for a navigation key."""
        if key not in self.nav_panel.keys:
            raise KeyError(f"unknown section: {key}")
        old = self._pages.get(key)
        if old is page:
            return
        if old is not None:
            cancel_fade(old)
            self.stack.removeWidget(old)
            old.deleteLater()
        self._pages[key] = page
        self.stack.addWidget(page)
        if self.nav_panel.current == key:
            self.stack.setCurrentWidget(page)

    def release_page(self, key: str) -> QWidget:
        """take a page out of the window (a placeholder fills the gap) and hand it over."""
        if key not in self.nav_panel.keys:
            raise KeyError(f"unknown section: {key}")
        page = self._pages[key]
        cancel_fade(page)
        self.stack.removeWidget(page)
        placeholder = _placeholder(key)
        self._pages[key] = placeholder
        self.stack.addWidget(placeholder)
        if self.nav_panel.current == key:
            self.stack.setCurrentWidget(placeholder)
        page.setParent(None)
        return page

    def closeEvent(self, event) -> None:
        if self.close_to_tray:
            event.ignore()  # the close button hides jarvis to the tray; quit is in the tray menu
            self.hide()
            return
        super().closeEvent(event)

    def bind_overlay_hotkey(self, text: str) -> bool:
        """in-app shortcut that asks for the compact overlay. False if the text is unusable."""
        return bind_shortcut(self, text, self.overlay_requested.emit) is not None

    def show_page(self, key: str) -> None:
        page = self._pages[key]
        self.stack.setCurrentWidget(page)
        if self.motion_enabled and self.isVisible():
            fade_in(page)
        if key == "chat":
            self.chat.focus_input()

    def set_motion(self, enabled: bool) -> None:
        """page fades follow the reduce-motion setting."""
        self.motion_enabled = enabled

    def set_reactor_motion(self, enabled: bool) -> None:
        """the reactors animate only when motion is allowed (reduce motion off, decorative on)."""
        self.header_reactor.set_motion(enabled)
        self.system_panel.reactor.set_motion(enabled)

    @property
    def current_page(self) -> str:
        return self.nav_panel.current

    # -- side panels -------------------------------------------------------------

    def _panel(self, which: str) -> QWidget:
        return self.nav_panel if which == "nav" else self.system_panel

    def _remember_widths(self) -> None:
        sizes = self.splitter.sizes()
        for which, index in (("nav", 0), ("system", 2)):
            if self._panel(which).isVisibleTo(self) and sizes[index] > 0 and self._sized:
                self._widths[which] = sizes[index]

    def _apply_sizes(self) -> None:
        total = self.splitter.width()
        if total <= 0:
            return
        nav = self._widths["nav"] if self.nav_panel.isVisibleTo(self) else 0
        system = self._widths["system"] if self.system_panel.isVisibleTo(self) else 0
        handles = HANDLE_WIDTH * (int(bool(nav)) + int(bool(system)))
        self.splitter.setSizes([nav, max(1, total - nav - system - handles), system])

    def _on_splitter_moved(self, _pos: int, _index: int) -> None:
        self._remember_widths()
        self.layout_changed.emit()

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        if not self._sized:
            self._apply_sizes()
            self._sized = True

    def layout_state(self) -> dict[str, int | bool]:
        self._remember_widths()
        return {
            "nav_visible": self.nav_panel.isVisibleTo(self),
            "system_visible": self.system_panel.isVisibleTo(self),
            "nav_width": self._widths["nav"],
            "system_width": self._widths["system"],
        }

    def apply_layout(
        self, nav_visible: bool, system_visible: bool, nav_width: int, system_width: int
    ) -> None:
        # visibility first: hiding a panel records its current width, which must not
        # overwrite the widths we were asked to apply
        self._set_visible("nav", nav_visible, notify=False)
        self._set_visible("system", system_visible, notify=False)
        self._widths["nav"] = max(NAV_WIDTH_RANGE[0], min(NAV_WIDTH_RANGE[1], nav_width))
        self._widths["system"] = max(
            SYSTEM_WIDTH_RANGE[0], min(SYSTEM_WIDTH_RANGE[1], system_width)
        )
        self._apply_sizes()

    def _set_visible(self, which: str, visible: bool, notify: bool = True) -> None:
        panel = self._panel(which)
        if panel.isVisibleTo(self) == visible:
            return
        if not visible:
            self._remember_widths()
            focused = QApplication.focusWidget()
            panel.setVisible(False)
            if focused is not None and panel.isAncestorOf(focused):
                self._focus_centre()
        else:
            panel.setVisible(True)
        self._apply_sizes()
        if notify:
            self.layout_changed.emit()

    def toggle_nav(self) -> None:
        self._set_visible("nav", not self.nav_panel.isVisibleTo(self))

    def toggle_system(self) -> None:
        self._set_visible("system", not self.system_panel.isVisibleTo(self))

    # -- keyboard focus between regions ------------------------------------------

    def _focus_nav(self) -> None:
        self.nav_panel.button(self.nav_panel.current).setFocus()

    def _focus_centre(self) -> None:
        if self.nav_panel.current == "chat":
            self.chat.focus_input()
        else:
            self._pages[self.nav_panel.current].setFocus()

    def cycle_focus(self, backward: bool = False) -> None:
        """f6 / shift+f6: move between the navigation list and the main area."""
        regions = []
        if self.nav_panel.isVisibleTo(self):
            regions.append(("nav", self.nav_panel, self._focus_nav))
        regions.append(("centre", self.centre_panel, self._focus_centre))
        focused = QApplication.focusWidget()
        here = next(
            (i for i, (_, panel, _) in enumerate(regions)
             if focused is not None and panel.isAncestorOf(focused)),
            -1,
        )
        step = -1 if backward else 1
        regions[(here + step) % len(regions)][2]()

    # -- state -----------------------------------------------------------------

    def show_model(self, text: str, tone: str = "muted") -> None:
        self.system_panel.show_model(text, tone)

    def show_usage(self, used: int, budget: int, tokens_per_second: float = 0.0) -> None:
        self.system_panel.show_usage(used, budget, tokens_per_second)

    def show_state(self, state: AssistantState) -> None:
        self._state = state
        self.header_reactor.show_state(state)
        self.system_panel.reactor.show_state(state)
        if self.startup is not None:
            self.startup.show_state(state)
        tone = {
            AssistantState.ERROR: "error",
            AssistantState.COMPLETED: "success",
            AssistantState.OFFLINE: "muted",
        }.get(state, "accent")
        self.state_label.setText(state.value)
        self.state_label.setProperty("tone", tone)
        style = self.state_label.style()
        style.unpolish(self.state_label)
        style.polish(self.state_label)
        self.state_label.setAccessibleDescription(f"jarvis is {state.value}")

    # -- the awakening at launch -------------------------------------------------

    def play_startup(self) -> bool:
        """cover the window with the gold awakening, then reveal the ui. the app decides when
        (a real launch only); this returns False if it could not start."""
        if self.startup is not None:
            return False
        screen = StartupScreen(self, self._state)
        if not screen.start():
            screen.deleteLater()
            return False
        self.startup = screen
        screen.done.connect(self._startup_done)
        return True

    def _startup_done(self) -> None:
        self.startup = None
        self._focus_centre()

    # -- background ------------------------------------------------------------

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        rect = QRectF(self.rect())
        base = QLinearGradient(rect.topLeft(), rect.bottomLeft())
        base.setColorAt(0.0, qcolor(COLORS.background_alt))
        base.setColorAt(1.0, qcolor(COLORS.background))
        painter.fillRect(rect, base)

        # a faint blue haze behind the centre, like distant light in deep space
        haze = QRadialGradient(rect.center().x(), rect.height() * 0.42, rect.width() * 0.55)
        haze.setColorAt(0.0, qcolor(COLORS.blue, 0.16))
        haze.setColorAt(1.0, qcolor(COLORS.blue, 0.0))
        painter.fillRect(rect, haze)
        painter.end()
        super().paintEvent(event)


def accent_for(state: AssistantState) -> str:
    """colour the reactor and accents use for a state (single lookup for the ui)."""
    return REACTOR_COLOR[state]
