# parto/intent/validator.py
"""
Parto Multi-Layer Intent System — Layer 7: Permission, Precondition & Safety Validation
Enforces capability schema types/bounds, document/layer preconditions, destructive
operation confirmation policies, prompt-injection guards, DAG plan integrity,
external image upload consent disclosures, and user-configured AgentPermissions.
Author: Ali Kamrani (MRThugh)
"""

from __future__ import annotations
import os
import re
from typing import Any, List, Optional

from .models import (
    AgentPermissions,
    CapabilityDefinition,
    CapabilityParameter,
    ExecutionPlan,
    ValidationResult,
)
from .planner import MAX_PLAN_STEPS, ActionPlanner
from .registry import CapabilityRegistry, get_capability_registry
from .security import PromptSecurityGuard, is_safe_reference_file

_HEX_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}([0-9a-fA-F]{2})?$")


class PermissionValidator:
    """Layer 7 processor: validates an ExecutionPlan before execution."""

    def __init__(self, registry: Optional[CapabilityRegistry] = None):
        self.registry = registry or get_capability_registry()

    def validate_plan(
        self,
        plan: ExecutionPlan,
        document: Any,
        canvas: Optional[Any] = None,
        permissions: Optional[AgentPermissions] = None,
        image_provider_is_local: bool = False,
        upload_consent_granted: bool = False,
    ) -> ValidationResult:
        perms = permissions or AgentPermissions()
        errors_en: List[str] = []
        errors_fa: List[str] = []
        requires_conf = False
        conf_en: List[str] = []
        conf_fa: List[str] = []
        requires_upload_consent = False
        upload_disc_en = ""
        upload_disc_fa = ""

        if not plan.steps:
            return ValidationResult(
                valid=False,
                errors_en=["No actionable steps in plan."],
                errors_fa=["هیچ عملیات قابل اجرایی در طرح وجود ندارد."],
            )

        if len(plan.steps) > MAX_PLAN_STEPS:
            return ValidationResult(
                valid=False,
                errors_en=[f"Execution plan exceeds safety cap of {MAX_PLAN_STEPS} steps."],
                errors_fa=[f"تعداد مراحل برنامه اجرا از سقف مجاز ({MAX_PLAN_STEPS}) بیشتر است."],
            )

        try:
            ordered_steps = ActionPlanner.topological_sort(plan.steps)
        except ValueError:
            return ValidationResult(
                valid=False,
                errors_en=["Execution plan dependency graph contains a cycle or invalid dependency."],
                errors_fa=["ساختار وابستگی مراحل برنامه نامعتبر یا دارای چرخه است."],
            )

        # Virtual document state across sequential steps in topological order
        v_has_doc = bool(document is not None and getattr(document, "has_image", False))
        v_w = int(getattr(document, "width", 0)) if v_has_doc else 0
        v_h = int(getattr(document, "height", 0)) if v_has_doc else 0
        layers = list(getattr(document, "layers", [])) if document is not None else []
        v_layers = len(layers) if v_has_doc else 0
        v_active_idx = int(getattr(document, "active_layer_index", -1)) if v_has_doc else -1
        history = getattr(document, "history", None) if document is not None else None
        v_can_undo = bool(getattr(history, "can_undo", False)) if history else False
        v_can_redo = bool(getattr(history, "can_redo", False)) if history else False

        for step in ordered_steps:
            cap = self.registry.get(step.capability_id)
            if cap is None:
                errors_en.append(f"Unregistered capability '{step.capability_id}' is not allowed.")
                errors_fa.append(f"قابلیت ثبت‌نشده «{step.capability_id}» مجاز نیست.")
                continue

            # 1. Agent permission gates
            if not perms.is_category_allowed(cap.category):
                errors_en.append(f"Permission denied for '{cap.category}' operations ({cap.title_en}).")
                errors_fa.append(f"دسترسی برای عملیات بخش «{cap.category}» ({cap.title_fa}) غیرفعال است.")
                continue

            if cap.is_destructive and not perms.allow_destructive:
                errors_en.append(f"Destructive operation '{cap.title_en}' is disabled by user policy.")
                errors_fa.append(f"عملیات حساس «{cap.title_fa}» توسط تنظیمات کاربر غیرفعال شده است.")
                continue

            if "allow_external_image_upload" in cap.permission_requirements and not image_provider_is_local:
                if not perms.allow_external_image_upload:
                    errors_en.append("External image upload is disabled by user privacy policy.")
                    errors_fa.append("ارسال تصویر به سرویس بیرونی در تنظیمات حریم خصوصی غیرفعال است.")
                    continue
                if perms.require_pixel_upload_confirmation and not upload_consent_granted:
                    requires_upload_consent = True
                    upload_disc_en = (
                        "This image edit sends your current canvas image to the configured external Image Provider. "
                        "Confirm to upload and preview the edited result."
                    )
                    upload_disc_fa = (
                        "این عملیات برای ویرایش هوشمند، تصویر بوم فعلی را به سرویس تولید تصویر پیکربندی‌شده ارسال می‌کند. "
                        "آیا ارسال تصویر و دریافت پیش‌نمایش را تأیید می‌کنید؟"
                    )

            # 2. Document & canvas preconditions
            if cap.requires_document and not v_has_doc:
                errors_en.append(f"'{cap.title_en}' requires an open document image.")
                errors_fa.append(f"عملیات «{cap.title_fa}» نیازمند باز بودن یک تصویر یا بوم است.")
                continue

            if cap.requires_active_layer and (v_layers <= 0 or v_active_idx < 0):
                errors_en.append(f"'{cap.title_en}' requires an active layer.")
                errors_fa.append(f"عملیات «{cap.title_fa}» نیازمند وجود یک لایه فعال است.")
                continue

            if cap.capability_id in ("cap.view.zoom", "cap.selection.modify") and canvas is None:
                errors_en.append(f"'{cap.title_en}' requires an active canvas viewport.")
                errors_fa.append(f"عملیات «{cap.title_fa}» نیازمند پنجره بوم فعال است.")
                continue

            # 3. Parameter schema + prompt security validation
            self._validate_params(cap, step.params, errors_en, errors_fa)
            for pkey in ("prompt", "negative_prompt", "new_name", "layer_name"):
                pval = step.params.get(pkey)
                if isinstance(pval, str):
                    inj = PromptSecurityGuard.detect_injection(pval)
                    if inj:
                        errors_en.append(f"Unsafe input rejected in '{pkey}'.")
                        errors_fa.append(f"ورودی ناامن در فیلد «{pkey}» مسدود شد.")

            # 4. Capability-specific domain constraints
            cid = cap.capability_id
            if cid == "cap.layer.delete":
                if v_layers <= 1:
                    errors_en.append("Cannot delete the only remaining layer in the document.")
                    errors_fa.append("امکان حذف تنها لایه باقیمانده تصویر وجود ندارد.")
                else:
                    idx = step.params.get("layer_index")
                    if idx is not None and not (0 <= int(idx) < v_layers):
                        errors_en.append(f"Layer index {idx} is out of range (0..{v_layers - 1}).")
                        errors_fa.append(f"شماره لایه {idx} خارج از محدوده مجاز (0 تا {v_layers - 1}) است.")
                    name = step.params.get("layer_name")
                    if name and idx is None and not any(getattr(l, "name", "").lower() == str(name).lower() for l in layers):
                        errors_en.append(f"Layer '{name}' was not found.")
                        errors_fa.append(f"لایه «{name}» پیدا نشد.")

            elif cid == "cap.layer.select":
                idx = step.params.get("layer_index")
                name = step.params.get("layer_name")
                if idx is None and not name:
                    errors_en.append("Specify a layer index or name to select.")
                    errors_fa.append("شماره یا نام لایه را برای انتخاب مشخص کنید.")
                elif idx is not None and not (0 <= int(idx) < v_layers):
                    errors_en.append(f"Layer index {idx} is out of range (0..{v_layers - 1}).")
                    errors_fa.append(f"شماره لایه {idx} خارج از محدوده (0 تا {v_layers - 1}) است.")
                elif name and not any(getattr(l, "name", "").lower() == str(name).lower() for l in layers):
                    errors_en.append(f"Layer '{name}' was not found.")
                    errors_fa.append(f"لایه «{name}» پیدا نشد.")

            elif cid == "cap.layer.merge_down":
                if v_layers < 2 or v_active_idx <= 0:
                    errors_en.append("Merge Down requires at least two layers and an active layer above the bottom.")
                    errors_fa.append("ادغام با پایین نیازمند حداقل دو لایه و قرار داشتن روی لایه بالایی است.")

            elif cid == "cap.layer.move_up":
                if v_active_idx >= v_layers - 1:
                    errors_en.append("Active layer is already at the top of the stack.")
                    errors_fa.append("لایه فعال هم‌اکنون در بالاترین سطح قرار دارد.")

            elif cid == "cap.layer.move_down":
                if v_active_idx <= 0:
                    errors_en.append("Active layer is already at the bottom of the stack.")
                    errors_fa.append("لایه فعال هم‌اکنون در پایین‌ترین سطح قرار دارد.")

            elif cid == "cap.transform.resize":
                has_dims = step.params.get("width") is not None and step.params.get("height") is not None
                has_pct = step.params.get("scale_percent") is not None
                if not has_dims and not has_pct:
                    errors_en.append("Resize requires width/height or scale_percent.")
                    errors_fa.append("تغییر اندازه نیازمند عرض و ارتفاع یا درصد مقیاس است.")

            elif cid == "cap.transform.crop":
                try:
                    x1 = int(step.params.get("x1", 0))
                    y1 = int(step.params.get("y1", 0))
                    x2 = int(step.params.get("x2", 0))
                    y2 = int(step.params.get("y2", 0))
                    cx1, cy1 = max(0, min(v_w, x1)), max(0, min(v_h, y1))
                    cx2, cy2 = max(0, min(v_w, x2)), max(0, min(v_h, y2))
                    if cx2 <= cx1 or cy2 <= cy1:
                        errors_en.append(f"Crop rectangle ({x1}, {y1}, {x2}, {y2}) does not intersect canvas ({v_w}x{v_h}).")
                        errors_fa.append(f"محدوده برش ({x1}, {y1}, {x2}, {y2}) با ابعاد بوم ({v_w}×{v_h}) همپوشانی معتبر ندارد.")
                except (TypeError, ValueError):
                    errors_en.append("Invalid crop coordinates.")
                    errors_fa.append("مختصات برش نامعتبر است.")

            elif cid == "cap.history.undo" and not v_can_undo:
                errors_en.append("Nothing to undo.")
                errors_fa.append("عملیاتی برای واگرد وجود ندارد.")

            elif cid == "cap.history.redo" and not v_can_redo:
                errors_en.append("Nothing to redo.")
                errors_fa.append("عملیاتی برای انجام دوباره وجود ندارد.")

            elif cid == "cap.image.generate":
                ref_path = step.params.get("reference_image_path")
                if ref_path:
                    if not isinstance(ref_path, str):
                        errors_en.append("Reference image file path must be a string.")
                        errors_fa.append("مسیر فایل تصویر مرجع باید متنی باشد.")
                    else:
                        ok_ref, ref_reason = is_safe_reference_file(ref_path)
                        if not ok_ref:
                            errors_en.append(ref_reason or "Reference image file path is missing or invalid.")
                            errors_fa.append("مسیر فایل تصویر مرجع نامعتبر است یا یافت نشد.")

            # Enforce explicit capability preconditions generically
            for pre in cap.preconditions:
                if pre == "has_selection":
                    sel_ok = False
                    if canvas is not None:
                        sel_state = getattr(canvas, "selection_state", None)
                        sel_obj = getattr(canvas, "selection", None)
                        if sel_obj is not None and hasattr(sel_obj, "has_selection"):
                            sel_ok = bool(sel_obj.has_selection())
                        elif sel_state is not None:
                            sel_ok = str(sel_state).lower() not in ("none", "deselect", "empty", "")
                    if not sel_ok:
                        errors_en.append(f"'{cap.title_en}' requires an active selection.")
                        errors_fa.append(f"عملیات «{cap.title_fa}» نیازمند وجود محدوده انتخاب‌شده است.")
                elif pre == "canvas_available" and canvas is None:
                    errors_en.append(f"'{cap.title_en}' requires an active canvas viewport.")
                    errors_fa.append(f"عملیات «{cap.title_fa}» نیازمند بوم فعال است.")

            # 5. Confirmation gate
            if (cap.requires_confirmation or cap.is_destructive) and perms.require_confirmation_for_destructive:
                requires_conf = True
                conf_en.append(step.description_en or cap.title_en)
                conf_fa.append(step.description_fa or cap.title_fa)

            # 6. Advance virtual state for subsequent dependent steps
            if cid == "cap.document.new":
                v_has_doc = True
                v_w = int(step.params.get("width", 1920))
                v_h = int(step.params.get("height", 1080))
                v_layers = 1
                v_active_idx = 0
                v_can_undo = False
                v_can_redo = False
            elif cid in ("cap.layer.create", "cap.layer.duplicate"):
                v_layers += 1
                v_active_idx = max(0, v_active_idx + 1)
                v_can_undo = True
            elif cid == "cap.layer.delete" and v_layers > 1:
                v_layers -= 1
                v_active_idx = min(v_active_idx, v_layers - 1)
                v_can_undo = True
            elif cid == "cap.layer.merge_down" and v_layers >= 2 and v_active_idx > 0:
                v_layers -= 1
                v_active_idx -= 1
                v_can_undo = True
            elif cid == "cap.layer.move_up" and v_active_idx < v_layers - 1:
                v_active_idx += 1
                v_can_undo = True
            elif cid == "cap.layer.move_down" and v_active_idx > 0:
                v_active_idx -= 1
                v_can_undo = True
            elif cid == "cap.transform.rotate":
                if step.params.get("direction", "cw") != "180":
                    v_w, v_h = v_h, v_w
                v_can_undo = True
            elif cid == "cap.transform.resize":
                if step.params.get("width") and step.params.get("height"):
                    v_w = int(step.params["width"])
                    v_h = int(step.params["height"])
                elif step.params.get("scale_percent"):
                    pct = float(step.params["scale_percent"]) / 100.0
                    v_w = max(1, int(round(v_w * pct)))
                    v_h = max(1, int(round(v_h * pct)))
                v_can_undo = True
            elif cid == "cap.transform.crop" and v_w > 0 and v_h > 0:
                x1 = max(0, min(v_w, int(step.params.get("x1", 0))))
                y1 = max(0, min(v_h, int(step.params.get("y1", 0))))
                x2 = max(0, min(v_w, int(step.params.get("x2", v_w))))
                y2 = max(0, min(v_h, int(step.params.get("y2", v_h))))
                if x2 > x1 and y2 > y1:
                    v_w, v_h = x2 - x1, y2 - y1
                v_can_undo = True
            elif cid not in ("cap.document.info", "cap.view.zoom", "cap.brush.configure", "cap.history.undo", "cap.history.redo", "cap.image.generate", "cap.image.edit", "cap.image.inpaint"):
                v_can_undo = True

        return ValidationResult(
            valid=len(errors_en) == 0,
            errors_en=errors_en,
            errors_fa=errors_fa,
            requires_confirmation=(requires_conf or requires_upload_consent),
            confirmation_reasons_en=conf_en,
            confirmation_reasons_fa=conf_fa,
            requires_upload_consent=requires_upload_consent,
            upload_disclosure_en=upload_disc_en,
            upload_disclosure_fa=upload_disc_fa,
        )

    @staticmethod
    def _validate_params(
        cap: CapabilityDefinition,
        params: dict,
        errors_en: List[str],
        errors_fa: List[str],
    ) -> None:
        known_names = {p.name for p in cap.parameters}
        for key in params:
            if key not in known_names:
                errors_en.append(f"Unknown parameter '{key}' for '{cap.title_en}'.")
                errors_fa.append(f"پارامتر ناشناخته «{key}» برای «{cap.title_fa}» مجاز نیست.")

        for pspec in cap.parameters:
            if pspec.required and (pspec.name not in params or params[pspec.name] is None or params[pspec.name] == ""):
                errors_en.append(f"Missing required parameter '{pspec.name}' for '{cap.title_en}'.")
                errors_fa.append(f"پارامتر ضروری «{pspec.name}» برای «{cap.title_fa}» مشخص نشده است.")
                continue

            if pspec.name not in params or params[pspec.name] is None:
                continue

            val = params[pspec.name]
            PermissionValidator._validate_single_param(cap, pspec, val, errors_en, errors_fa)

    @staticmethod
    def _validate_single_param(
        cap: CapabilityDefinition,
        pspec: CapabilityParameter,
        val: Any,
        errors_en: List[str],
        errors_fa: List[str],
    ) -> None:
        if pspec.param_type == "int":
            if isinstance(val, bool) or not isinstance(val, (int, float)):
                errors_en.append(f"Parameter '{pspec.name}' must be an integer.")
                errors_fa.append(f"پارامتر «{pspec.name}» باید عدد صحیح باشد.")
                return
            num = float(val)
        elif pspec.param_type == "float":
            if isinstance(val, bool) or not isinstance(val, (int, float)):
                errors_en.append(f"Parameter '{pspec.name}' must be a number.")
                errors_fa.append(f"پارامتر «{pspec.name}» باید عددی باشد.")
                return
            num = float(val)
        elif pspec.param_type == "bool":
            if not isinstance(val, bool):
                errors_en.append(f"Parameter '{pspec.name}' must be a boolean.")
                errors_fa.append(f"پارامتر «{pspec.name}» باید بولی (درست/نادرست) باشد.")
            return
        elif pspec.param_type == "color":
            if not isinstance(val, str) or not _HEX_COLOR_RE.match(val.strip()):
                errors_en.append(f"Parameter '{pspec.name}' must be a #RRGGBB hex color.")
                errors_fa.append(f"پارامتر «{pspec.name}» باید کد رنگ معتبر #RRGGBB باشد.")
            return
        else:
            num = None

        if num is not None:
            if pspec.min_value is not None and num < pspec.min_value:
                errors_en.append(f"Parameter '{pspec.name}' ({num}) must be >= {pspec.min_value}.")
                errors_fa.append(f"مقدار «{pspec.name}» ({num}) باید حداقل {pspec.min_value} باشد.")
            if pspec.max_value is not None and num > pspec.max_value:
                errors_en.append(f"Parameter '{pspec.name}' ({num}) must be <= {pspec.max_value}.")
                errors_fa.append(f"مقدار «{pspec.name}» ({num}) نباید بیشتر از {pspec.max_value} باشد.")

        if pspec.choices and val not in pspec.choices:
            errors_en.append(f"Invalid value '{val}' for '{pspec.name}'. Allowed: {', '.join(map(str, pspec.choices))}.")
            errors_fa.append(f"مقدار «{val}» برای «{pspec.name}» نامعتبر است.")
