# parto/intent/providers/base.py
"""
Parto Multi-Layer Intent System — Provider Interface & Response Contract
Author: Ali Kamrani (MRThugh)
"""

from __future__ import annotations
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
import threading
from typing import Any, Dict, List, Optional, Tuple

from ..models import NormalizedInput, RecognizedIntent
from ..registry import CapabilityRegistry


@dataclass
class ProviderResponse:
    provider_name: str
    intents: List[RecognizedIntent] = field(default_factory=list)
    clarification_en: Optional[str] = None
    clarification_fa: Optional[str] = None
    error_en: Optional[str] = None
    error_fa: Optional[str] = None
    cancelled: bool = False


class IntentProvider(ABC):
    """Abstract base for intent recognition providers (Native offline vs External AI)."""

    name: str = "base"

    @abstractmethod
    def recognize(
        self,
        norm: NormalizedInput,
        context_snapshot: Dict[str, Any],
        registry: CapabilityRegistry,
        cancel_event: Optional[threading.Event] = None,
    ) -> ProviderResponse:
        ...

    @abstractmethod
    def test_connection(
        self,
        cancel_event: Optional[threading.Event] = None,
    ) -> Tuple[bool, str, str]:
        """Return (ok, message_en, message_fa)."""
        ...
