"""self-development tools: jarvis can write a new skill (a small python program) when it lacks a
capability, fix it when it fails, and run it. the safety is in the process:

  1. the code is checked statically and refused if it is unsafe or its permissions are not declared;
  2. the user reads the code (or a diff) and must approve every create and update, every time;
  3. the new version is loaded in a separate process to prove it imports and has a working run();
     if that fails it is thrown away and the previous version stays;
  4. skills run in their own process with a time limit and a stripped environment;
  5. every version is kept, so "undo" always works.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

from jarvis.core.errors import InvalidInputError
from jarvis.skills import policy, runner
from jarvis.skills.store import NAME_RE, SkillError, SkillStore
from jarvis.tools.base import Param, Risk, Tool, ToolContext, ToolResult
from jarvis.tools.registry import ToolRegistry

CREATE_HELP = (
    "write a new skill: a small python program that gives jarvis a capability it lacks (for example taking a "
    "photo, reading a file type, converting data). first check the existing tools and skills: only create one if "
    "nothing fits. rules: define `def run(args, ctx):` and return a short plain-text result. args is a dict of "
    "inputs; ctx has pictures_dir (where to save pictures) and work_dir (a scratch folder). use only the python "
    "standard library plus packages already installed (opencv-python-headless is installed on windows as cv2). "
    "do not use eval, exec, getattr, importlib or similar. declare in `permissions` everything the code does: "
    "network, run_programs (subprocess, os.system), files_write (saving or deleting files), system (ctypes, "
    "winreg), input_control (keyboard or mouse). a screenshot or photo saved to pictures_dir needs files_write. "
    "an optional `def selftest(ctx):` may check things without side effects (for example that a camera "
    "library imports). the user reads the code and approves it; keep it short and clear."
)


def _perms(text: str) -> list[str]:
    return sorted({p.strip() for p in text.split(",") if p.strip()})


def register_skills(registry: ToolRegistry, store: SkillStore, pictures_dir: Callable[[], Path],
                    python: str | None = None) -> ToolRegistry:
    def context() -> dict[str, str]:
        return {"pictures_dir": str(pictures_dir())}

    def vet(name: str, code: str, perms: list[str]) -> None:
        if not NAME_RE.fullmatch(name):
            raise InvalidInputError("name must be lowercase letters, digits and underscores, starting with a letter")
        found = policy.analyze(code, set(perms))
        if not found.ok:
            raise InvalidInputError("the code was refused: " + "; ".join(found.issues[:6]))

    def verify(name: str, number: int, ctx: ToolContext) -> runner.SkillRun:
        return runner.execute(store.path(name, number), "check", {}, context(), runner.CHECK_TIMEOUT,
                              ctx.cancelled, python)

    def create(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        name, perms = args["name"], _perms(args["permissions"])
        skill = store.create(name, args["description"], args["usage"], perms, args["code"])
        result = verify(name, skill.current, ctx)
        if not result.ok:
            store.discard_version(name, skill.current)
            hint = f" install it with pip, then try again: {result.missing}" if result.missing else ""
            return ToolResult.failure(f"the skill failed its check and was not installed: {result.error}.{hint}")
        return ToolResult.success(f"skill {name} installed (version 1) and passed its check. it has not been run yet: "
                                  f"use skill_run to try it. {result.output}".strip())

    def update(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        name = args["name"]
        before = store.get(name)
        if before is None:
            return ToolResult.failure(f"there is no skill called {name}.")
        perms = _perms(args["permissions"]) if args["permissions"] else before.permissions
        skill = store.update(name, args["code"], args["note"], args["description"] or None, args["usage"] or None, perms)
        result = verify(name, skill.current, ctx)
        if not result.ok:
            store.discard_version(name, skill.current)
            return ToolResult.failure(f"the new version failed its check, so version {before.current} is still in use: "
                                      f"{result.error}")
        return ToolResult.success(f"skill {name} is now version {skill.current} and passed its check.")

    def run(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        name = args["name"]
        skill = store.get(name)
        if skill is None:
            return ToolResult.failure(f"there is no skill called {name}. use skill_list to see the skills.")
        try:
            inputs = json.loads(args["args"]) if args["args"].strip() else {}
        except ValueError:
            return ToolResult.failure("args must be a json object, like {\"seconds\": 3}.")
        if not isinstance(inputs, dict):
            return ToolResult.failure("args must be a json object.")
        outcome = runner.execute(store.path(name, skill.current), "run", inputs, context(), runner.RUN_TIMEOUT,
                                 ctx.cancelled, python)
        if not outcome.ok:
            extra = f" (the skill needs the python package {outcome.missing})" if outcome.missing else ""
            return ToolResult.failure(f"skill {name} v{skill.current} failed: {outcome.error}{extra}")
        store.mark_verified(name)
        return ToolResult.success(outcome.output or "done.")

    def listing(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        names = store.names()
        if not names:
            return ToolResult.success("there are no skills yet.", [])
        lines = []
        for n in names:
            s = store.get(n)
            if s is not None:
                lines.append(f"{s.name} v{s.current} ({'works' if s.verified else 'not yet run'}; permissions: "
                             f"{', '.join(s.permissions) or 'none'}): {s.description} | args: {s.usage or 'none'}")
        return ToolResult.success("\n".join(lines), names)

    def rollback(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        skill = store.rollback(args["name"])
        return ToolResult.success(f"skill {skill.name} is back on version {skill.current}.")

    def remove(args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        if not store.remove(args["name"]):
            return ToolResult.failure(f"there is no skill called {args['name']}.")
        return ToolResult.success(f"skill {args['name']} was removed (a copy is kept in the _removed folder).")

    def check_create(args: dict[str, Any]) -> None:
        vet(args["name"], args["code"], _perms(args["permissions"]))
        if store.get(args["name"]) is not None:
            raise InvalidInputError("that name is taken: use skill_update to change it")

    def check_update(args: dict[str, Any]) -> None:
        before = store.get(args["name"])
        if before is None:
            raise InvalidInputError(f"there is no skill called {args['name']}")
        vet(args["name"], args["code"], _perms(args["permissions"]) if args["permissions"] else before.permissions)

    def create_detail(args: dict[str, Any]) -> str:
        return (f"skill: {args['name']}\npermissions: {args['permissions'] or 'none'}\n"
                f"what it does: {args['description']}\n\n{args['code']}")

    def update_detail(args: dict[str, Any]) -> str:
        perms = args["permissions"] or ", ".join(store.get(args["name"]).permissions) or "none"
        return (f"skill: {args['name']} (change: {args['note']})\npermissions: {perms}\n\n"
                f"{store.diff(args['name'], args['code'])}")

    registry.register(Tool(
        "skill_create", CREATE_HELP, create,
        (Param("name", "string", "lowercase letters, digits, underscores, like take_photo"),
         Param("description", "string", "one sentence: what it does"),
         Param("usage", "string", "the args it expects, like {\"seconds\": 3}, or none", required=False, default="none"),
         Param("permissions", "string", "comma separated from: network, run_programs, files_write, system, "
               "input_control; empty if none", required=False, default=""),
         Param("code", "string", "the full python code")),
        Risk.DANGEROUS, 60, check=check_create, detail=create_detail,
        summary=lambda a: f"install a new skill called {a.get('name', '')}: {a.get('description', '')} "
                          f"(permissions: {str(a.get('permissions', '')).strip() or 'none'}). read the code below."))
    registry.register(Tool(
        "skill_update", "fix or improve an existing skill with new full code (same rules as skill_create). use it "
        "when a skill failed: read the error, then send corrected code with a short note.", update,
        (Param("name", "string", "the skill to change"), Param("code", "string", "the full new python code"),
         Param("note", "string", "what changed and why"),
         Param("description", "string", "new description, or empty to keep", required=False, default=""),
         Param("usage", "string", "new args description, or empty to keep", required=False, default=""),
         Param("permissions", "string", "new permissions list, or empty to keep", required=False, default="")),
        Risk.DANGEROUS, 60, check=check_update, detail=update_detail,
        summary=lambda a: f"change the skill {a.get('name', '')}: {a.get('note', '')}. read the changes below."))
    registry.register(Tool("skill_run", "run one of jarvis's skills. args is a json object text, like {\"seconds\": 3}.",
                           run, (Param("name", "string", "the skill name"),
                                 Param("args", "string", "json object of inputs, or {}", required=False, default="{}")),
                           Risk.WRITE, 90,
                           summary=lambda a: f"run the skill {a.get('name', '')} with {str(a.get('args', '{}'))[:200]}"))
    registry.register(Tool("skill_list", "list the skills jarvis has made, with what each does and its arguments.",
                           listing, (), Risk.SAFE, 10))
    registry.register(Tool("skill_rollback", "go back to the previous version of a skill after a bad change.", rollback,
                           (Param("name", "string", "the skill"),), Risk.WRITE, 10,
                           summary=lambda a: f"go back to the previous version of the skill {a.get('name', '')}"))
    registry.register(Tool("skill_remove", "remove a skill (it is moved aside, not erased).", remove,
                           (Param("name", "string", "the skill"),), Risk.DANGEROUS, 10,
                           summary=lambda a: f"remove the skill {a.get('name', '')}"))
    return registry


__all__ = ["SkillError", "register_skills"]
