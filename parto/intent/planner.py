# parto/intent/planner.py
"""
Parto Multi-Layer Intent System — Layer 6: Action Planning & Multi-Step Orchestration
Transforms recognized intents into an ordered ExecutionPlan with dependencies,
atomic transaction flags, confirmation gates, and bilingual plan summaries.
Author: Ali Kamrani (MRThugh)
"""

from __future__ import annotations
from typing import Any, Dict, List, Optional
import uuid

from .models import (
    ConversationContext,
    ExecutionPlan,
    LanguageCode,
    PlanStep,
    RecognizedIntent,
)
from .registry import CapabilityRegistry, get_capability_registry

_NON_TRANSACTIONAL_CAPS = frozenset({
    "cap.document.new",
    "cap.document.info",
    "cap.history.undo",
    "cap.history.redo",
    "cap.view.zoom",
    "cap.brush.configure",
})


class ActionPlanner:
    """Layer 6 processor: generates structured ExecutionPlan instances."""

    def __init__(self, registry: Optional[CapabilityRegistry] = None):
        self.registry = registry or get_capability_registry()

    def build_plan(
        self,
        intents: List[RecognizedIntent],
        context: ConversationContext,
        language: LanguageCode = LanguageCode.EN,
        provider_name: str = "native",
    ) -> ExecutionPlan:
        plan_id = uuid.uuid4().hex[:10]
        steps: List[PlanStep] = []
        requires_conf = False
        reasons: List[str] = []

        for idx, intent in enumerate(intents):
            cap = self.registry.get(intent.capability_id)
            step_id = f"{plan_id}_s{idx + 1}"
            deps = [steps[-1].step_id] if steps else []

            if cap is None:
                steps.append(
                    PlanStep(
                        step_id=step_id,
                        capability_id=intent.capability_id,
                        params=dict(intent.params),
                        description_en=f"Unknown capability: {intent.capability_id}",
                        description_fa=f"عملیات ناشناخته: {intent.capability_id}",
                        depends_on=deps,
                        requires_confirmation=False,
                    )
                )
                continue

            desc_en, desc_fa = self._describe_step(cap.capability_id, cap.title_en, cap.title_fa, intent.params)
            step_conf = bool(cap.requires_confirmation or cap.is_destructive)
            if step_conf:
                requires_conf = True
                reasons.append(desc_en)

            steps.append(
                PlanStep(
                    step_id=step_id,
                    capability_id=cap.capability_id,
                    params=dict(intent.params),
                    description_en=desc_en,
                    description_fa=desc_fa,
                    depends_on=deps,
                    requires_confirmation=step_conf,
                )
            )

        transactional_steps = [s for s in steps if s.capability_id not in _NON_TRANSACTIONAL_CAPS]
        # Only group into a single atomic history transaction when all steps after any document.new
        # are multiple transactional domain edits and there are no history-stack commands mixed in.
        has_history_or_reset = any(
            s.capability_id in ("cap.document.new", "cap.history.undo", "cap.history.redo")
            for s in steps
        )
        use_tx = (len(transactional_steps) > 1) and (not has_history_or_reset)

        summary_en = " -> ".join(s.description_en for s in steps) if steps else "No action"
        summary_fa = " ← ".join(s.description_fa for s in steps) if steps else "بدون عملیات"

        return ExecutionPlan(
            plan_id=plan_id,
            steps=steps,
            use_transaction=use_tx,
            requires_confirmation=requires_conf,
            confirmation_reasons=reasons,
            summary_en=summary_en,
            summary_fa=summary_fa,
            language=language,
            provider_name=provider_name,
        )

    @staticmethod
    def _describe_step(
        capability_id: str,
        title_en: str,
        title_fa: str,
        params: Dict[str, Any],
    ) -> tuple[str, str]:
        if capability_id == "cap.document.new":
            w = params.get("width", 1920)
            h = params.get("height", 1080)
            return f"New canvas ({w}x{h})", f"ایجاد بوم جدید ({w}×{h})"
        if capability_id == "cap.layer.create":
            name = params.get("name")
            if name:
                return f"Create layer '{name}'", f"ایجاد لایه «{name}»"
            return title_en, title_fa
        if capability_id == "cap.layer.rename":
            nn = params.get("new_name", "")
            return f"Rename layer to '{nn}'", f"تغییر نام لایه به «{nn}»"
        if capability_id == "cap.layer.set_opacity":
            pct = params.get("opacity_percent", 100)
            return f"Set layer opacity to {pct:g}%", f"تنظیم شفافیت لایه روی {pct:g}٪"
        if capability_id == "cap.layer.set_visibility":
            vis = params.get("visible")
            if vis is True:
                return "Show layer", "نمایش لایه"
            if vis is False:
                return "Hide layer", "مخفی کردن لایه"
            return "Toggle layer visibility", "تغییر نمایش لایه"
        if capability_id == "cap.transform.rotate":
            d = params.get("direction", "cw")
            if d == "180":
                return "Rotate 180°", "چرخش ۱۸۰ درجه"
            if d == "ccw":
                return "Rotate 90° CCW", "چرخش ۹۰ درجه پادساعتگرد"
            return "Rotate 90° CW", "چرخش ۹۰ درجه ساعتگرد"
        if capability_id == "cap.transform.flip":
            axis = params.get("axis", "horizontal")
            if axis == "vertical":
                return "Flip Vertical", "قرینه عمودی"
            return "Flip Horizontal", "قرینه افقی"
        if capability_id == "cap.transform.resize":
            if params.get("scale_percent") is not None:
                pct = params["scale_percent"]
                return f"Resize by {pct:g}%", f"تغییر اندازه به {pct:g}٪"
            w = params.get("width")
            h = params.get("height")
            return f"Resize to {w}x{h}", f"تغییر اندازه به {w}×{h}"
        if capability_id == "cap.transform.crop":
            return (
                f"Crop to ({params.get('x1')}, {params.get('y1')}, {params.get('x2')}, {params.get('y2')})",
                f"برش تصویر در ({params.get('x1')}, {params.get('y1')}, {params.get('x2')}, {params.get('y2')})",
            )
        if capability_id == "cap.filter.apply":
            fn = params.get("filter_name", "")
            return f"Apply '{fn}' filter", f"اعمال فیلتر {fn}"
        if capability_id == "cap.adjust.color":
            parts_en = []
            parts_fa = []
            for k, label_fa in (
                ("brightness", "روشنایی"),
                ("contrast", "کنتراست"),
                ("saturation", "اشباع"),
                ("sharpness", "وضوح"),
            ):
                if k in params and params[k] is not None:
                    parts_en.append(f"{k}={params[k]}")
                    parts_fa.append(f"{label_fa}={params[k]}")
            if parts_en:
                return f"Adjust color ({', '.join(parts_en)})", f"تنظیم رنگ ({'، '.join(parts_fa)})"
        if capability_id == "cap.brush.configure":
            return f"Configure brush ({params})", f"تنظیم قلم‌مو ({params})"
        return title_en, title_fa
