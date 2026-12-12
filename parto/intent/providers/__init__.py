# parto/intent/providers/__init__.py
"""
Parto Multi-Layer Intent System — Intent Providers Registry & Factory
Dual-mode factory between deterministic NativeIntentProvider (offline default)
and extensible OpenAI-compatible external AI provider presets.
Author: Ali Kamrani (MRThugh)
"""

from __future__ import annotations
from dataclasses import dataclass
from typing import Callable, Dict, List, Optional

from ..security import AIPreferences, CredentialStore
from .base import IntentProvider, ProviderResponse
from .native import NativeIntentProvider
from .openai_compatible import OpenAICompatibleProvider


@dataclass(frozen=True)
class ProviderPreset:
    provider_type: str
    display_name_en: str
    display_name_fa: str
    default_endpoint: str
    default_model: str
    requires_api_key: bool = True


_PROVIDER_PRESETS: Dict[str, ProviderPreset] = {
    "openai_compatible": ProviderPreset(
        provider_type="openai_compatible",
        display_name_en="OpenAI-Compatible (Custom Endpoint)",
        display_name_fa="سازگار با OpenAI (نشانی سفارشی)",
        default_endpoint="https://api.openai.com/v1",
        default_model="gpt-4o-mini",
        requires_api_key=True,
    ),
    "openai": ProviderPreset(
        provider_type="openai",
        display_name_en="OpenAI",
        display_name_fa="OpenAI",
        default_endpoint="https://api.openai.com/v1",
        default_model="gpt-4o-mini",
        requires_api_key=True,
    ),
    "openrouter": ProviderPreset(
        provider_type="openrouter",
        display_name_en="OpenRouter",
        display_name_fa="OpenRouter",
        default_endpoint="https://openrouter.ai/api/v1",
        default_model="openai/gpt-4o-mini",
        requires_api_key=True,
    ),
    "gemini_openai": ProviderPreset(
        provider_type="gemini_openai",
        display_name_en="Google Gemini (OpenAI-Compatible)",
        display_name_fa="گوگل جمینی (سازگار با OpenAI)",
        default_endpoint="https://generativelanguage.googleapis.com/v1beta/openai",
        default_model="gemini-2.5-flash",
        requires_api_key=True,
    ),
    "ollama": ProviderPreset(
        provider_type="ollama",
        display_name_en="Ollama (Local Server)",
        display_name_fa="Ollama (سرور محلی)",
        default_endpoint="http://localhost:11434/v1",
        default_model="llama3.2",
        requires_api_key=False,
    ),
    "lmstudio": ProviderPreset(
        provider_type="lmstudio",
        display_name_en="LM Studio (Local Server)",
        display_name_fa="LM Studio (سرور محلی)",
        default_endpoint="http://localhost:1234/v1",
        default_model="local-model",
        requires_api_key=False,
    ),
}

_CUSTOM_PROVIDER_FACTORIES: Dict[str, Callable[[AIPreferences, Optional[CredentialStore]], IntentProvider]] = {}


def list_supported_providers() -> List[ProviderPreset]:
    return list(_PROVIDER_PRESETS.values())


def get_provider_preset(provider_type: Optional[str]) -> ProviderPreset:
    key = (provider_type or "openai_compatible").strip().lower()
    return _PROVIDER_PRESETS.get(key, _PROVIDER_PRESETS["openai_compatible"])


def register_provider_adapter(
    provider_type: str,
    preset: ProviderPreset,
    factory: Optional[Callable[[AIPreferences, Optional[CredentialStore]], IntentProvider]] = None,
) -> None:
    """Register an additional provider preset or custom adapter factory."""
    _PROVIDER_PRESETS[provider_type] = preset
    if factory is not None:
        _CUSTOM_PROVIDER_FACTORIES[provider_type] = factory


def create_provider_from_preferences(
    prefs: AIPreferences,
    credential_store: Optional[CredentialStore] = None,
) -> IntentProvider:
    if prefs.ai_enabled and prefs.mode == "ai":
        pt = (prefs.provider_type or "openai_compatible").strip().lower()
        if pt in _CUSTOM_PROVIDER_FACTORIES:
            return _CUSTOM_PROVIDER_FACTORIES[pt](prefs, credential_store)
        preset = get_provider_preset(pt)
        return OpenAICompatibleProvider(
            endpoint_url=prefs.endpoint_url,
            model=prefs.model,
            credential_store=credential_store,
            timeout_seconds=prefs.timeout_seconds,
            provider_type=pt,
            requires_api_key=preset.requires_api_key,
        )
    return NativeIntentProvider()


__all__ = [
    "IntentProvider",
    "ProviderPreset",
    "ProviderResponse",
    "NativeIntentProvider",
    "OpenAICompatibleProvider",
    "create_provider_from_preferences",
    "get_provider_preset",
    "list_supported_providers",
    "register_provider_adapter",
]
