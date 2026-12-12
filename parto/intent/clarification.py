# parto/intent/clarification.py
"""
Parto Multi-Layer Intent System — Layer 4B: Universal Clarification Engine & Dynamic Form Generator
Schema-driven single-form parameter collector that:
- Never duplicates or re-asks already-extracted User/Context parameters
- Hides irrelevant or advanced parameters unless requested
- Surfaces exactly one unified dynamic form supporting all widget types
  (text, number, dropdown, radio, checkbox, toggle, slider, file, aspect_ratio, resolution, color)
- Validates submitted values strictly against capability parameter constraints
- Tracks ParameterProvenance (USER | CONTEXT | DEFAULT | FORM)
Author: Ali Kamrani (MRThugh)
"""

from __future__ import annotations
import re
from typing import Any, Dict, List, Optional, Tuple
import uuid

from .models import (
    CapabilityDefinition,
    CapabilityParameter,
    ClarificationForm,
    ConversationContext,
    FieldWidgetType,
    FormFieldOption,
    FormFieldSpec,
    FormSubmission,
    ParameterProvenance,
    RecognizedIntent,
)
from .registry import CapabilityRegistry, get_capability_registry

_HEX_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}([0-9a-fA-F]{2})?$")

# Human-friendly capability lookup metadata for ambiguity disambiguation forms
_FIELD_LABELS_FA: Dict[str, Tuple[str, str]] = {
    "opacity_percent": ("Opacity (%)", "شفافیت (درصد)"),
    "new_name": ("New Layer Name", "نام جدید لایه"),
    "layer_index": ("Target Layer", "لایه هدف"),
    "layer_name": ("Layer Name", "نام لایه"),
    "direction": ("Rotation Direction", "جهت چرخش"),
    "axis": ("Flip Axis", "محور قرینه"),
    "width": ("Width (px)", "عرض (پیکسل)"),
    "height": ("Height (px)", "ارتفاع (پیکسل)"),
    "scale_percent": ("Scale (%)", "مقیاس (درصد)"),
    "x1": ("Left (X1)", "چپ (X1)"),
    "y1": ("Top (Y1)", "بالا (Y1)"),
    "x2": ("Right (X2)", "راست (X2)"),
    "y2": ("Bottom (Y2)", "پایین (Y2)"),
    "filter_name": ("Filter", "فیلتر"),
    "prompt": ("Prompt", "توضیح تصویر (Prompt)"),
    "aspect_ratio": ("Aspect Ratio", "نسبت تصویر"),
    "resolution": ("Resolution", "رزولوشن"),
    "style": ("Visual Style", "سبک بصری"),
    "target_mode": ("Insert As", "نحوه ورود به پارتو"),
    "strength": ("Edit Strength", "شدت تغییر"),
    "use_selection": ("Use Selection Mask", "اعمال روی محدوده انتخابی"),
    "mask_feather": ("Mask Feather", "نرمی لبه ماسک"),
}


class UniversalClarificationEngine:
    """Builds and validates unified schema-driven clarification forms for any capability."""

    def __init__(self, registry: Optional[CapabilityRegistry] = None):
        self.registry = registry or get_capability_registry()

    def build_form_for_intents(
        self,
        intents: List[RecognizedIntent],
        ctx: ConversationContext,
        document: Any = None,
    ) -> Optional[ClarificationForm]:
        """
        Inspect resolved intents and generate a single unified ClarificationForm
        for the first intent requiring clarification or missing required fields.
        """
        for idx, intent in enumerate(intents):
            cap = self.registry.get(intent.capability_id)
            if intent.alternatives and (intent.needs_clarification or intent.confidence < 0.65):
                return self._build_ambiguity_form(intent, idx, intents, ctx, document)

            if cap is None:
                continue

            if intent.needs_clarification or self._has_missing_required(cap, intent):
                return self._build_capability_form(cap, intent, idx, intents, ctx, document)

        return None

    def _has_missing_required(self, cap: CapabilityDefinition, intent: RecognizedIntent) -> bool:
        for p in cap.parameters:
            if p.required:
                val = intent.params.get(p.name)
                if val is None or (isinstance(val, str) and not val.strip()):
                    return True
        return False

    def _build_ambiguity_form(
        self,
        intent: RecognizedIntent,
        target_index: int,
        all_intents: List[RecognizedIntent],
        ctx: ConversationContext,
        document: Any,
    ) -> ClarificationForm:
        options: List[FormFieldOption] = []
        seen = set()
        candidates = [(intent.capability_id, intent.confidence), *intent.alternatives]
        for cid, _conf in candidates:
            if cid in seen:
                continue
            seen.add(cid)
            cap = self.registry.get(cid)
            if cap is not None:
                options.append(FormFieldOption(cid, cap.title_en, cap.title_fa))
            else:
                options.append(FormFieldOption(cid, cid, cid))

        field = FormFieldSpec(
            name="_capability_choice",
            widget_type=FieldWidgetType.RADIO,
            label_en="Select Intended Operation",
            label_fa="عملیات موردنظر را انتخاب کنید",
            required=True,
            value=options[0].value if options else intent.capability_id,
            default_value=options[0].value if options else intent.capability_id,
            provenance=ParameterProvenance.DEFAULT,
            options=options,
        )
        return ClarificationForm(
            form_id=uuid.uuid4().hex[:10],
            capability_id=intent.capability_id,
            title_en="Multiple Interpretations Found",
            title_fa="چند برداشت ممکن وجود دارد",
            description_en=intent.clarification_en or "Please confirm which operation you meant.",
            description_fa=intent.clarification_fa or "لطفاً مشخص کنید کدام عملیات مدنظر شماست.",
            fields=[field],
            prefilled_params=dict(intent.params),
            param_provenance=dict(intent.param_provenance),
            source_intent=intent,
            pending_intents=list(all_intents),
            target_intent_index=target_index,
            is_ambiguity_choice=True,
        )

    def _build_capability_form(
        self,
        cap: CapabilityDefinition,
        intent: RecognizedIntent,
        target_index: int,
        all_intents: List[RecognizedIntent],
        ctx: ConversationContext,
        document: Any,
    ) -> ClarificationForm:
        fields: List[FormFieldSpec] = []
        prefilled = dict(intent.params)
        provenance = dict(intent.param_provenance)

        # Case A: Duplicate layer name or missing layer selection
        if self._needs_layer_picker(cap, intent, document):
            layers = list(getattr(document, "layers", [])) if document is not None else []
            target_name = str(prefilled.get("layer_name", "")).strip().lower()
            options: List[FormFieldOption] = []
            for i, lay in enumerate(layers):
                lname = getattr(lay, "name", f"Layer {i}")
                if not target_name or lname.strip().lower() == target_name:
                    options.append(FormFieldOption(i, f"{i}: {lname}", f"شماره {i}: {lname}"))
            if not options and layers:
                for i, lay in enumerate(layers):
                    lname = getattr(lay, "name", f"Layer {i}")
                    options.append(FormFieldOption(i, f"{i}: {lname}", f"شماره {i}: {lname}"))

            default_idx = options[0].value if options else (ctx.active_layer_index if ctx.active_layer_index >= 0 else 0)
            fields.append(
                FormFieldSpec(
                    name="layer_index",
                    widget_type=FieldWidgetType.RADIO if len(options) <= 4 else FieldWidgetType.DROPDOWN,
                    label_en="Select Target Layer",
                    label_fa="انتخاب لایه هدف",
                    required=True,
                    value=default_idx,
                    default_value=default_idx,
                    provenance=ParameterProvenance.CONTEXT,
                    options=options,
                )
            )

        # Case B: Capability-specific relevant missing/editable parameters
        for pspec in cap.parameters:
            # Skip already user-extracted parameters so we never re-ask
            p_prov = provenance.get(pspec.name)
            already_user_supplied = (
                pspec.name in prefilled
                and prefilled[pspec.name] is not None
                and (not isinstance(prefilled[pspec.name], str) or prefilled[pspec.name].strip() != "")
                and p_prov == ParameterProvenance.USER.value
            )
            if already_user_supplied:
                continue

            # Decide whether to include this field in the single unified form
            include = False
            if pspec.required or pspec.prompt_when_missing:
                include = True
            elif cap.capability_id in ("cap.image.generate", "cap.image.edit", "cap.image.inpaint") and not pspec.advanced:
                include = True
            elif cap.capability_id == "cap.transform.resize":
                # Surface width, height, and scale_percent together when resize needs clarification
                include = True
            elif cap.capability_id == "cap.adjust.color" and not prefilled:
                include = True

            # Hide irrelevant internal fields unless needed
            if pspec.name in ("layer_index", "layer_name") and not self._needs_layer_picker(cap, intent, document):
                include = False
            if pspec.name == "use_selection" and not ctx.has_selection:
                include = False

            if not include:
                continue

            val, val_prov = self._resolve_smart_default(cap, pspec, prefilled, provenance, ctx)
            if pspec.name == "layer_index" and any(f.name == "layer_index" for f in fields):
                continue

            fields.append(self._make_field_spec(pspec, val, val_prov))

        # Guarantee at least one interactive field if clarification flag was set with no obvious param
        if not fields and cap.parameters:
            for pspec in cap.parameters:
                if not pspec.advanced:
                    val, val_prov = self._resolve_smart_default(cap, pspec, prefilled, provenance, ctx)
                    fields.append(self._make_field_spec(pspec, val, val_prov))

        desc_en = intent.clarification_en or cap.description
        desc_fa = intent.clarification_fa or cap.description_fa or cap.title_fa

        return ClarificationForm(
            form_id=uuid.uuid4().hex[:10],
            capability_id=cap.capability_id,
            title_en=cap.title_en,
            title_fa=cap.title_fa,
            description_en=desc_en,
            description_fa=desc_fa,
            fields=fields,
            prefilled_params=prefilled,
            param_provenance=provenance,
            source_intent=intent,
            pending_intents=list(all_intents),
            target_intent_index=target_index,
            is_ambiguity_choice=False,
        )

    @staticmethod
    def _needs_layer_picker(cap: CapabilityDefinition, intent: RecognizedIntent, document: Any) -> bool:
        if document is None:
            return False
        layers = list(getattr(document, "layers", []))
        if len(layers) <= 1:
            return False
        msg = (intent.clarification_en or "") + " " + (intent.clarification_fa or "")
        if any(
            cue in msg
            for cue in ("Multiple layers", "was not found", "Which layer", "کدام شماره لایه", "پیدا نشد", "منظورتان کدام لایه", "کدام لایه")
        ):
            return True
        if cap.capability_id == "cap.layer.select" and "layer_index" not in intent.params and "layer_name" not in intent.params:
            return True
        return False

    @staticmethod
    def _resolve_smart_default(
        cap: CapabilityDefinition,
        pspec: CapabilityParameter,
        prefilled: Dict[str, Any],
        provenance: Dict[str, str],
        ctx: ConversationContext,
    ) -> Tuple[Any, ParameterProvenance]:
        if pspec.name in prefilled and prefilled[pspec.name] is not None:
            raw_prov = provenance.get(pspec.name, ParameterProvenance.USER.value)
            try:
                return prefilled[pspec.name], ParameterProvenance(raw_prov)
            except ValueError:
                return prefilled[pspec.name], ParameterProvenance.USER

        # Context-aware defaults
        if cap.capability_id == "cap.transform.resize":
            if pspec.name == "width" and ctx.width > 0:
                return ctx.width, ParameterProvenance.CONTEXT
            if pspec.name == "height" and ctx.height > 0:
                return ctx.height, ParameterProvenance.CONTEXT
        if cap.capability_id == "cap.transform.crop" and ctx.width > 0 and ctx.height > 0:
            if pspec.name == "x2":
                return ctx.width, ParameterProvenance.CONTEXT
            if pspec.name == "y2":
                return ctx.height, ParameterProvenance.CONTEXT
        if cap.capability_id == "cap.image.generate":
            if pspec.name == "aspect_ratio" and ctx.last_aspect_ratio:
                return ctx.last_aspect_ratio, ParameterProvenance.CONTEXT
            if pspec.name == "style" and ctx.last_style:
                return ctx.last_style, ParameterProvenance.CONTEXT
            if pspec.name == "target_mode":
                return ("new_layer" if ctx.has_document else "new_document"), ParameterProvenance.CONTEXT
        if pspec.name == "use_selection":
            return ctx.has_selection, ParameterProvenance.CONTEXT

        return pspec.default, ParameterProvenance.DEFAULT

    @staticmethod
    def _make_field_spec(
        pspec: CapabilityParameter,
        value: Any,
        provenance: ParameterProvenance,
    ) -> FormFieldSpec:
        default_en, default_fa = _FIELD_LABELS_FA.get(pspec.name, (pspec.name.replace("_", " ").title(), pspec.name))
        label_en = pspec.title_en or default_en
        label_fa = pspec.title_fa or default_fa

        options: List[FormFieldOption] = []
        if pspec.choices:
            labels = pspec.choices_labels or {}
            for choice in pspec.choices:
                key = str(choice)
                if key in labels:
                    en_l, fa_l = labels[key]
                else:
                    en_l, fa_l = key, key
                options.append(FormFieldOption(choice, en_l, fa_l))

        return FormFieldSpec(
            name=pspec.name,
            widget_type=pspec.effective_widget_type(),
            label_en=label_en,
            label_fa=label_fa,
            required=pspec.required,
            value=value,
            default_value=pspec.default,
            provenance=provenance,
            options=options,
            min_value=pspec.min_value,
            max_value=pspec.max_value,
            step=pspec.step,
            unit=pspec.unit,
            placeholder_en=pspec.placeholder_en or pspec.description,
            placeholder_fa=pspec.placeholder_fa or pspec.description_fa or label_fa,
            help_en=pspec.description,
            help_fa=pspec.description_fa,
        )

    def validate_submission(
        self,
        form: ClarificationForm,
        submission: FormSubmission,
    ) -> Tuple[bool, List[str], List[str], Dict[str, Any], Dict[str, str]]:
        """
        Validate a user's FormSubmission against field specs and capability parameter rules.
        Returns (valid, errors_en, errors_fa, cleaned_params, updated_provenance).
        """
        errors_en: List[str] = []
        errors_fa: List[str] = []
        cleaned: Dict[str, Any] = dict(form.prefilled_params)
        provenance: Dict[str, str] = dict(form.param_provenance)

        if submission.cancelled:
            return False, ["Form cancelled."], ["فرم لغو شد."], cleaned, provenance

        if form.is_ambiguity_choice:
            chosen = submission.values.get("_capability_choice")
            if not chosen:
                errors_en.append("Please choose one of the operations.")
                errors_fa.append("لطفاً یکی از عملیات را انتخاب کنید.")
                return False, errors_en, errors_fa, cleaned, provenance
            cleaned["_capability_choice"] = str(chosen)
            return True, [], [], cleaned, provenance

        cap = self.registry.get(form.capability_id)
        param_map = {p.name: p for p in cap.parameters} if cap else {}

        for f in form.fields:
            raw = submission.values.get(f.name)
            pspec = param_map.get(f.name)
            empty = raw is None or (isinstance(raw, str) and not raw.strip())
            if f.required and empty:
                errors_en.append(f"'{f.label_en}' is required.")
                errors_fa.append(f"فیلد «{f.label_fa}» الزامی است.")
                continue
            if empty:
                # For resize, only copy non-empty fields
                if f.name in cleaned and cleaned[f.name] is None:
                    cleaned.pop(f.name, None)
                continue

            val = raw
            if pspec is not None:
                try:
                    if pspec.param_type == "int":
                        val = int(float(raw))
                    elif pspec.param_type == "float":
                        val = float(raw)
                    elif pspec.param_type == "bool":
                        val = bool(raw)
                    elif pspec.param_type == "color":
                        val = str(raw).strip().upper()
                        if not _HEX_COLOR_RE.match(val):
                            errors_en.append(f"'{f.label_en}' must be a valid hex color (#RRGGBB).")
                            errors_fa.append(f"فیلد «{f.label_fa}» باید کد رنگ معتبر #RRGGBB باشد.")
                            continue
                    else:
                        val = str(raw).strip()
                except (TypeError, ValueError):
                    errors_en.append(f"Invalid value for '{f.label_en}'.")
                    errors_fa.append(f"مقدار «{f.label_fa}» نامعتبر است.")
                    continue

                if pspec.param_type in ("int", "float"):
                    if pspec.min_value is not None and float(val) < pspec.min_value:
                        errors_en.append(f"'{f.label_en}' must be >= {pspec.min_value}.")
                        errors_fa.append(f"مقدار «{f.label_fa}» باید حداقل {pspec.min_value} باشد.")
                        continue
                    if pspec.max_value is not None and float(val) > pspec.max_value:
                        errors_en.append(f"'{f.label_en}' must be <= {pspec.max_value}.")
                        errors_fa.append(f"مقدار «{f.label_fa}» نباید بیشتر از {pspec.max_value} باشد.")
                        continue

                if pspec.choices and val not in pspec.choices:
                    errors_en.append(f"Invalid option '{val}' for '{f.label_en}'.")
                    errors_fa.append(f"گزینه «{val}» برای «{f.label_fa}» معتبر نیست.")
                    continue

            cleaned[f.name] = val
            # Preserve USER/CONTEXT provenance if unchanged from prefilled non-default, else mark FORM
            if f.name in form.prefilled_params and form.prefilled_params[f.name] == val and f.name in provenance:
                pass
            else:
                provenance[f.name] = ParameterProvenance.FORM.value

        # Special rule for layer rename/delete when layer_index is chosen
        if "layer_index" in cleaned and cap and cap.capability_id not in ("cap.layer.delete", "cap.layer.select"):
            cleaned.pop("layer_name", None)

        # Special rule for resize: prioritize scale_percent if explicitly modified without modified dimensions
        if form.capability_id == "cap.transform.resize":
            if "scale_percent" in submission.values and submission.values["scale_percent"] not in (None, ""):
                # If width/height came only from context, clear them so scale_percent applies
                if (
                    provenance.get("width") == ParameterProvenance.CONTEXT.value
                    and provenance.get("height") == ParameterProvenance.CONTEXT.value
                ):
                    cleaned.pop("width", None)
                    cleaned.pop("height", None)

        return len(errors_en) == 0, errors_en, errors_fa, cleaned, provenance

    def apply_submission_to_intents(
        self,
        form: ClarificationForm,
        submission: FormSubmission,
    ) -> Tuple[bool, List[str], List[str], List[RecognizedIntent]]:
        """Validate submission and produce updated RecognizedIntent list ready for planning."""
        valid, err_en, err_fa, cleaned, provenance = self.validate_submission(form, submission)
        if not valid:
            return False, err_en, err_fa, []

        intents = list(form.pending_intents)
        idx = form.target_intent_index

        if form.is_ambiguity_choice:
            chosen_cid = cleaned.pop("_capability_choice")
            orig = intents[idx] if 0 <= idx < len(intents) else RecognizedIntent(chosen_cid)
            updated = RecognizedIntent(
                capability_id=chosen_cid,
                params=cleaned,
                confidence=0.95,
                source_clause=orig.source_clause,
                needs_clarification=False,
                anaphora_target=orig.anaphora_target,
                anaphora_kind=orig.anaphora_kind,
                param_provenance=provenance,
                domain_mode=orig.domain_mode,
            )
            if 0 <= idx < len(intents):
                intents[idx] = updated
            else:
                intents = [updated]
            return True, [], [], intents

        orig = intents[idx] if 0 <= idx < len(intents) else RecognizedIntent(form.capability_id)
        updated = RecognizedIntent(
            capability_id=form.capability_id,
            params=cleaned,
            confidence=max(orig.confidence, 0.94),
            source_clause=orig.source_clause,
            needs_clarification=False,
            anaphora_target=orig.anaphora_target,
            anaphora_kind=orig.anaphora_kind,
            param_provenance=provenance,
            domain_mode=orig.domain_mode,
        )
        if 0 <= idx < len(intents):
            intents[idx] = updated
        else:
            intents = [updated]
        return True, [], [], intents
