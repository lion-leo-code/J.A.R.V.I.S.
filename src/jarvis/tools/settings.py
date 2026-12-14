"""lets the model change jarvis's own settings and look, when the user asks and approves.
what it may change is a fixed list (never the cloud permission, keys or addresses: those are the
user's alone). every change shows exactly what will happen first. the work itself is done on the
ui thread by `editor`; these tools only validate and ask."""

from __future__ import annotations

from typing import Any, Protocol

from jarvis.core.errors import InvalidInputError
from jarvis.tools.base import Param, Risk, Tool, ToolContext, ToolResult
from jarvis.tools.registry import ToolRegistry
from jarvis.ui.mods import validate

# setting path -> (kind, what it does). kind is "bool" or "text".
CHANGEABLE: dict[str, tuple[str, str]] = {
    "startup.start_with_windows": ("bool", "start jarvis quietly when windows starts"),
    "startup.close_to_tray": ("bool", "the close button hides jarvis to the tray instead of quitting"),
    "startup.play_awakening": ("bool", "play the reactor animation at launch"),
    "performance.low_memory": ("bool", "give memory back whenever no jarvis window is open"),
    "appearance.reduce_motion": ("bool", "no page fades and a calm reactor"),
    "appearance.decorative_animation": ("bool", "animate the reactor"),
    "ai.smart_routing": ("bool", "send demanding requests to the stronger model"),
    "hotkeys.global_overlay": ("bool", "the overlay hotkey works in any program"),
    "hotkeys.copilot_key": ("bool", "the copilot key opens jarvis"),
    "hotkeys.overlay": ("text", "the overlay hotkey, like ctrl+space"),
    "storage.pictures_dir": ("text", "the folder for photos and screenshots"),
}
TRUE = frozenset({"on", "true", "yes", "enable", "enabled", "1"})
FALSE = frozenset({"off", "false", "no", "disable", "disabled", "0"})


class Editor(Protocol):
    def list_settings(self, paths: list[str]) -> dict[str, str]: ...

    def change_setting(self, path: str, value: Any) -> str: ...

    def current_style(self) -> str: ...

    def set_style(self, css: str) -> str: ...

    def reset_style(self) -> str: ...


def parse_value(path: str, raw: str) -> Any:
    kind = CHANGEABLE[path][0]
    text = str(raw).strip()
    if kind == "bool":
        if text.lower() in TRUE:
            return True
        if text.lower() in FALSE:
            return False
        raise InvalidInputError("use on or off for that setting.")
    if not text and path != "storage.pictures_dir":
        raise InvalidInputError("the value cannot be empty.")
    return text


def register_settings(registry: ToolRegistry, editor: Editor, call) -> ToolRegistry:
    """`call(fn)` runs fn on the ui thread and returns its result (a UiBridge.call)."""

    def listing(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        values = call(lambda: editor.list_settings(list(CHANGEABLE)))
        lines = [f"{path} = {values.get(path, '?')}  ({CHANGEABLE[path][1]})" for path in CHANGEABLE]
        style = call(editor.current_style)
        lines.append("custom style: " + ("active" if style.strip() else "none"))
        return ToolResult.success("settings jarvis can change when asked:\n" + "\n".join(lines))

    def change_check(args: dict[str, Any]) -> None:
        path = str(args.get("name", "")).strip()
        if path not in CHANGEABLE:
            raise InvalidInputError("i cannot change that setting. use setting_list to see which ones i can.")
        parse_value(path, args.get("value", ""))

    def change(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        path = str(args["name"]).strip()
        value = parse_value(path, args["value"])
        note = call(lambda: editor.change_setting(path, value))
        return ToolResult.success(note)

    def style_check(args: dict[str, Any]) -> None:
        reason = validate(str(args.get("css", "")))
        if reason:
            raise InvalidInputError(reason)

    def style_set(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        return ToolResult.success(call(lambda: editor.set_style(str(args["css"]))))

    def style_reset(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        return ToolResult.success(call(editor.reset_style))

    def style_show(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        css = call(editor.current_style)
        return ToolResult.success(css if css.strip() else "no custom style is active.")

    registry.register(Tool("setting_list", "list the jarvis settings you are allowed to change, with their current values.",
                           listing, (), Risk.SAFE, 20))
    registry.register(Tool(
        "setting_change", "change one of jarvis's own settings (see setting_list). the user is asked first. "
        "never claim a setting changed unless this tool says so.", change,
        (Param("name", "string", "the setting, like appearance.reduce_motion"),
         Param("value", "string", "on or off for switches; text for the hotkey and folder")),
        Risk.WRITE, 20, summary=lambda a: f"change {a.get('name')} to {a.get('value')}", check=change_check))
    registry.register(Tool(
        "style_set", "change how jarvis looks (colours, borders, sizes, spacing) with a qt style sheet. it is added on top "
        "of the built-in theme, shown to the user for approval, and can be undone with style_reset. use qt widget "
        "selectors like QFrame[variant=\"panel\"] or QPushButton[variant=\"primary\"]. it cannot change fonts or run code.",
        style_set, (Param("css", "string", "the complete custom style sheet; it replaces the previous custom one"),),
        Risk.WRITE, 20, summary=lambda a: "change jarvis's look (full style sheet shown below)", check=style_check,
        detail=lambda a: str(a.get("css", ""))))
    registry.register(Tool("style_show", "show the custom style sheet that is active, if any.", style_show, (), Risk.SAFE, 20))
    registry.register(Tool("style_reset", "undo all custom styling and go back to the built-in look.", style_reset, (),
                           Risk.SAFE, 20))
    return registry
