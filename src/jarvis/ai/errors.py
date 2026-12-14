"""provider failures, as jarvis errors (so the ui and logs treat them like any other failure).

user messages are lowercase and never contain raw exception text.
"""

from __future__ import annotations

from jarvis.core.errors import ErrorCategory, JarvisError, ProviderUnavailableError

__all__ = [
    "ModelNotFoundError",
    "ProviderProtocolError",
    "ProviderTimeoutError",
    "ProviderUnavailableError",
    "RemoteProviderBlockedError",
]


class ModelNotFoundError(JarvisError):
    code = "provider.model_not_found"
    category = ErrorCategory.ENVIRONMENT
    user_message = "the selected model is not installed. pick another model or install it."


class ProviderTimeoutError(JarvisError):
    code = "provider.timeout"
    category = ErrorCategory.TRANSIENT
    user_message = "the model took too long to respond. you can try again."


class ProviderProtocolError(JarvisError):
    code = "provider.protocol"
    category = ErrorCategory.TRANSIENT
    user_message = "the ai provider sent a response jarvis could not read. you can try again."


class RemoteProviderBlockedError(JarvisError):
    code = "provider.remote_blocked"
    category = ErrorCategory.PERMISSION
    user_message = "this provider is not on this computer, and sending data off it is not allowed."
