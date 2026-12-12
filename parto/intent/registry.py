# parto/intent/registry.py
"""
Parto Multi-Layer Intent System — Layer 5: Capability Registry
Authoritative catalog of Parto editor capabilities, schemas, constraints,
reversibility metadata, and AI tool schemas.
Zero arbitrary code or shell execution capabilities are exposed.
Author: Ali Kamrani (MRThugh)
"""

from __future__ import annotations
from typing import Dict, List, Optional
from .models import CapabilityDefinition, CapabilityParameter


class CapabilityRegistry:
    """Central catalog of registered Parto operations accessible to intent engines."""

    _instance: Optional[CapabilityRegistry] = None

    def __init__(self):
        self._capabilities: Dict[str, CapabilityDefinition] = {}
        self._register_defaults()

    @classmethod
    def instance(cls) -> CapabilityRegistry:
        if cls._instance is None:
            cls._instance = CapabilityRegistry()
        return cls._instance

    def register(self, cap: CapabilityDefinition) -> None:
        self._capabilities[cap.capability_id] = cap

    def get(self, capability_id: str) -> Optional[CapabilityDefinition]:
        return self._capabilities.get(capability_id)

    def get_by_tool_name(self, tool_name: str) -> Optional[CapabilityDefinition]:
        cid = tool_name.replace("__", ".")
        return self._capabilities.get(cid)

    def has(self, capability_id: str) -> bool:
        return capability_id in self._capabilities

    def list_all(self) -> List[CapabilityDefinition]:
        return list(self._capabilities.values())

    def list_tool_schemas(self) -> List[Dict]:
        return [cap.to_tool_schema() for cap in self._capabilities.values()]

    def _register_defaults(self) -> None:
        defs = [
            CapabilityDefinition(
                capability_id="cap.document.new",
                category="document",
                title_en="New Canvas",
                title_fa="ایجاد بوم جدید",
                description="Create a new blank document canvas with specified width and height.",
                parameters=(
                    CapabilityParameter("width", "int", False, 1920, 1, 16384, description="Canvas width in pixels"),
                    CapabilityParameter("height", "int", False, 1080, 1, 16384, description="Canvas height in pixels"),
                ),
                requires_document=False,
                requires_active_layer=False,
                is_destructive=False,
                is_reversible=False,
                requires_confirmation=False,
                action_id="document.new",
            ),
            CapabilityDefinition(
                capability_id="cap.document.info",
                category="view",
                title_en="Document Info",
                title_fa="مشخصات تصویر",
                description="Inspect current document dimensions, layer count, and active layer details.",
                parameters=(),
                requires_document=True,
                requires_active_layer=False,
                is_destructive=False,
                is_reversible=True,
                requires_confirmation=False,
                action_id="document.properties",
            ),
            CapabilityDefinition(
                capability_id="cap.history.undo",
                category="history",
                title_en="Undo",
                title_fa="واگرد (بازگشت)",
                description="Undo the most recent operation on the document history stack.",
                parameters=(),
                requires_document=True,
                is_reversible=True,
                action_id="history.undo",
            ),
            CapabilityDefinition(
                capability_id="cap.history.redo",
                category="history",
                title_en="Redo",
                title_fa="انجام دوباره",
                description="Redo the previously undone operation.",
                parameters=(),
                requires_document=True,
                is_reversible=True,
                action_id="history.redo",
            ),
            CapabilityDefinition(
                capability_id="cap.layer.create",
                category="layer",
                title_en="Create Layer",
                title_fa="ایجاد لایه جدید",
                description="Add a new transparent layer above the active layer.",
                parameters=(
                    CapabilityParameter("name", "str", False, None, description="Optional layer name"),
                ),
                requires_document=True,
                is_reversible=True,
                action_id="layer.create",
            ),
            CapabilityDefinition(
                capability_id="cap.layer.delete",
                category="layer",
                title_en="Delete Layer",
                title_fa="حذف لایه",
                description="Delete the active or specified layer (requires at least 2 layers).",
                parameters=(
                    CapabilityParameter("layer_index", "int", False, None, 0, 1000, description="Target layer index"),
                    CapabilityParameter("layer_name", "str", False, None, description="Target layer name"),
                ),
                requires_document=True,
                requires_active_layer=True,
                is_destructive=True,
                is_reversible=True,
                requires_confirmation=True,
                action_id="layer.delete",
            ),
            CapabilityDefinition(
                capability_id="cap.layer.duplicate",
                category="layer",
                title_en="Duplicate Layer",
                title_fa="تکثیر لایه",
                description="Duplicate the active or targeted layer.",
                parameters=(
                    CapabilityParameter("layer_index", "int", False, None, 0, 1000, description="Target layer index"),
                ),
                requires_document=True,
                requires_active_layer=True,
                is_reversible=True,
                action_id="layer.duplicate",
            ),
            CapabilityDefinition(
                capability_id="cap.layer.rename",
                category="layer",
                title_en="Rename Layer",
                title_fa="تغییر نام لایه",
                description="Rename the active or targeted layer.",
                parameters=(
                    CapabilityParameter("new_name", "str", True, description="New name for the layer"),
                    CapabilityParameter("layer_index", "int", False, None, 0, 1000, description="Target layer index"),
                ),
                requires_document=True,
                requires_active_layer=True,
                is_reversible=True,
            ),
            CapabilityDefinition(
                capability_id="cap.layer.select",
                category="layer",
                title_en="Select Layer",
                title_fa="انتخاب لایه",
                description="Set active layer by index or name.",
                parameters=(
                    CapabilityParameter("layer_index", "int", False, None, 0, 1000, description="Layer index (0=bottom)"),
                    CapabilityParameter("layer_name", "str", False, None, description="Layer name"),
                ),
                requires_document=True,
                is_reversible=True,
            ),
            CapabilityDefinition(
                capability_id="cap.layer.move_up",
                category="layer",
                title_en="Move Layer Up",
                title_fa="انتقال لایه به بالا",
                description="Move the active or targeted layer one position higher in stack order.",
                parameters=(
                    CapabilityParameter("layer_index", "int", False, None, 0, 1000, description="Target layer index"),
                ),
                requires_document=True,
                requires_active_layer=True,
                is_reversible=True,
                action_id="layer.move_up",
            ),
            CapabilityDefinition(
                capability_id="cap.layer.move_down",
                category="layer",
                title_en="Move Layer Down",
                title_fa="انتقال لایه به پایین",
                description="Move the active or targeted layer one position lower in stack order.",
                parameters=(
                    CapabilityParameter("layer_index", "int", False, None, 0, 1000, description="Target layer index"),
                ),
                requires_document=True,
                requires_active_layer=True,
                is_reversible=True,
                action_id="layer.move_down",
            ),
            CapabilityDefinition(
                capability_id="cap.layer.merge_down",
                category="layer",
                title_en="Merge Layer Down",
                title_fa="ادغام لایه با پایین",
                description="Merge active layer down into the layer beneath it.",
                parameters=(),
                requires_document=True,
                requires_active_layer=True,
                is_destructive=True,
                is_reversible=True,
                requires_confirmation=True,
                action_id="layer.merge_down",
            ),
            CapabilityDefinition(
                capability_id="cap.layer.set_visibility",
                category="layer",
                title_en="Set Layer Visibility",
                title_fa="تنظیم نمایش لایه",
                description="Show, hide, or toggle layer visibility.",
                parameters=(
                    CapabilityParameter("visible", "bool", False, None, description="True to show, False to hide, None to toggle"),
                    CapabilityParameter("layer_index", "int", False, None, 0, 1000, description="Target layer index"),
                ),
                requires_document=True,
                requires_active_layer=True,
                is_reversible=True,
                action_id="layer.toggle_visibility",
            ),
            CapabilityDefinition(
                capability_id="cap.layer.set_opacity",
                category="layer",
                title_en="Set Layer Opacity",
                title_fa="تنظیم شفافیت لایه",
                description="Set layer opacity percentage (0-100).",
                parameters=(
                    CapabilityParameter("opacity_percent", "float", True, 100.0, 0.0, 100.0, description="Opacity percentage 0..100"),
                    CapabilityParameter("layer_index", "int", False, None, 0, 1000, description="Target layer index"),
                ),
                requires_document=True,
                requires_active_layer=True,
                is_reversible=True,
            ),
            CapabilityDefinition(
                capability_id="cap.transform.rotate",
                category="transform",
                title_en="Rotate Document",
                title_fa="چرخش تصویر",
                description="Rotate the document by 90 CW, 90 CCW, or 180 degrees.",
                parameters=(
                    CapabilityParameter("direction", "str", False, "cw", choices=("cw", "ccw", "180"), description="Rotation direction: cw, ccw, or 180"),
                ),
                requires_document=True,
                is_reversible=True,
                action_id="transform.rotate_cw",
            ),
            CapabilityDefinition(
                capability_id="cap.transform.flip",
                category="transform",
                title_en="Flip Document",
                title_fa="قرینه کردن تصویر",
                description="Flip the document horizontally or vertically.",
                parameters=(
                    CapabilityParameter("axis", "str", False, "horizontal", choices=("horizontal", "vertical"), description="Flip axis"),
                ),
                requires_document=True,
                is_reversible=True,
                action_id="transform.flip_h",
            ),
            CapabilityDefinition(
                capability_id="cap.transform.resize",
                category="transform",
                title_en="Resize Canvas",
                title_fa="تغییر اندازه تصویر",
                description="Resize the document canvas and scale layers to target pixel dimensions.",
                parameters=(
                    CapabilityParameter("width", "int", False, None, 1, 16384, description="Target width in pixels"),
                    CapabilityParameter("height", "int", False, None, 1, 16384, description="Target height in pixels"),
                    CapabilityParameter("scale_percent", "float", False, None, 1.0, 1000.0, description="Optional uniform percentage scale"),
                ),
                requires_document=True,
                is_reversible=True,
                action_id="transform.resize",
            ),
            CapabilityDefinition(
                capability_id="cap.transform.crop",
                category="transform",
                title_en="Crop Canvas",
                title_fa="برش تصویر",
                description="Crop the document canvas to [x1, y1, x2, y2].",
                parameters=(
                    CapabilityParameter("x1", "int", True, 0, 0, 16384, description="Left x coordinate"),
                    CapabilityParameter("y1", "int", True, 0, 0, 16384, description="Top y coordinate"),
                    CapabilityParameter("x2", "int", True, 100, 1, 16384, description="Right x coordinate"),
                    CapabilityParameter("y2", "int", True, 100, 1, 16384, description="Bottom y coordinate"),
                ),
                requires_document=True,
                is_destructive=True,
                is_reversible=True,
                requires_confirmation=True,
                action_id="transform.crop",
            ),
            CapabilityDefinition(
                capability_id="cap.filter.apply",
                category="filter",
                title_en="Apply Filter",
                title_fa="اعمال فیلتر",
                description="Apply a photographic filter to the active layer.",
                parameters=(
                    CapabilityParameter(
                        "filter_name",
                        "str",
                        True,
                        choices=("grayscale", "sepia", "invert", "blur", "sharpen", "edge_detect", "emboss"),
                        description="Filter identifier",
                    ),
                ),
                requires_document=True,
                requires_active_layer=True,
                is_reversible=True,
            ),
            CapabilityDefinition(
                capability_id="cap.adjust.color",
                category="adjust",
                title_en="Color Adjustments",
                title_fa="تنظیمات رنگ و نور",
                description="Adjust brightness, contrast, saturation, and sharpness factors (1.0 = neutral).",
                parameters=(
                    CapabilityParameter("brightness", "float", False, 1.0, 0.0, 3.0, description="Brightness factor (1.0=unchanged)"),
                    CapabilityParameter("contrast", "float", False, 1.0, 0.0, 3.0, description="Contrast factor (1.0=unchanged)"),
                    CapabilityParameter("saturation", "float", False, 1.0, 0.0, 3.0, description="Saturation factor (1.0=unchanged)"),
                    CapabilityParameter("sharpness", "float", False, 1.0, 0.0, 3.0, description="Sharpness factor (1.0=unchanged)"),
                ),
                requires_document=True,
                requires_active_layer=True,
                is_reversible=True,
            ),
            CapabilityDefinition(
                capability_id="cap.image.remove_background",
                category="filter",
                title_en="Remove Background",
                title_fa="حذف پس‌زمینه",
                description="Remove uniform outer background from active layer.",
                parameters=(
                    CapabilityParameter("tolerance", "int", False, 28, 0, 255, description="Color distance tolerance"),
                    CapabilityParameter("feather_radius", "int", False, 2, 0, 32, description="Edge feather radius"),
                ),
                requires_document=True,
                requires_active_layer=True,
                is_destructive=True,
                is_reversible=True,
                requires_confirmation=True,
            ),
            CapabilityDefinition(
                capability_id="cap.brush.configure",
                category="brush",
                title_en="Configure Brush",
                title_fa="تنظیم قلم‌مو",
                description="Configure active brush size, opacity, hardness, color, or eraser mode.",
                parameters=(
                    CapabilityParameter("size", "int", False, None, 1, 500, description="Brush size in px"),
                    CapabilityParameter("opacity_percent", "float", False, None, 0.0, 100.0, description="Brush opacity %"),
                    CapabilityParameter("hardness_percent", "float", False, None, 0.0, 100.0, description="Brush hardness %"),
                    CapabilityParameter("color", "color", False, None, description="Hex color (#RRGGBB) or color name"),
                    CapabilityParameter("is_eraser", "bool", False, None, description="Enable/disable eraser mode"),
                ),
                requires_document=False,
                is_reversible=True,
            ),
            CapabilityDefinition(
                capability_id="cap.view.zoom",
                category="view",
                title_en="Zoom View",
                title_fa="بزرگنمایی نمایش",
                description="Adjust canvas zoom level (in, out, fit, actual).",
                parameters=(
                    CapabilityParameter("mode", "str", True, "fit", choices=("in", "out", "fit", "actual"), description="Zoom action"),
                ),
                requires_document=True,
                is_reversible=True,
            ),
            CapabilityDefinition(
                capability_id="cap.selection.modify",
                category="selection",
                title_en="Modify Selection",
                title_fa="تغییر انتخاب",
                description="Select all, deselect, or invert selection on canvas.",
                parameters=(
                    CapabilityParameter("mode", "str", True, "all", choices=("all", "deselect", "invert"), description="Selection operation"),
                ),
                requires_document=True,
                is_reversible=True,
            ),
        ]
        for cap in defs:
            self.register(cap)


def get_capability_registry() -> CapabilityRegistry:
    return CapabilityRegistry.instance()
