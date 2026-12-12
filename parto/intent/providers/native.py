# parto/intent/providers/native.py
"""
Parto Multi-Layer Intent System — Native Offline Intent Provider
Zero network calls, zero API keys, deterministic bilingual EN/FA recognition.
Author: Ali Kamrani (MRThugh)
"""

from __future__ import annotations
import threading
from typing import Any, Dict, Optional, Tuple

from ..models import NormalizedInput
from ..recognizer import IntentRecognizer
from ..registry import CapabilityRegistry
from .base import IntentProvider, ProviderResponse


class NativeIntentProvider(IntentProvider):
    """Default offline deterministic intent recognition provider."""

    name = "native"

    def __init__(self, recognizer: Optional[IntentRecognizer] = None):
        self._recognizer = recognizer or IntentRecognizer()

    def recognize(
        self,
        norm: NormalizedInput,
        context_snapshot: Dict[str, Any],
        registry: CapabilityRegistry,
        cancel_event: Optional[threading.Event] = None,
    ) -> ProviderResponse:
        if cancel_event is not None and cancel_event.is_set():
            return ProviderResponse(provider_name=self.name, cancelled=True)
        intents = self._recognizer.recognize(norm)
        return ProviderResponse(provider_name=self.name, intents=intents)

    def test_connection(
        self,
        cancel_event: Optional[threading.Event] = None,
    ) -> Tuple[bool, str, str]:
        return (
            True,
            "Native offline intent engine is ready (no API key or internet required).",
            "موتور بومی و آفلاین تحلیل دستور آماده است (بدون نیاز به کلید یا اینترنت).",
        )
