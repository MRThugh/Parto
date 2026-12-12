# parto/intent/registry.py
"""
Parto Multi-Layer Intent System — Layer 5: Dynamic Capability Registry
Authoritative, extensible catalog of Parto editor and generative capabilities,
parameter schemas, constraints, preconditions, execution modes, verification
strategies, dynamic execution handlers, and AI tool schemas.
Zero arbitrary code or shell execution capabilities are exposed.
Author: Ali Kamrani (MRThugh)
"""

from __future__ import annotations
from typing import Callable, Dict, List, Optional, Tuple
from .models import (
    AssistantDomainMode,
    CapabilityDefinition,
    CapabilityHandler,
    CapabilityParameter,
    ExecutionMode,
)


class CapabilityRegistry:
    """Central extensible catalog of registered Parto operations accessible to intent engines."""

    _instance: Optional[CapabilityRegistry] = None

    def __init__(self):
        self._capabilities: Dict[str, CapabilityDefinition] = {}
        self._handlers: Dict[str, CapabilityHandler] = {}
        self._alias_index: Dict[str, str] = {}
        self._register_defaults()

    @classmethod
    def instance(cls) -> CapabilityRegistry:
        if cls._instance is None:
            cls._instance = CapabilityRegistry()
        return cls._instance

    def register(
        self,
        cap: CapabilityDefinition,
        handler: Optional[CapabilityHandler] = None,
    ) -> None:
        """Register or update a capability definition and optional execution handler."""
        self._capabilities[cap.capability_id] = cap
        if handler is not None:
            self._handlers[cap.capability_id] = handler
        for alias in (*cap.aliases_en, *cap.aliases_fa):
            key = alias.strip().lower()
            if key:
                self._alias_index[key] = cap.capability_id

    def register_handler(self, capability_id: str, handler: CapabilityHandler) -> None:
        if capability_id not in self._capabilities:
            raise KeyError(f"Unknown capability '{capability_id}'")
        self._handlers[capability_id] = handler

    def get_handler(self, capability_id: str) -> Optional[CapabilityHandler]:
        return self._handlers.get(capability_id)

    def unregister(self, capability_id: str) -> bool:
        removed = self._capabilities.pop(capability_id, None) is not None
        self._handlers.pop(capability_id, None)
        self._alias_index = {k: v for k, v in self._alias_index.items() if v != capability_id}
        return removed

    def get(self, capability_id: str) -> Optional[CapabilityDefinition]:
        return self._capabilities.get(capability_id)

    def resolve_alias(self, alias: str) -> Optional[CapabilityDefinition]:
        cid = self._alias_index.get((alias or "").strip().lower())
        return self._capabilities.get(cid) if cid else None

    def get_by_tool_name(self, tool_name: str) -> Optional[CapabilityDefinition]:
        cid = tool_name.replace("__", ".")
        return self._capabilities.get(cid)

    def has(self, capability_id: str) -> bool:
        return capability_id in self._capabilities

    def list_all(self) -> List[CapabilityDefinition]:
        return list(self._capabilities.values())

    def list_by_category(self, category: str) -> List[CapabilityDefinition]:
        return [c for c in self._capabilities.values() if c.category == category]

    def list_by_execution_mode(self, mode: str) -> List[CapabilityDefinition]:
        return [c for c in self._capabilities.values() if mode in c.execution_modes]

    def search(self, query: str) -> List[CapabilityDefinition]:
        q = (query or "").strip().lower()
        if not q:
            return self.list_all()
        matches: List[CapabilityDefinition] = []
        for cap in self._capabilities.values():
            haystack = " ".join(
                [
                    cap.capability_id,
                    cap.title_en,
                    cap.title_fa,
                    cap.description,
                    cap.description_fa,
                    *cap.aliases_en,
                    *cap.aliases_fa,
                ]
            ).lower()
            if q in haystack:
                matches.append(cap)
        return matches

    def list_tool_schemas(self) -> List[Dict]:
        return [cap.to_tool_schema() for cap in self._capabilities.values()]

    def describe_capabilities_text(self, locale: str = "en") -> str:
        is_fa = locale.startswith("fa")
        lines: List[str] = []
        for cap in self._capabilities.values():
            title = cap.title_fa if is_fa else cap.title_en
            mode_tag = "آفلاین" if ExecutionMode.OFFLINE.value in cap.execution_modes else "نیازمند سرویس تصویر"
            if not is_fa:
                mode_tag = "Offline" if ExecutionMode.OFFLINE.value in cap.execution_modes else "Image Provider"
            lines.append(f"• {title} ({cap.capability_id}) [{mode_tag}]")
        return "\n".join(lines)

    def _register_defaults(self) -> None:
        defs = [
            CapabilityDefinition(
                capability_id="cap.document.new",
                category="document",
                title_en="New Canvas",
                title_fa="ایجاد بوم جدید",
                description="Create a new blank document canvas with specified width and height.",
                description_fa="ایجاد یک بوم سفید جدید با عرض و ارتفاع مشخص.",
                aliases_en=("new canvas", "new document", "blank canvas"),
                aliases_fa=("بوم جدید", "سند جدید", "صفحه جدید"),
                parameters=(
                    CapabilityParameter("width", "int", False, 1920, 1, 16384, description="Canvas width in pixels", title_en="Width", title_fa="عرض", unit="px", widget_type="number"),
                    CapabilityParameter("height", "int", False, 1080, 1, 16384, description="Canvas height in pixels", title_en="Height", title_fa="ارتفاع", unit="px", widget_type="number"),
                ),
                requires_document=False,
                requires_active_layer=False,
                is_destructive=False,
                is_reversible=False,
                requires_confirmation=False,
                action_id="document.new",
                verification_strategy="state_diff",
                domain_mode=AssistantDomainMode.CONTROL.value,
            ),
            CapabilityDefinition(
                capability_id="cap.document.info",
                category="view",
                title_en="Document Info",
                title_fa="مشخصات تصویر",
                description="Inspect current document dimensions, layer count, and active layer details.",
                description_fa="نمایش ابعاد تصویر، تعداد لایه‌ها و مشخصات لایه فعال.",
                aliases_en=("document info", "image info", "dimensions"),
                aliases_fa=("مشخصات تصویر", "ابعاد عکس", "اطلاعات سند"),
                parameters=(),
                requires_document=True,
                requires_active_layer=False,
                is_destructive=False,
                is_reversible=True,
                requires_confirmation=False,
                action_id="document.properties",
                verification_strategy="read_only",
                idempotent=True,
            ),
            CapabilityDefinition(
                capability_id="cap.history.undo",
                category="history",
                title_en="Undo",
                title_fa="واگرد (بازگشت)",
                description="Undo the most recent operation on the document history stack.",
                description_fa="برگرداندن آخرین تغییر ثبت‌شده در تاریخچه سند.",
                aliases_en=("undo", "revert", "step back"),
                aliases_fa=("واگرد", "برگردون", "لغو آخرین تغییر"),
                parameters=(),
                requires_document=True,
                is_reversible=True,
                action_id="history.undo",
                preconditions=("history.can_undo",),
            ),
            CapabilityDefinition(
                capability_id="cap.history.redo",
                category="history",
                title_en="Redo",
                title_fa="انجام دوباره",
                description="Redo the previously undone operation.",
                description_fa="اجرای مجدد عملیاتی که واگرد شده است.",
                aliases_en=("redo", "reapply", "do again"),
                aliases_fa=("انجام دوباره", "بازگردانی", "دوباره انجام بده"),
                parameters=(),
                requires_document=True,
                is_reversible=True,
                action_id="history.redo",
                preconditions=("history.can_redo",),
            ),
            CapabilityDefinition(
                capability_id="cap.layer.create",
                category="layer",
                title_en="Create Layer",
                title_fa="ایجاد لایه جدید",
                description="Add a new transparent layer above the active layer.",
                description_fa="افزودن یک لایه شفاف جدید بالای لایه فعال.",
                aliases_en=("create layer", "new layer", "add layer"),
                aliases_fa=("لایه جدید", "ساخت لایه", "افزودن لایه"),
                parameters=(
                    CapabilityParameter("name", "str", False, None, description="Optional layer name", title_en="Layer Name", title_fa="نام لایه", widget_type="text"),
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
                description_fa="حذف لایه فعال یا لایه مشخص‌شده (حداقل ۲ لایه نیاز است).",
                aliases_en=("delete layer", "remove layer", "drop layer"),
                aliases_fa=("حذف لایه", "پاک کردن لایه"),
                parameters=(
                    CapabilityParameter("layer_index", "int", False, None, 0, 1000, description="Target layer index", title_en="Layer Index", title_fa="شماره لایه", widget_type="number"),
                    CapabilityParameter("layer_name", "str", False, None, description="Target layer name", title_en="Layer Name", title_fa="نام لایه", widget_type="text"),
                ),
                requires_document=True,
                requires_active_layer=True,
                is_destructive=True,
                is_reversible=True,
                requires_confirmation=True,
                action_id="layer.delete",
                preconditions=("layer_count >= 2",),
                permission_requirements=("allow_layer_ops", "allow_destructive"),
            ),
            CapabilityDefinition(
                capability_id="cap.layer.duplicate",
                category="layer",
                title_en="Duplicate Layer",
                title_fa="تکثیر لایه",
                description="Duplicate the active or targeted layer.",
                description_fa="ایجاد کپی از لایه فعال یا لایه هدف.",
                aliases_en=("duplicate layer", "clone layer", "copy layer"),
                aliases_fa=("تکثیر لایه", "کپی لایه"),
                parameters=(
                    CapabilityParameter("layer_index", "int", False, None, 0, 1000, description="Target layer index", title_en="Layer Index", title_fa="شماره لایه", widget_type="number"),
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
                description_fa="تغییر نام لایه فعال یا لایه هدف.",
                aliases_en=("rename layer", "change layer name"),
                aliases_fa=("تغییر نام لایه", "نام‌گذاری لایه"),
                parameters=(
                    CapabilityParameter("new_name", "str", True, description="New name for the layer", title_en="New Name", title_fa="نام جدید", placeholder_en="e.g. Sky", placeholder_fa="مثلاً پس‌زمینه", widget_type="text", prompt_when_missing=True),
                    CapabilityParameter("layer_index", "int", False, None, 0, 1000, description="Target layer index", title_en="Layer Index", title_fa="شماره لایه", advanced=True),
                ),
                requires_document=True,
                requires_active_layer=True,
                is_reversible=True,
                idempotent=True,
            ),
            CapabilityDefinition(
                capability_id="cap.layer.select",
                category="layer",
                title_en="Select Layer",
                title_fa="انتخاب لایه",
                description="Set active layer by index or name.",
                description_fa="فعال‌سازی لایه با شماره یا نام.",
                aliases_en=("select layer", "activate layer", "switch layer"),
                aliases_fa=("انتخاب لایه", "فعال کردن لایه"),
                parameters=(
                    CapabilityParameter("layer_index", "int", False, None, 0, 1000, description="Layer index (0=bottom)", title_en="Layer Index", title_fa="شماره لایه", widget_type="number"),
                    CapabilityParameter("layer_name", "str", False, None, description="Layer name", title_en="Layer Name", title_fa="نام لایه", widget_type="text"),
                ),
                requires_document=True,
                is_reversible=True,
                idempotent=True,
            ),
            CapabilityDefinition(
                capability_id="cap.layer.move_up",
                category="layer",
                title_en="Move Layer Up",
                title_fa="انتقال لایه به بالا",
                description="Move the active or targeted layer one position higher in stack order.",
                aliases_en=("move layer up", "raise layer"),
                aliases_fa=("انتقال لایه به بالا", "لایه رو ببر بالا"),
                parameters=(
                    CapabilityParameter("layer_index", "int", False, None, 0, 1000, description="Target layer index", advanced=True),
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
                aliases_en=("move layer down", "lower layer"),
                aliases_fa=("انتقال لایه به پایین", "لایه رو بیار پایین"),
                parameters=(
                    CapabilityParameter("layer_index", "int", False, None, 0, 1000, description="Target layer index", advanced=True),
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
                aliases_en=("merge down", "merge layer"),
                aliases_fa=("ادغام لایه", "مرج لایه"),
                parameters=(),
                requires_document=True,
                requires_active_layer=True,
                is_destructive=True,
                is_reversible=True,
                requires_confirmation=True,
                action_id="layer.merge_down",
                permission_requirements=("allow_layer_ops", "allow_destructive"),
            ),
            CapabilityDefinition(
                capability_id="cap.layer.set_visibility",
                category="layer",
                title_en="Set Layer Visibility",
                title_fa="تنظیم نمایش لایه",
                description="Show, hide, or toggle layer visibility.",
                aliases_en=("hide layer", "show layer", "toggle layer visibility"),
                aliases_fa=("مخفی کردن لایه", "نمایش لایه"),
                parameters=(
                    CapabilityParameter("visible", "bool", False, None, description="True to show, False to hide, None to toggle", title_en="Visible", title_fa="نمایش داده شود", widget_type="toggle"),
                    CapabilityParameter("layer_index", "int", False, None, 0, 1000, description="Target layer index", advanced=True),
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
                aliases_en=("layer opacity", "set opacity", "layer transparency"),
                aliases_fa=("شفافیت لایه", "کدری لایه"),
                parameters=(
                    CapabilityParameter("opacity_percent", "float", True, 100.0, 0.0, 100.0, description="Opacity percentage 0..100", title_en="Opacity", title_fa="شفافیت", unit="%", step=5.0, widget_type="slider", prompt_when_missing=True),
                    CapabilityParameter("layer_index", "int", False, None, 0, 1000, description="Target layer index", advanced=True),
                ),
                requires_document=True,
                requires_active_layer=True,
                is_reversible=True,
                idempotent=True,
            ),
            CapabilityDefinition(
                capability_id="cap.transform.rotate",
                category="transform",
                title_en="Rotate Document",
                title_fa="چرخش تصویر",
                description="Rotate the document by 90 CW, 90 CCW, or 180 degrees.",
                aliases_en=("rotate", "spin"),
                aliases_fa=("چرخش", "بچرخون"),
                parameters=(
                    CapabilityParameter(
                        "direction",
                        "str",
                        False,
                        "cw",
                        choices=("cw", "ccw", "180"),
                        choices_labels={
                            "cw": ("90° Clockwise", "۹۰ درجه ساعتگرد"),
                            "ccw": ("90° Counter-Clockwise", "۹۰ درجه پادساعتگرد"),
                            "180": ("180°", "۱۸۰ درجه"),
                        },
                        description="Rotation direction: cw, ccw, or 180",
                        title_en="Direction",
                        title_fa="جهت چرخش",
                        widget_type="radio",
                        prompt_when_missing=True,
                    ),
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
                aliases_en=("flip", "mirror"),
                aliases_fa=("قرینه", "آینه"),
                parameters=(
                    CapabilityParameter(
                        "axis",
                        "str",
                        False,
                        "horizontal",
                        choices=("horizontal", "vertical"),
                        choices_labels={
                            "horizontal": ("Horizontal", "افقی"),
                            "vertical": ("Vertical", "عمودی"),
                        },
                        description="Flip axis",
                        title_en="Flip Axis",
                        title_fa="محور قرینه",
                        widget_type="radio",
                    ),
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
                aliases_en=("resize", "scale image"),
                aliases_fa=("تغییر اندازه", "تغییر سایز"),
                parameters=(
                    CapabilityParameter("width", "int", False, None, 1, 16384, description="Target width in pixels", title_en="Width", title_fa="عرض", unit="px", widget_type="number", prompt_when_missing=True),
                    CapabilityParameter("height", "int", False, None, 1, 16384, description="Target height in pixels", title_en="Height", title_fa="ارتفاع", unit="px", widget_type="number", prompt_when_missing=True),
                    CapabilityParameter("scale_percent", "float", False, None, 1.0, 1000.0, description="Optional uniform percentage scale", title_en="Scale %", title_fa="درصد مقیاس", unit="%", widget_type="number"),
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
                aliases_en=("crop", "trim"),
                aliases_fa=("برش", "کراپ"),
                parameters=(
                    CapabilityParameter("x1", "int", True, 0, 0, 16384, description="Left x coordinate", title_en="Left (X1)", title_fa="چپ (X1)", widget_type="number", prompt_when_missing=True),
                    CapabilityParameter("y1", "int", True, 0, 0, 16384, description="Top y coordinate", title_en="Top (Y1)", title_fa="بالا (Y1)", widget_type="number", prompt_when_missing=True),
                    CapabilityParameter("x2", "int", True, 100, 1, 16384, description="Right x coordinate", title_en="Right (X2)", title_fa="راست (X2)", widget_type="number", prompt_when_missing=True),
                    CapabilityParameter("y2", "int", True, 100, 1, 16384, description="Bottom y coordinate", title_en="Bottom (Y2)", title_fa="پایین (Y2)", widget_type="number", prompt_when_missing=True),
                ),
                requires_document=True,
                is_destructive=True,
                is_reversible=True,
                requires_confirmation=True,
                action_id="transform.crop",
                permission_requirements=("allow_transforms", "allow_destructive"),
            ),
            CapabilityDefinition(
                capability_id="cap.filter.apply",
                category="filter",
                title_en="Apply Filter",
                title_fa="اعمال فیلتر",
                description="Apply a photographic filter to the active layer.",
                aliases_en=("apply filter", "grayscale", "sepia", "blur", "sharpen"),
                aliases_fa=("فیلتر", "سیاه و سفید", "تار", "سپیا"),
                parameters=(
                    CapabilityParameter(
                        "filter_name",
                        "str",
                        True,
                        choices=("grayscale", "sepia", "invert", "blur", "sharpen", "edge_detect", "emboss"),
                        choices_labels={
                            "grayscale": ("Grayscale", "سیاه و سفید"),
                            "sepia": ("Sepia", "سپیا"),
                            "invert": ("Invert Colors", "نگاتیو"),
                            "blur": ("Gaussian Blur", "تاری گاوسی"),
                            "sharpen": ("Sharpen", "وضوح بیشتر"),
                            "edge_detect": ("Find Edges", "تشخیص لبه"),
                            "emboss": ("Emboss", "برجسته"),
                        },
                        description="Filter identifier",
                        title_en="Filter",
                        title_fa="فیلتر",
                        widget_type="dropdown",
                        prompt_when_missing=True,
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
                aliases_en=("adjust color", "brightness", "contrast", "saturation"),
                aliases_fa=("تنظیم نور", "روشنایی", "کنتراست", "اشباع رنگ"),
                parameters=(
                    CapabilityParameter("brightness", "float", False, 1.0, 0.0, 3.0, description="Brightness factor (1.0=unchanged)", title_en="Brightness", title_fa="روشنایی", step=0.05, widget_type="slider"),
                    CapabilityParameter("contrast", "float", False, 1.0, 0.0, 3.0, description="Contrast factor (1.0=unchanged)", title_en="Contrast", title_fa="کنتراست", step=0.05, widget_type="slider"),
                    CapabilityParameter("saturation", "float", False, 1.0, 0.0, 3.0, description="Saturation factor (1.0=unchanged)", title_en="Saturation", title_fa="اشباع رنگ", step=0.05, widget_type="slider"),
                    CapabilityParameter("sharpness", "float", False, 1.0, 0.0, 3.0, description="Sharpness factor (1.0=unchanged)", title_en="Sharpness", title_fa="وضوح", step=0.05, widget_type="slider"),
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
                aliases_en=("remove background", "cut out background"),
                aliases_fa=("حذف پس زمینه", "پاک کردن پس زمینه"),
                parameters=(
                    CapabilityParameter("tolerance", "int", False, 28, 0, 255, description="Color distance tolerance", title_en="Tolerance", title_fa="تلورانس رنگ", widget_type="slider"),
                    CapabilityParameter("feather_radius", "int", False, 2, 0, 32, description="Edge feather radius", title_en="Feather", title_fa="نرمی لبه", widget_type="slider"),
                ),
                requires_document=True,
                requires_active_layer=True,
                is_destructive=True,
                is_reversible=True,
                requires_confirmation=True,
                permission_requirements=("allow_filters", "allow_destructive"),
            ),
            CapabilityDefinition(
                capability_id="cap.brush.configure",
                category="brush",
                title_en="Configure Brush",
                title_fa="تنظیم قلم‌مو",
                description="Configure active brush size, opacity, hardness, color, or eraser mode.",
                aliases_en=("brush settings", "configure brush", "brush color"),
                aliases_fa=("تنظیم قلم", "رنگ قلم", "اندازه قلم"),
                parameters=(
                    CapabilityParameter("size", "int", False, None, 1, 500, description="Brush size in px", title_en="Size", title_fa="اندازه", unit="px", widget_type="slider"),
                    CapabilityParameter("opacity_percent", "float", False, None, 0.0, 100.0, description="Brush opacity %", title_en="Opacity", title_fa="شفافیت", unit="%", widget_type="slider"),
                    CapabilityParameter("hardness_percent", "float", False, None, 0.0, 100.0, description="Brush hardness %", title_en="Hardness", title_fa="سختی", unit="%", widget_type="slider"),
                    CapabilityParameter("color", "color", False, None, description="Hex color (#RRGGBB) or color name", title_en="Color", title_fa="رنگ", widget_type="color"),
                    CapabilityParameter("is_eraser", "bool", False, None, description="Enable/disable eraser mode", title_en="Eraser Mode", title_fa="حالت پاک‌کن", widget_type="toggle"),
                ),
                requires_document=False,
                is_reversible=True,
                idempotent=True,
            ),
            CapabilityDefinition(
                capability_id="cap.view.zoom",
                category="view",
                title_en="Zoom View",
                title_fa="بزرگنمایی نمایش",
                description="Adjust canvas zoom level (in, out, fit, actual).",
                aliases_en=("zoom", "fit screen", "actual pixels"),
                aliases_fa=("بزرگنمایی", "زوم", "متناسب با صفحه"),
                parameters=(
                    CapabilityParameter("mode", "str", True, "fit", choices=("in", "out", "fit", "actual"), description="Zoom action", title_en="Zoom Mode", title_fa="حالت نمایش", widget_type="radio"),
                ),
                requires_document=True,
                is_reversible=True,
                idempotent=True,
            ),
            CapabilityDefinition(
                capability_id="cap.selection.modify",
                category="selection",
                title_en="Modify Selection",
                title_fa="تغییر انتخاب",
                description="Select all, deselect, or invert selection on canvas.",
                aliases_en=("select all", "deselect", "invert selection"),
                aliases_fa=("انتخاب همه", "لغو انتخاب", "انتخاب معکوس"),
                parameters=(
                    CapabilityParameter("mode", "str", True, "all", choices=("all", "deselect", "invert"), description="Selection operation", title_en="Selection Mode", title_fa="نوع انتخاب", widget_type="radio"),
                ),
                requires_document=True,
                is_reversible=True,
            ),
            # --- Generative Image Create & Edit Capabilities (Independent from Intent LLM) ---
            CapabilityDefinition(
                capability_id="cap.image.generate",
                category="image_gen",
                title_en="Generate Image",
                title_fa="تولید تصویر",
                description="Generate a new image from a text prompt using the configured Image Generation Provider and preview it non-destructively before import.",
                description_fa="تولید تصویر جدید از روی متن با سرویس تولید تصویر پیکربندی‌شده و نمایش پیش‌نمایش غیرمخرب.",
                aliases_en=("generate image", "create image", "text to image", "ai art"),
                aliases_fa=("تولید تصویر", "ساخت عکس", "تولید عکس"),
                parameters=(
                    CapabilityParameter("prompt", "str", True, None, description="Visual description of the image to generate", title_en="Prompt", title_fa="توضیح تصویر (Prompt)", placeholder_en="Describe the scene...", placeholder_fa="صحنه موردنظر را توصیف کنید...", widget_type="text", prompt_when_missing=True),
                    CapabilityParameter(
                        "aspect_ratio",
                        "str",
                        False,
                        "1:1",
                        choices=("1:1", "16:9", "9:16", "4:3", "3:2", "2:3"),
                        description="Output aspect ratio",
                        title_en="Aspect Ratio",
                        title_fa="نسبت تصویر",
                        widget_type="aspect_ratio",
                        prompt_when_missing=True,
                    ),
                    CapabilityParameter(
                        "resolution",
                        "str",
                        False,
                        "1024x1024",
                        choices=("512x512", "1024x1024", "1344x768", "768x1344", "1152x896"),
                        description="Target generation resolution",
                        title_en="Resolution",
                        title_fa="رزولوشن",
                        widget_type="resolution",
                    ),
                    CapabilityParameter(
                        "style",
                        "str",
                        False,
                        "natural",
                        choices=("natural", "cinematic", "photorealistic", "illustration", "anime", "oil_painting", "cyberpunk", "scifi", "minimalist", "3d_render"),
                        choices_labels={
                            "natural": ("Natural / Balanced", "طبیعی / متعادل"),
                            "cinematic": ("Cinematic", "سینمایی"),
                            "photorealistic": ("Photorealistic", "واقع‌گرایانه"),
                            "illustration": ("Digital Illustration", "تصویرسازی دیجیتال"),
                            "anime": ("Anime", "انیمه"),
                            "oil_painting": ("Oil Painting", "نقاشی رنگ روغن"),
                            "cyberpunk": ("Cyberpunk", "سایبرپانک"),
                            "scifi": ("Sci-Fi / Futuristic", "علمی تخیلی / آینده‌نگر"),
                            "minimalist": ("Minimalist", "مینیمال"),
                            "3d_render": ("3D Render", "رندر سه‌بعدی"),
                        },
                        description="Artistic style preset",
                        title_en="Visual Style",
                        title_fa="سبک بصری",
                        widget_type="dropdown",
                        prompt_when_missing=True,
                    ),
                    CapabilityParameter(
                        "target_mode",
                        "str",
                        False,
                        "new_layer",
                        choices=("new_layer", "new_document"),
                        choices_labels={
                            "new_layer": ("Import as New Layer", "ورود به عنوان لایه جدید"),
                            "new_document": ("Open as New Document", "ایجاد سند جدید"),
                        },
                        description="How to insert accepted image into Parto",
                        title_en="Target Destination",
                        title_fa="مقصد تصویر",
                        widget_type="radio",
                    ),
                    CapabilityParameter("negative_prompt", "str", False, "", description="Elements to avoid", title_en="Negative Prompt", title_fa="موارد حذفی", widget_type="text", advanced=True),
                    CapabilityParameter("reference_image_path", "file", False, None, description="Optional reference image file", title_en="Reference Image", title_fa="تصویر مرجع", widget_type="file", advanced=True),
                ),
                requires_document=False,
                requires_active_layer=False,
                is_destructive=False,
                is_reversible=True,
                requires_confirmation=False,
                execution_modes=(ExecutionMode.EXTERNAL_IMAGE_API.value, ExecutionMode.LOCAL_IMAGE_MODEL.value),
                verification_strategy="preview_artifact",
                domain_mode=AssistantDomainMode.CREATE.value,
                permission_requirements=("allow_image_generation",),
            ),
            CapabilityDefinition(
                capability_id="cap.image.edit",
                category="image_gen",
                title_en="Edit Image with Prompt",
                title_fa="ویرایش هوشمند تصویر",
                description="Generate a non-destructive AI edit preview based on the current document composite or selection.",
                description_fa="تولید پیش‌نمایش ویرایش تصویر فعلی بر اساس دستور متنی بدون تخریب سند اصلی.",
                aliases_en=("edit image", "ai edit", "image to image"),
                aliases_fa=("ویرایش عکس با هوش مصنوعی", "تغییر آسمان", "تغییر سبک تصویر"),
                parameters=(
                    CapabilityParameter("prompt", "str", True, None, description="Edit instruction describing desired visual changes", title_en="Edit Instruction", title_fa="دستور ویرایش", widget_type="text", prompt_when_missing=True),
                    CapabilityParameter("strength", "float", False, 0.65, 0.1, 1.0, description="Edit strength (0.1..1.0)", title_en="Edit Strength", title_fa="شدت تغییر", step=0.05, widget_type="slider"),
                    CapabilityParameter("use_selection", "bool", False, True, description="Restrict edit to active selection/mask if present", title_en="Use Active Selection", title_fa="اعمال روی محدوده انتخاب‌شده", widget_type="toggle"),
                    CapabilityParameter("style", "str", False, "natural", choices=("natural", "cinematic", "photorealistic", "illustration", "anime"), description="Optional target style", title_en="Style", title_fa="سبک", widget_type="dropdown", advanced=True),
                ),
                requires_document=True,
                requires_active_layer=True,
                is_destructive=False,
                is_reversible=True,
                requires_confirmation=False,
                execution_modes=(ExecutionMode.EXTERNAL_IMAGE_API.value, ExecutionMode.LOCAL_IMAGE_MODEL.value),
                verification_strategy="preview_artifact",
                domain_mode=AssistantDomainMode.EDIT.value,
                permission_requirements=("allow_image_generation", "allow_external_image_upload"),
            ),
            CapabilityDefinition(
                capability_id="cap.image.inpaint",
                category="image_gen",
                title_en="Inpaint Selection",
                title_fa="بازسازی / پرکردن محدوده انتخابی",
                description="Inpaint the selected region of the active document and show a non-destructive preview.",
                description_fa="تغییر و بازسازی محدوده انتخاب‌شده تصویر با پیش‌نمایش غیرمخرب.",
                aliases_en=("inpaint", "generative fill"),
                aliases_fa=("بازسازی ناحیه انتخابی", "پر کردن انتخاب"),
                parameters=(
                    CapabilityParameter("prompt", "str", True, None, description="What should replace the masked/selected region", title_en="Fill Prompt", title_fa="توضیح جایگزینی", widget_type="text", prompt_when_missing=True),
                    CapabilityParameter("mask_feather", "int", False, 8, 0, 64, description="Mask edge feathering in px", title_en="Mask Feather", title_fa="نرمی حاشیه ماسک", unit="px", widget_type="slider"),
                ),
                requires_document=True,
                requires_active_layer=True,
                is_destructive=False,
                is_reversible=True,
                requires_confirmation=False,
                execution_modes=(ExecutionMode.EXTERNAL_IMAGE_API.value, ExecutionMode.LOCAL_IMAGE_MODEL.value),
                verification_strategy="preview_artifact",
                domain_mode=AssistantDomainMode.EDIT.value,
                permission_requirements=("allow_image_generation", "allow_external_image_upload"),
            ),
            CapabilityDefinition(
                capability_id="cap.image.import_generated",
                category="image_gen",
                title_en="Import Generated Image",
                title_fa="ورود تصویر تولیدشده به سند",
                description="Commit a verified preview image into Parto as a new layer or new document via Architecture 2.0 history.",
                aliases_en=("import preview", "accept generated image"),
                aliases_fa=("افزودن تصویر به سند", "پذیرش پیش‌نمایش"),
                parameters=(
                    CapabilityParameter("preview_id", "str", True, None, description="Preview artifact identifier"),
                    CapabilityParameter("target_mode", "str", False, "new_layer", choices=("new_layer", "new_document"), description="Target insertion mode"),
                    CapabilityParameter("layer_name", "str", False, None, description="Optional imported layer name"),
                ),
                requires_document=False,
                requires_active_layer=False,
                is_destructive=False,
                is_reversible=True,
                requires_confirmation=False,
                execution_modes=(ExecutionMode.OFFLINE.value,),
                verification_strategy="state_diff",
                domain_mode=AssistantDomainMode.CREATE.value,
            ),
        ]
        for cap in defs:
            self.register(cap)


def get_capability_registry() -> CapabilityRegistry:
    return CapabilityRegistry.instance()
