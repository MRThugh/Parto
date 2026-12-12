# parto/intent/providers/__init__.py
"""
Parto Multi-Layer Intent System — Intent Providers Package
Dual-mode factory between deterministic NativeIntentProvider (offline default)
and optional OpenAICompatibleProvider.
Author: Ali Kamrani (MRThugh)
"""

from __future__ import annotations
from typing import Optional

from ..security import AIPreferences, CredentialStore
from .base import IntentProvider, ProviderResponse
from .native import NativeIntentProvider
from .openai_compatible import OpenAICompatibleProvider


def create_provider_from_preferences(
    prefs: AIPreferences,
    credential_store: Optional[CredentialStore] = None,
) -> IntentProvider:
    if prefs.ai_enabled and prefs.mode == "ai":
        return OpenAICompatibleProvider(
            endpoint_url=prefs.endpoint_url,
            model=prefs.model,
            credential_store=credential_store,
            timeout_seconds=prefs.timeout_seconds,
        )
    return NativeIntentProvider()


__all__ = [
    "IntentProvider",
    "ProviderResponse",
    "NativeIntentProvider",
    "OpenAICompatibleProvider",
    "create_provider_from_preferences",
]
