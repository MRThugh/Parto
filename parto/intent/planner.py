# parto/intent/planner.py
"""
Parto Multi-Layer Intent System — Layer 6: Action Planning & Multi-Step DAG Orchestration
Transforms recognized intents into an ordered ExecutionPlan with explicit DAG
dependencies, cycle protection, parameter provenance, atomic transaction flags,
confirmation gates, and bilingual plan summaries.
Author: Ali Kamrani (MRThugh)
"""

from __future__ import annotations
from typing import Any, Dict, List, Optional
import uuid

from .models import (
    AssistantDomainMode,
    ConversationContext,
    ExecutionPlan,
    LanguageCode,
    PlanExecutionStatus,
    PlanStep,
    RecognizedIntent,
)
from .registry import CapabilityRegistry, get_capability_registry

MAX_PLAN_STEPS = 16

_NON_TRANSACTIONAL_CAPS = frozenset({
    "cap.document.new",
    "cap.document.info",
    "cap.history.undo",
    "cap.history.redo",
    "cap.view.zoom",
    "cap.brush.configure",
    "cap.image.generate",
    "cap.image.edit",
    "cap.image.inpaint",
    "cap.image.import_generated",
})


class ActionPlanner:
    """Layer 6 processor: generates structured DAG ExecutionPlan instances."""

    def __init__(self, registry: Optional[CapabilityRegistry] = None):
        self.registry = registry or get_capability_registry()

    def build_plan(
        self,
        intents: List[RecognizedIntent],
        context: ConversationContext,
        language: LanguageCode = LanguageCode.EN,
        provider_name: str = "native",
        domain_mode: Optional[AssistantDomainMode] = None,
    ) -> ExecutionPlan:
        plan_id = uuid.uuid4().hex[:10]
        ordered_intents = self._order_intents(intents[:MAX_PLAN_STEPS])
        steps: List[PlanStep] = []
        requires_conf = False
        reasons: List[str] = []

        for idx, intent in enumerate(ordered_intents):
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
                        status=PlanExecutionStatus.PENDING,
                        param_provenance=dict(intent.param_provenance),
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
                    status=PlanExecutionStatus.PENDING,
                    param_provenance=dict(intent.param_provenance),
                    idempotent=cap.idempotent,
                )
            )

        transactional_steps = [s for s in steps if s.capability_id not in _NON_TRANSACTIONAL_CAPS]
        has_history_or_reset = any(
            s.capability_id in ("cap.document.new", "cap.history.undo", "cap.history.redo", "cap.image.generate", "cap.image.edit", "cap.image.inpaint")
            for s in steps
        )
        use_tx = (len(transactional_steps) > 1) and (not has_history_or_reset)

        summary_en = " -> ".join(s.description_en for s in steps) if steps else "No action"
        summary_fa = " ← ".join(s.description_fa for s in steps) if steps else "بدون عملیات"
        resolved_domain = domain_mode.value if domain_mode else (
            ordered_intents[0].domain_mode if ordered_intents else AssistantDomainMode.CONTROL.value
        )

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
            status=PlanExecutionStatus.PENDING,
            domain_mode=resolved_domain,
        )

    @staticmethod
    def _order_intents(intents: List[RecognizedIntent]) -> List[RecognizedIntent]:
        """Ensure document creation precedes layer/filter ops if present in the same turn."""
        if len(intents) <= 1:
            return list(intents)
        doc_new = [i for i in intents if i.capability_id == "cap.document.new"]
        rest = [i for i in intents if i.capability_id != "cap.document.new"]
        return doc_new + rest

    @staticmethod
    def has_cycle(steps: List[PlanStep]) -> bool:
        """Detect cycles or invalid dependency references in ExecutionPlan DAG."""
        id_set = {s.step_id for s in steps}
        indegree: Dict[str, int] = {s.step_id: 0 for s in steps}
        adj: Dict[str, List[str]] = {s.step_id: [] for s in steps}
        for s in steps:
            for dep in s.depends_on:
                if dep not in id_set or dep == s.step_id:
                    return True
                adj[dep].append(s.step_id)
                indegree[s.step_id] += 1

        queue = [sid for sid, deg in indegree.items() if deg == 0]
        visited = 0
        while queue:
            cur = queue.pop(0)
            visited += 1
            for nxt in adj[cur]:
                indegree[nxt] -= 1
                if indegree[nxt] == 0:
                    queue.append(nxt)
        return visited != len(steps)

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
        if capability_id == "cap.image.generate":
            snippet = str(params.get("prompt", ""))[:40]
            ar = params.get("aspect_ratio", "1:1")
            return f"Generate preview ('{snippet}', {ar})", f"تولید پیش‌نمایش تصویر («{snippet}»، {ar})"
        if capability_id == "cap.image.edit":
            snippet = str(params.get("prompt", ""))[:40]
            return f"AI Edit preview ('{snippet}')", f"پیش‌نمایش ویرایش تصویر («{snippet}»)"
        if capability_id == "cap.image.inpaint":
            snippet = str(params.get("prompt", ""))[:40]
            return f"Inpaint selection preview ('{snippet}')", f"پیش‌نمایش بازسازی محدوده («{snippet}»)"
        if capability_id == "cap.image.import_generated":
            mode = params.get("target_mode", "new_layer")
            return f"Import generated image ({mode})", f"ورود تصویر تولیدشده ({mode})"
        return title_en, title_fa
