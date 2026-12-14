"""secrets, the pasted-key check, config model chains and the key lookup in the factory."""

import sys
import types

import pytest

from jarvis.ai.factory import CloudKeyMissingError, create_provider
from jarvis.core.config import AI, Settings, looks_demanding
from jarvis.core.secrets import (
    GROQ_KEY,
    KeyringStore,
    MemoryStore,
    SecretStoreError,
    looks_like_api_key,
)
from jarvis.ui.text import is_clean

KEY = "gsk_" + "a1B2c3D4" * 5


@pytest.mark.parametrize("text", [KEY, f"  {KEY}\n", "gsk_" + "x" * 30])
def test_pasted_keys_are_recognised(text):
    assert looks_like_api_key(text)


@pytest.mark.parametrize("text", ["gsk_short", f"my key is {KEY}", f"{KEY} please", "sk-" + "a" * 40, "hello", "",
                                  f"{KEY}\nsecond line"])
def test_ordinary_messages_are_not_keys(text):
    assert not looks_like_api_key(text)


def test_memory_store_round_trip():
    store = MemoryStore()
    assert store.get("a") is None and not store.delete("a")
    store.set("a", "1")
    assert store.get("a") == "1" and store.delete("a") and store.get("a") is None


def fake_keyring(monkeypatch, fail=False):
    data = {}

    def boom(*a):
        raise RuntimeError("no backend")

    module = types.SimpleNamespace(
        get_password=boom if fail else (lambda s, n: data.get((s, n))),
        set_password=boom if fail else (lambda s, n, v: data.__setitem__((s, n), v)),
        delete_password=boom if fail else (lambda s, n: data.pop((s, n))),
    )
    monkeypatch.setitem(sys.modules, "keyring", module)
    return data


def test_keyring_store_uses_the_credential_manager(monkeypatch):
    data = fake_keyring(monkeypatch)
    store = KeyringStore()
    store.set(GROQ_KEY, KEY)
    assert data == {("jarvis", GROQ_KEY): KEY} and store.get(GROQ_KEY) == KEY
    assert store.delete(GROQ_KEY) and store.get(GROQ_KEY) is None


def test_a_broken_credential_manager_never_crashes(monkeypatch):
    fake_keyring(monkeypatch, fail=True)
    store = KeyringStore()
    assert store.get("x") is None and not store.delete("x")
    with pytest.raises(SecretStoreError) as info:
        store.set("x", "y")
    assert is_clean(info.value.user_message)


def test_without_the_keyring_package(monkeypatch):
    monkeypatch.setitem(sys.modules, "keyring", None)
    store = KeyringStore()
    assert store.get("x") is None
    with pytest.raises(SecretStoreError):
        store.set("x", "y")


# -- the factory finds the key ---------------------------------------------------------------------------


def allowed():
    s = Settings()
    s.privacy.allow_cloud_providers = True
    return s


def test_the_saved_key_wins_over_the_environment(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "gsk_from_env_" + "z" * 20)
    store = MemoryStore()
    store.set(GROQ_KEY, KEY)
    provider = create_provider(allowed(), secrets=store)
    assert KEY in provider._headers["Authorization"]
    provider.close()


def test_the_environment_is_the_fallback(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", KEY)
    provider = create_provider(allowed(), secrets=MemoryStore())
    assert KEY in provider._headers["Authorization"]
    provider.close()


def test_no_key_anywhere_asks_the_user_to_paste_one(monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    with pytest.raises(CloudKeyMissingError) as info:
        create_provider(allowed(), secrets=MemoryStore())
    assert "paste" in info.value.user_message and is_clean(info.value.user_message)


# -- the model chain --------------------------------------------------------------------------------------------


def test_model_chain_and_demanding_requests():
    ai = AI(provider="cloud")
    assert ai.model_chain("hi") == ["openai/gpt-oss-20b", "openai/gpt-oss-120b"]
    assert ai.model_chain("write a story") == ["openai/gpt-oss-120b", "openai/gpt-oss-20b"]
    assert AI(provider="cloud", smart_routing=False).model_chain("write a story")[0] == "openai/gpt-oss-20b"
    assert AI(provider="ollama").model_chain("write a story") == ["llama3.2:3b"]
    assert AI(provider="cloud", cloud_fallback_models=[]).model_chain("hi") == ["openai/gpt-oss-20b"]
    assert looks_demanding("x" * 501) and looks_demanding("```py\nprint()\n```") and looks_demanding("do it step by step")
    assert not looks_demanding("what time is it") and not looks_demanding("")
