"""the first built-in tools. small and safe, so the whole pipeline can be exercised end to end."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from jarvis.tools.base import Risk, Tool, ToolContext, ToolResult
from jarvis.tools.registry import ToolRegistry


def _current_time(args: dict[str, Any], context: ToolContext) -> ToolResult:
    now = datetime.now().astimezone()
    text = now.strftime("%A %d %B %Y, %H:%M ") + (now.tzname() or "")
    return ToolResult.success(text.strip(), {"iso": now.isoformat(timespec="seconds")})


def register_builtin(registry: ToolRegistry) -> ToolRegistry:
    registry.register(Tool(
        name="current_time",
        description="get the current local date and time on the user's computer.",
        run=_current_time,
        risk=Risk.SAFE,
        timeout_seconds=5,
    ))
    return registry
