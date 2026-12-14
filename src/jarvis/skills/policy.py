"""static review of skill code, before anything is installed or run. it finds what the code can do
(network, running programs, writing files, ...) and compares that with what the skill declares, so
the user is shown honest permissions. this is a safety net against mistakes and sloppy code, not a
sandbox against a determined attacker: that is why the user also reads the code and approves it."""

from __future__ import annotations

import ast
from dataclasses import dataclass, field

PERMISSIONS = ("network", "run_programs", "files_write", "system", "input_control")
MAX_CODE_CHARS = 20_000

ALWAYS_BANNED_MODULES = frozenset({
    "importlib", "builtins", "pickle", "marshal", "shelve", "keyring", "code", "codeop", "runpy", "imp", "zipimport",
    "pdb", "jarvis", "sqlite3",
})
BANNED_NAMES = frozenset({
    "eval", "exec", "compile", "__import__", "getattr", "setattr", "delattr", "globals", "locals", "vars",
    "breakpoint", "input", "__builtins__",
})
MODULE_PERMISSION = {
    "network": {"socket", "ssl", "urllib", "http", "ftplib", "smtplib", "poplib", "imaplib", "telnetlib", "xmlrpc",
                "requests", "httpx", "aiohttp", "websockets", "websocket", "webbrowser"},
    "run_programs": {"subprocess", "multiprocessing", "pty"},
    "system": {"ctypes", "winreg", "_winapi", "msvcrt", "signal", "win32api", "win32con", "win32gui", "win32com",
               "pythoncom", "comtypes", "pywinauto"},
    "input_control": {"pyautogui", "pynput", "keyboard", "mouse"},
}
OS_RUN = frozenset({"system", "popen", "startfile", "execv", "execve", "execl", "execle", "execlp", "execvp", "spawnl",
                    "spawnv", "spawnlp", "spawnvp", "posix_spawn"})
FILE_WRITE_ATTRS = frozenset({
    "write_text", "write_bytes", "unlink", "rmdir", "mkdir", "touch", "rename", "remove", "removedirs", "makedirs",
    "rmtree", "copy", "copy2", "copyfile", "copytree", "move", "chmod", "imwrite", "to_png", "shot", "screenshot",
    "save", "truncate", "symlink_to", "hardlink_to",
})
WRITE_MODES = set("wax+")


@dataclass
class Analysis:
    issues: list[str] = field(default_factory=list)  # reasons the code is refused
    required: set[str] = field(default_factory=set)  # permissions the code needs
    imports: set[str] = field(default_factory=set)  # top-level modules it imports

    @property
    def ok(self) -> bool:
        return not self.issues


def _top(name: str) -> str:
    return name.split(".")[0]


def analyze(code: str, declared: set[str] | frozenset[str] = frozenset()) -> Analysis:
    result = Analysis()
    if not code.strip():
        result.issues.append("the code is empty")
        return result
    if len(code) > MAX_CODE_CHARS:
        result.issues.append(f"the code is longer than {MAX_CODE_CHARS} characters; split it into smaller skills")
        return result
    unknown = sorted(set(declared) - set(PERMISSIONS))
    if unknown:
        result.issues.append(f"unknown permissions: {', '.join(unknown)} (allowed: {', '.join(PERMISSIONS)})")
    try:
        tree = ast.parse(code)
    except SyntaxError as exc:
        result.issues.append(f"syntax error on line {exc.lineno}: {exc.msg}")
        return result

    run_fn = next((n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "run"), None)
    if run_fn is None:
        result.issues.append("define a module-level function: def run(args, ctx)")
    elif len(run_fn.args.args) != 2 or run_fn.args.vararg or run_fn.args.kwarg:
        result.issues.append("run must take exactly two parameters: def run(args, ctx)")

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                _module(alias.name, result)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                result.issues.append("relative imports are not allowed")
            elif node.module:
                _module(node.module, result)
                if _top(node.module) == "os":
                    for alias in node.names:  # from os import system
                        _os_attr(alias.name, result)
        elif isinstance(node, ast.Name) and node.id in BANNED_NAMES:
            result.issues.append(f"line {node.lineno}: '{node.id}' is not allowed")
        elif isinstance(node, ast.Attribute):
            if node.attr.startswith("__") and node.attr.endswith("__") and node.attr not in ("__name__", "__file__", "__doc__"):
                result.issues.append(f"line {node.lineno}: access to '{node.attr}' is not allowed")
            _attribute(node, result)
        elif isinstance(node, ast.Call):
            _call(node, result)
    for permission in sorted(result.required - set(declared)):
        result.issues.append(f"the code needs the '{permission}' permission; declare it, or remove what needs it")
    return result


def _module(name: str, result: Analysis) -> None:
    top = _top(name)
    result.imports.add(top)
    if top in ALWAYS_BANNED_MODULES:
        result.issues.append(f"importing '{top}' is not allowed")
    for permission, modules in MODULE_PERMISSION.items():
        if top in modules:
            result.required.add(permission)


def _os_attr(name: str, result: Analysis) -> None:
    if name in OS_RUN:
        result.required.add("run_programs")
    if name in FILE_WRITE_ATTRS or name in ("open", "fdopen"):
        result.required.add("files_write")


def _attribute(node: ast.Attribute, result: Analysis) -> None:
    if isinstance(node.value, ast.Name) and node.value.id == "os":
        _os_attr(node.attr, result)
    if node.attr in FILE_WRITE_ATTRS:
        result.required.add("files_write")
    if node.attr in ("startfile", "system", "popen") and isinstance(node.value, ast.Name) and node.value.id == "os":
        result.required.add("run_programs")


def _call(node: ast.Call, result: Analysis) -> None:
    func = node.func
    if isinstance(func, ast.Name) and func.id == "open":
        mode = None
        if len(node.args) >= 2:
            mode = node.args[1]
        for kw in node.keywords:
            if kw.arg == "mode":
                mode = kw.value
        if mode is None:
            return  # read-only by default
        if isinstance(mode, ast.Constant) and isinstance(mode.value, str):
            if WRITE_MODES & set(mode.value):
                result.required.add("files_write")
        else:
            result.required.add("files_write")  # a mode computed at run time is treated as a write
    elif isinstance(func, ast.Attribute) and func.attr == "open":
        for kw in node.keywords:
            if kw.arg == "mode" and not (isinstance(kw.value, ast.Constant) and not WRITE_MODES & set(str(kw.value.value))):
                result.required.add("files_write")
        first = node.args[0] if node.args else None
        if isinstance(first, ast.Constant) and isinstance(first.value, str) and WRITE_MODES & set(first.value):
            result.required.add("files_write")
