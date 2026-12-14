"""report what this machine has. run from the project root: python scripts/check_env.py

read-only: it installs nothing and changes nothing.
"""

import importlib.util
import json
import platform
import shutil
import sys
import urllib.request


def tool(name: str) -> str:
    return shutil.which(name) or "not found"


def module(name: str) -> str:
    return "installed" if importlib.util.find_spec(name) else "not installed"


def ollama_status(url: str = "http://127.0.0.1:11434") -> str:
    try:
        with urllib.request.urlopen(f"{url}/api/tags", timeout=2) as resp:
            models = [m["name"] for m in json.load(resp).get("models", [])]
        return "running, models: " + (", ".join(models) or "none pulled")
    except Exception:
        return "not running (or not installed)"


def main() -> int:
    ok = sys.version_info >= (3, 11)
    rows = [
        ("os", f"{platform.system()} {platform.release()} ({platform.machine()})"),
        ("python", f"{platform.python_version()} {'ok' if ok else '- need 3.11 or newer'}"),
        ("git", tool("git")),
        ("ollama binary", tool("ollama")),
        ("ollama service", ollama_status()),
        ("pyside6", module("PySide6")),
        ("keyring", module("keyring")),
        ("httpx", module("httpx")),
    ]
    for key, value in rows:
        print(f"{key:<16}{value}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
