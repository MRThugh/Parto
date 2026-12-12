# parto/intent/image_gen/models.py
"""
Parto Image Generation Infrastructure — Core Data Contracts
Pure Python dataclasses and enums for Create, Edit, and Inpaint requests,
provider capabilities, progress updates, and validated image results.
Author: Ali Kamrani (MRThugh)
"""

from __future__ import annotations
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Dict, Optional, Tuple


class ImageGenMode(str, Enum):
    CREATE = "create"
    EDIT = "edit"
    INPAINT = "inpaint"


class ImportTarget(str, Enum):
    NEW_LAYER = "new_layer"
    NEW_DOCUMENT = "new_document"


@dataclass(frozen=True)
class ImageGenCapabilities:
    supports_create: bool = True
    supports_edit: bool = False
    supports_inpaint: bool = False
    supports_aspect_ratio: bool = True
    supports_negative_prompt: bool = False
    supports_local_offline: bool = False
    max_width: int = 2048
    max_height: int = 2048


@dataclass(frozen=True)
class ImageGenProviderPreset:
    provider_type: str
    display_name_en: str
    display_name_fa: str
    default_endpoint: str
    default_model: str
    requires_api_key: bool = True
    is_local: bool = False


@dataclass
class ImageGenRequest:
    prompt: str
    aspect_ratio: str = "1:1"
    width: int = 1024
    height: int = 1024
    style: str = "natural"
    negative_prompt: str = ""
    reference_image_bytes: Optional[bytes] = None
    seed: Optional[int] = None
    extra: Dict[str, Any] = field(default_factory=dict)


@dataclass
class ImageEditRequest:
    prompt: str
    source_image_bytes: bytes
    strength: float = 0.65
    style: str = "natural"
    width: int = 1024
    height: int = 1024
    extra: Dict[str, Any] = field(default_factory=dict)


@dataclass
class ImageInpaintRequest:
    prompt: str
    source_image_bytes: bytes
    mask_image_bytes: bytes
    mask_feather: int = 8
    width: int = 1024
    height: int = 1024
    extra: Dict[str, Any] = field(default_factory=dict)


@dataclass
class ImageGenProgress:
    stage: str = "preparing"
    percent: int = 0
    message_en: str = ""
    message_fa: str = ""


@dataclass
class ImageGenResult:
    success: bool
    image_bytes: bytes = b""
    image_format: str = "png"
    width: int = 0
    height: int = 0
    provider_id: str = ""
    model: str = ""
    error_en: str = ""
    error_fa: str = ""
    cancelled: bool = False
    metadata: Dict[str, Any] = field(default_factory=dict)


ProgressCallback = Callable[[ImageGenProgress], None]
