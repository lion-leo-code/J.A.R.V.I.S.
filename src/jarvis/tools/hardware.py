"""the hardware tools. each one is a thin, validated wrapper around the backend and answers in a
short lowercase sentence, because the answer is shown to the user as the reply."""

from __future__ import annotations

import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from jarvis.system.hardware import MEDIA_KEYS, RADIOS, HardwareBackend
from jarvis.tools.base import Param, Risk, Tool, ToolContext, ToolResult
from jarvis.tools.registry import ToolRegistry

STEP_PAUSE = 0.0  # tests do not need to wait; real hardware settles on its own


def _clamp(n: int) -> int:
    return max(0, min(100, n))


def _minutes(m: int) -> str:
    hours, minutes = divmod(m, 60)
    return f"{hours} h {minutes} min" if hours else f"{minutes} min"


def register_hardware(registry: ToolRegistry, backend: HardwareBackend,
                      screenshot_dir: Callable[[], Path]) -> ToolRegistry:
    def volume_get(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        level, muted = backend.get_volume()
        return ToolResult.success(f"volume is {level}%{' (muted)' if muted else ''}.", {"level": level, "muted": muted})

    def volume_set(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        level = _clamp(args["level"])
        backend.set_volume(level)
        return ToolResult.success(f"volume set to {level}%.", {"level": level})

    def volume_change(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        current, _ = backend.get_volume()
        level = _clamp(current + args["delta"])
        backend.set_volume(level)
        return ToolResult.success(f"volume {'up' if args['delta'] > 0 else 'down'} to {level}%.", {"level": level})

    def volume_mute(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        backend.set_muted(args["muted"])
        return ToolResult.success("muted." if args["muted"] else "unmuted.")

    def brightness_get(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        level = backend.get_brightness()
        return ToolResult.success(f"brightness is {level}%.", {"level": level})

    def brightness_set(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        level = _clamp(args["level"])
        backend.set_brightness(level)
        return ToolResult.success(f"brightness set to {level}%.", {"level": level})

    def brightness_change(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        level = _clamp(backend.get_brightness() + args["delta"])
        backend.set_brightness(level)
        return ToolResult.success(f"brightness {'up' if args['delta'] > 0 else 'down'} to {level}%.", {"level": level})

    def radio_get(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        on = backend.get_radio(args["radio"])
        return ToolResult.success(f"{args['radio']} is {'on' if on else 'off'}.", {"on": on})

    def radio_set(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        backend.set_radio(args["radio"], args["on"])
        return ToolResult.success(f"{args['radio']} turned {'on' if args['on'] else 'off'}.", {"on": args["on"]})

    def media_key(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        backend.media_key(args["key"])
        words = {"play_pause": "play/pause sent.", "next": "next track.", "previous": "previous track.",
                 "stop": "stopped."}
        return ToolResult.success(words[args["key"]])

    def battery(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        info = backend.battery()
        if info is None:
            return ToolResult.success("this computer has no battery.", {"present": False})
        parts = [f"battery is at {info.percent}%", "charging" if info.charging else "on battery"]
        if info.minutes_left is not None:
            parts.append(f"about {_minutes(info.minutes_left)} left")
        return ToolResult.success(", ".join(parts) + ".", {"percent": info.percent, "charging": info.charging})

    def screenshot(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        path = screenshot_dir() / time.strftime("screenshot-%Y%m%d-%H%M%S.png")
        backend.screenshot(path)
        return ToolResult.success(f"screenshot saved to {path}", {"path": str(path)})

    def camera_photo(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        path = screenshot_dir() / time.strftime("photo-%Y%m%d-%H%M%S.jpg")
        backend.take_photo(path)
        return ToolResult.success(f"photo saved to {path}", {"path": str(path)})

    def open_app(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        found = backend.open_app(args["name"])
        return ToolResult.success(f"opening {found}.", {"app": found})

    def close_app(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        count = backend.close_app(args["name"])
        return ToolResult.success(f"closed {args['name']}." if count == 1 else f"closed {count} {args['name']} processes.")

    level = Param("level", "integer", "percent from 0 to 100")
    delta = Param("delta", "integer", "percent to change by (negative to lower)")
    radio = Param("radio", "string", "which radio", enum=RADIOS)
    name = Param("name", "string", "the app's name as a person would say it")

    for tool in (
        Tool("volume_get", "read the speaker volume.", volume_get, (), Risk.SAFE, 20),
        Tool("volume_set", "set the speaker volume to a percentage.", volume_set, (level,), Risk.SAFE, 20),
        Tool("volume_change", "raise or lower the speaker volume by a number of percent.", volume_change, (delta,),
             Risk.SAFE, 20),
        Tool("volume_mute", "mute or unmute the speakers.", volume_mute,
             (Param("muted", "boolean", "true to mute"),), Risk.SAFE, 20),
        Tool("brightness_get", "read the screen brightness.", brightness_get, (), Risk.SAFE, 25),
        Tool("brightness_set", "set the screen brightness to a percentage.", brightness_set, (level,), Risk.SAFE, 25),
        Tool("brightness_change", "raise or lower the screen brightness by a number of percent.", brightness_change,
             (delta,), Risk.SAFE, 25),
        Tool("radio_get", "check whether wi-fi or bluetooth is on.", radio_get, (radio,), Risk.SAFE, 40),
        Tool("radio_set", "turn wi-fi or bluetooth on or off.", radio_set,
             (radio, Param("on", "boolean", "true to turn on")), Risk.WRITE, 40),
        Tool("media_key", "press a media key: play/pause, next, previous or stop.", media_key,
             (Param("key", "string", "which key", enum=MEDIA_KEYS),), Risk.SAFE, 10),
        Tool("battery", "read the battery level and charging state.", battery, (), Risk.SAFE, 10),
        Tool("screenshot", "take a screenshot of all screens and save it as a picture.", screenshot, (), Risk.WRITE, 40),
        Tool("camera_photo", "take a photo with the computer's camera and save it as a picture.", camera_photo, (),
             Risk.WRITE, 40),
        Tool("open_app", "open an app by name.", open_app, (name,), Risk.WRITE, 20),
        Tool("close_app", "close all running copies of an app by name. unsaved work may be lost.", close_app,
             (name,), Risk.WRITE, 20),
    ):
        registry.register(tool)
    return registry
