"""lets the model look at jarvis's own health, so it can explain why something is not working and
what to do about it. read-only and safe: it only reports."""

from __future__ import annotations

from typing import Any

from jarvis.diagnostics.checks import Env, format_report, run_checks
from jarvis.tools.base import Risk, Tool, ToolContext, ToolResult
from jarvis.tools.registry import ToolRegistry


def register_diagnose(registry: ToolRegistry, env: Env) -> ToolRegistry:
    def self_check(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        checks = run_checks(env)
        return ToolResult.success(format_report(checks), [c.__dict__ for c in checks])

    registry.register(Tool("self_check", "check jarvis's own health: database, backups, settings, ai connection, "
                           "google, pictures folder, disk space, memory. use it when something is not working.",
                           self_check, (), Risk.SAFE, 20))
    return registry
