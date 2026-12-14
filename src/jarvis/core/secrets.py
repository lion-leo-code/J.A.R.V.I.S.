"""where secrets (api keys) live: the windows credential manager, never a settings file or the log.

`looks_like_api_key` lets the chat recognise a pasted key so it can be stored and hidden instead of
being saved as an ordinary message."""

from __future__ import annotations

import re
from typing import Protocol

from jarvis.core.errors import ErrorCategory, JarvisError

SERVICE = "jarvis"
GROQ_KEY = "groq_api_key"
KEY_SHAPE = re.compile(r"gsk_[A-Za-z0-9_\-]{20,200}")  # groq keys; one token, nothing else in the message


class SecretStoreError(JarvisError):
    code = "secrets.unavailable"
    category = ErrorCategory.ENVIRONMENT
    user_message = "the key could not be saved to the windows credential manager."


class SecretStore(Protocol):
    def get(self, name: str) -> str | None: ...

    def set(self, name: str, value: str) -> None: ...

    def delete(self, name: str) -> bool: ...


class KeyringStore:
    """the windows credential manager, through the `keyring` package."""

    def _keyring(self):
        try:
            import keyring
        except ImportError as exc:
            raise SecretStoreError("keyring is not installed") from exc
        return keyring

    def get(self, name: str) -> str | None:
        try:
            return self._keyring().get_password(SERVICE, name)
        except SecretStoreError:
            return None
        except Exception:  # noqa: BLE001 - a broken backend means "no key", not a crash
            return None

    def set(self, name: str, value: str) -> None:
        try:
            self._keyring().set_password(SERVICE, name, value)
        except SecretStoreError:
            raise
        except Exception as exc:
            raise SecretStoreError(exc.__class__.__name__) from exc

    def delete(self, name: str) -> bool:
        try:
            self._keyring().delete_password(SERVICE, name)
            return True
        except Exception:  # noqa: BLE001 - nothing stored is fine
            return False


class MemoryStore:
    """for tests and for running without a credential manager. forgets everything on exit."""

    def __init__(self) -> None:
        self._data: dict[str, str] = {}

    def get(self, name: str) -> str | None:
        return self._data.get(name)

    def set(self, name: str, value: str) -> None:
        self._data[name] = value

    def delete(self, name: str) -> bool:
        return self._data.pop(name, None) is not None


def looks_like_api_key(text: str) -> bool:
    return bool(KEY_SHAPE.fullmatch(text.strip()))
