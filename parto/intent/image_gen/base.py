# parto/intent/image_gen/base.py
"""
Parto Image Generation Infrastructure — Provider Interface
Decoupled completely from Intent Recognition LLM providers.
Author: Ali Kamrani (MRThugh)
"""

from __future__ import annotations
from abc import ABC, abstractmethod
import threading
from typing import Optional, Tuple

from .models import (
    ImageEditRequest,
    ImageGenCapabilities,
    ImageGenRequest,
    ImageGenResult,
    ImageInpaintRequest,
    ProgressCallback,
)


class ImageGenerationProvider(ABC):
    """Abstract base interface for external or local image generation/editing backends."""

    provider_id: str = "base"

    @abstractmethod
    def get_capabilities(self) -> ImageGenCapabilities:
        ...

    @abstractmethod
    def validate_configuration(self) -> Tuple[bool, str, str]:
        """Return (valid, message_en, message_fa)."""
        ...

    @abstractmethod
    def generate_image(
        self,
        request: ImageGenRequest,
        cancel_event: Optional[threading.Event] = None,
        progress_cb: Optional[ProgressCallback] = None,
    ) -> ImageGenResult:
        ...

    @abstractmethod
    def edit_image(
        self,
        request: ImageEditRequest,
        cancel_event: Optional[threading.Event] = None,
        progress_cb: Optional[ProgressCallback] = None,
    ) -> ImageGenResult:
        ...

    @abstractmethod
    def inpaint(
        self,
        request: ImageInpaintRequest,
        cancel_event: Optional[threading.Event] = None,
        progress_cb: Optional[ProgressCallback] = None,
    ) -> ImageGenResult:
        ...

    def cancel(self) -> None:
        """Cooperative cancellation hook for subclasses."""
        return None

    def test_connection(
        self,
        cancel_event: Optional[threading.Event] = None,
    ) -> Tuple[bool, str, str]:
        """Verify provider configuration & reachability without generating full assets."""
        return self.validate_configuration()
