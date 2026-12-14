"""builds the provider the settings ask for, and enforces the privacy gate.

rules: the cloud is used only if the user chose it AND turned cloud providers on in privacy
settings AND supplied a key. if any of that is missing the answer is an error the user can read,
never a quiet switch to a different provider.
"""

from __future__ import annotations

import os

import httpx

from jarvis.ai.errors import RemoteProviderBlockedError
from jarvis.ai.ollama import OllamaProvider
from jarvis.ai.openai_compat import OpenAICompatibleProvider
from jarvis.ai.provider import AIProvider
from jarvis.core.config import Settings
from jarvis.core.errors import ConfigError
from jarvis.core.secrets import GROQ_KEY, SecretStore


class CloudKeyMissingError(ConfigError):
    code = "provider.key_missing"
    user_message = "no api key yet. paste your groq key here (it starts with gsk_) and jarvis will save it and turn the ai on."


def create_provider(settings: Settings, client: httpx.Client | None = None,
                    secrets: SecretStore | None = None) -> AIProvider:
    ai = settings.ai
    if ai.provider == "cloud":
        if not settings.privacy.allow_cloud_providers:
            raise RemoteProviderBlockedError("cloud provider chosen but cloud providers are off")
        key = (secrets.get(GROQ_KEY) if secrets is not None else None) or os.environ.get(ai.cloud_key_env, "")
        if not key.strip():
            raise CloudKeyMissingError("no saved key and the environment variable is empty")
        return OpenAICompatibleProvider(ai.cloud_url, key, ai.timeout_seconds, client=client)
    return OllamaProvider(ai.ollama_url, ai.timeout_seconds, allow_remote=settings.privacy.allow_cloud_providers,
                          client=client, keep_alive=ai.keep_alive)
