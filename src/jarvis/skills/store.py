"""skills on disk: one folder per skill, every version kept, so a bad change can be rolled back.
nothing is held in memory. layout: skills/<name>/manifest.json and skills/<name>/v1.py, v2.py ..."""

from __future__ import annotations

import difflib
import hashlib
import json
import re
import shutil
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from jarvis.core.errors import ErrorCategory, InvalidInputError, JarvisError

NAME_RE = re.compile(r"[a-z][a-z0-9_]{1,39}")
MAX_VERSIONS = 20
REMOVED = "_removed"


class SkillError(JarvisError):
    code = "skills.error"
    category = ErrorCategory.INPUT
    user_message = "that skill action did not work."


@dataclass
class Version:
    number: int
    created: float
    note: str
    sha256: str


@dataclass
class Skill:
    name: str
    description: str
    usage: str
    permissions: list[str]
    current: int
    verified: bool = False
    versions: list[Version] = field(default_factory=list)


class SkillStore:
    def __init__(self, root: Path) -> None:
        self.root = root
        self._lock = threading.RLock()

    # -- reading -----------------------------------------------------------------------

    def names(self) -> list[str]:
        if not self.root.is_dir():
            return []
        return sorted(p.name for p in self.root.iterdir() if p.is_dir() and (p / "manifest.json").exists()
                      and not p.name.startswith("_"))

    def get(self, name: str) -> Skill | None:
        self._check_name(name)
        path = self.root / name / "manifest.json"
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            return Skill(raw["name"], raw["description"], raw.get("usage", ""), list(raw.get("permissions", [])),
                         int(raw["current"]), bool(raw.get("verified", False)),
                         [Version(**v) for v in raw.get("versions", [])])
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def code(self, name: str, version: int | None = None) -> str:
        skill = self.get(name)
        if skill is None:
            raise SkillError(f"there is no skill called {name}")
        return self.path(name, version or skill.current).read_text(encoding="utf-8")

    def path(self, name: str, version: int) -> Path:
        self._check_name(name)
        return self.root / name / f"v{int(version)}.py"

    # -- writing -----------------------------------------------------------------------

    def create(self, name: str, description: str, usage: str, permissions: list[str], code: str) -> Skill:
        with self._lock:
            if self.get(name) is not None:
                raise SkillError(f"a skill called {name} already exists; update it instead")
            folder = self.root / name
            folder.mkdir(parents=True, exist_ok=True)
            skill = Skill(name, description.strip()[:300], usage.strip()[:600], sorted(set(permissions)), 0)
            return self._add_version(skill, code, "first version")

    def update(self, name: str, code: str, note: str, description: str | None = None, usage: str | None = None,
               permissions: list[str] | None = None) -> Skill:
        with self._lock:
            skill = self.get(name)
            if skill is None:
                raise SkillError(f"there is no skill called {name}")
            if description:
                skill.description = description.strip()[:300]
            if usage:
                skill.usage = usage.strip()[:600]
            if permissions is not None:
                skill.permissions = sorted(set(permissions))
            skill.verified = False  # new code has not worked yet
            return self._add_version(skill, code, note.strip()[:200] or "update")

    def _add_version(self, skill: Skill, code: str, note: str) -> Skill:
        number = max((v.number for v in skill.versions), default=0) + 1
        self.path(skill.name, number).write_text(code, encoding="utf-8")
        skill.versions.append(Version(number, time.time(), note, hashlib.sha256(code.encode()).hexdigest()))
        skill.current = number
        while len(skill.versions) > MAX_VERSIONS:  # old versions fall away, never the current one
            old = skill.versions.pop(0)
            self.path(skill.name, old.number).unlink(missing_ok=True)
        self._save(skill)
        return skill

    def mark_verified(self, name: str) -> None:
        with self._lock:
            skill = self.get(name)
            if skill is not None and not skill.verified:
                skill.verified = True
                self._save(skill)

    def discard_version(self, name: str, number: int) -> Skill | None:
        """drop a version that failed its check, going back to the one before (or removing a new skill)."""
        with self._lock:
            skill = self.get(name)
            if skill is None:
                return None
            skill.versions = [v for v in skill.versions if v.number != number]
            self.path(name, number).unlink(missing_ok=True)
            if not skill.versions:
                shutil.rmtree(self.root / name, ignore_errors=True)
                return None
            skill.current = skill.versions[-1].number
            self._save(skill)
            return skill

    def rollback(self, name: str) -> Skill:
        with self._lock:
            skill = self.get(name)
            if skill is None:
                raise SkillError(f"there is no skill called {name}")
            earlier = [v.number for v in skill.versions if v.number < skill.current]
            if not earlier:
                raise SkillError(f"{name} has no earlier version to go back to")
            skill.current = max(earlier)
            self._save(skill)
            return skill

    def remove(self, name: str) -> bool:
        """moves the skill aside (never deletes it outright), so it can be recovered by hand."""
        with self._lock:
            if self.get(name) is None:
                return False
            target = self.root / REMOVED / f"{name}-{time.strftime('%Y%m%d-%H%M%S')}"
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(self.root / name), str(target))
            return True

    def diff(self, name: str, new_code: str) -> str:
        old = self.code(name)
        lines = difflib.unified_diff(old.splitlines(), new_code.splitlines(), "current", "proposed", lineterm="", n=2)
        return "\n".join(lines) or "(no changes to the code)"

    def _save(self, skill: Skill) -> None:
        data = {"name": skill.name, "description": skill.description, "usage": skill.usage,
                "permissions": skill.permissions, "current": skill.current, "verified": skill.verified,
                "versions": [v.__dict__ for v in skill.versions]}
        path = self.root / skill.name / "manifest.json"
        tmp = path.with_name("manifest.json.tmp")
        tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
        tmp.replace(path)

    @staticmethod
    def _check_name(name: str) -> None:
        if not NAME_RE.fullmatch(name):
            raise InvalidInputError("skill names use lowercase letters, digits and underscores (2 to 40 characters)")
