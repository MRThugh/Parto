# parto/intent/planner.py
"""
Parto Multi-Layer Intent System — Layer 6: Action Planning & Multi-Step DAG Orchestration
Transforms recognized intents into an ordered ExecutionPlan with semantic DAG
dependencies, Kahn topological sorting & cycle protection, parameter provenance,
atomic transaction flags, confirmation gates, and typed execution metadata.
Author: Ali Kamrani (MRThugh)
"""

from __future__ import annotations
import heapq
from typing import Any, Dict, List, Optional, Set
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

_LAYER_CONTENT_OPS = frozenset({
    "cap.layer.rename",
    "cap.layer.set_opacity",
    "cap.layer.set_visibility",
    "cap.filter.apply",
    "cap.adjust.color",
    "cap.image.remove_background",
    "cap.image.edit",
    "cap.image.inpaint",
})

_STACK_REORDER_OPS = frozenset({
    "cap.layer.delete",
    "cap.layer.move_up",
    "cap.layer.move_down",
    "cap.layer.merge_down",
})

_READ_ONLY_CAPS = frozenset({
    "cap.document.info",
    "cap.view.zoom",
})


class ActionPlanner:
    """Layer 6 processor: generates structured semantic DAG ExecutionPlan instances."""

    def __init__(self, registry: Optional[CapabilityRegistry] = None):
        self.registry = registry or get_capability_registry()

    def build_plan(
        self,
        intents: List[RecognizedIntent],
        context: ConversationContext,
        language: LanguageCode = LanguageCode.EN,
        provider_name: str = "native",
        domain_mode: Optional[AssistantDomainMode] = None,
        original_request: str = "",
        idempotency_key: str = "",
    ) -> ExecutionPlan:
        plan_id = uuid.uuid4().hex[:10]
        ordered_intents = self._order_intents(intents[:MAX_PLAN_STEPS])
        steps: List[PlanStep] = []
        requires_conf = False
        reasons: List[str] = []
        all_preconditions: List[str] = []
        seen_pre: Set[str] = set()
        all_permissions: List[str] = []
        seen_perm: Set[str] = set()

        # Semantic dependency tracking state
        doc_root_step_id: Optional[str] = None
        active_layer_origin_step_id: Optional[str] = None
        last_layer_stack_mutation_id: Optional[str] = None
        last_stack_reorder_step_id: Optional[str] = None
        last_select_step_id: Optional[str] = None
        last_selection_step_id: Optional[str] = None
        last_image_gen_step_id: Optional[str] = None
        last_transform_step_id: Optional[str] = None
        last_brush_step_id: Optional[str] = None
        named_layer_step: Dict[str, str] = {}
        active_layer_mutations: List[str] = []
        mutating_step_ids: List[str] = []

        def _add_dep(deps_list: List[str], dep_id: Optional[str]) -> None:
            if dep_id and dep_id not in deps_list:
                deps_list.append(dep_id)

        for idx, intent in enumerate(ordered_intents):
            cap = self.registry.get(intent.capability_id)
            step_id = f"{plan_id}_s{idx + 1}"
            deps: List[str] = []
            cid = intent.capability_id
            params = dict(intent.params)

            if cap is None:
                # Unknown capability stays isolated unless document root is explicitly created in same plan
                _add_dep(deps, doc_root_step_id)
                steps.append(
                    PlanStep(
                        step_id=step_id,
                        capability_id=cid,
                        params=params,
                        description_en=f"Unknown capability: {cid}",
                        description_fa=f"عملیات ناشناخته: {cid}",
                        depends_on=deps,
                        requires_confirmation=False,
                        status=PlanExecutionStatus.PENDING,
                        param_provenance=dict(intent.param_provenance),
                    )
                )
                continue

            for pre in cap.preconditions:
                if pre not in seen_pre:
                    seen_pre.add(pre)
                    all_preconditions.append(pre)
            for perm in cap.permission_requirements:
                if perm not in seen_perm:
                    seen_perm.add(perm)
                    all_permissions.append(perm)

            # Compute true semantic DAG dependencies instead of blind linear chaining
            if cid == "cap.document.new":
                doc_root_step_id = step_id
                active_layer_origin_step_id = None
                last_layer_stack_mutation_id = None
                last_stack_reorder_step_id = None
                last_select_step_id = None
                last_selection_step_id = None
                last_transform_step_id = None
                active_layer_mutations.clear()
            else:
                if cap.requires_document:
                    _add_dep(deps, doc_root_step_id)

                if cid in ("cap.layer.create", "cap.layer.duplicate"):
                    _add_dep(deps, last_layer_stack_mutation_id)
                    if cid == "cap.layer.duplicate" and params.get("layer_name"):
                        _add_dep(deps, named_layer_step.get(str(params["layer_name"]).strip().lower()))
                    active_layer_origin_step_id = step_id
                    last_layer_stack_mutation_id = step_id
                    active_layer_mutations = []
                    if params.get("name"):
                        named_layer_step[str(params["name"]).strip().lower()] = step_id

                elif cid in _LAYER_CONTENT_OPS:
                    explicit_name = str(params.get("layer_name") or "").strip().lower()
                    has_explicit_index = params.get("layer_index") is not None
                    if explicit_name and explicit_name in named_layer_step:
                        _add_dep(deps, named_layer_step[explicit_name])
                    elif not has_explicit_index and not explicit_name:
                        # Targets active / newly created layer -> depends on its origin or select step,
                        # NOT on sibling content ops (rename/opacity/adjust remain concurrent DAG branches)
                        if last_select_step_id is not None:
                            _add_dep(deps, last_select_step_id)
                        elif active_layer_origin_step_id is not None:
                            _add_dep(deps, active_layer_origin_step_id)
                            active_layer_mutations.append(step_id)
                    elif has_explicit_index:
                        _add_dep(deps, last_stack_reorder_step_id)

                    if cid == "cap.layer.rename" and params.get("new_name"):
                        named_layer_step[str(params["new_name"]).strip().lower()] = step_id
                    if cid == "cap.image.inpaint":
                        _add_dep(deps, last_selection_step_id)
                        _add_dep(deps, last_transform_step_id)
                        last_image_gen_step_id = step_id
                    elif cid == "cap.image.edit":
                        _add_dep(deps, last_transform_step_id)
                        last_image_gen_step_id = step_id

                elif cid == "cap.layer.select":
                    explicit_name = str(params.get("layer_name") or "").strip().lower()
                    if explicit_name and explicit_name in named_layer_step:
                        _add_dep(deps, named_layer_step[explicit_name])
                    else:
                        _add_dep(deps, last_layer_stack_mutation_id)
                    last_select_step_id = step_id
                    active_layer_origin_step_id = None
                    active_layer_mutations = []

                elif cid in _STACK_REORDER_OPS:
                    explicit_name = str(params.get("layer_name") or "").strip().lower()
                    if explicit_name and explicit_name in named_layer_step:
                        _add_dep(deps, named_layer_step[explicit_name])
                    else:
                        _add_dep(deps, last_select_step_id or active_layer_origin_step_id)
                        for m_id in active_layer_mutations:
                            _add_dep(deps, m_id)
                    _add_dep(deps, last_layer_stack_mutation_id)
                    last_stack_reorder_step_id = step_id
                    last_layer_stack_mutation_id = step_id
                    active_layer_mutations = []

                elif cid.startswith("cap.transform."):
                    _add_dep(deps, last_transform_step_id)
                    _add_dep(deps, last_layer_stack_mutation_id)
                    last_transform_step_id = step_id

                elif cid == "cap.selection.modify":
                    last_selection_step_id = step_id

                elif cid == "cap.image.generate":
                    if params.get("target_mode") != "new_document":
                        _add_dep(deps, doc_root_step_id)
                    last_image_gen_step_id = step_id

                elif cid == "cap.image.import_generated":
                    _add_dep(deps, last_image_gen_step_id)
                    if params.get("target_mode") != "new_document":
                        _add_dep(deps, doc_root_step_id)
                        _add_dep(deps, last_layer_stack_mutation_id)
                        active_layer_origin_step_id = step_id
                        last_layer_stack_mutation_id = step_id
                        active_layer_mutations = []

                elif cid == "cap.brush.configure":
                    _add_dep(deps, last_brush_step_id)
                    last_brush_step_id = step_id

                elif cid in ("cap.history.undo", "cap.history.redo"):
                    for mid in mutating_step_ids:
                        _add_dep(deps, mid)

            if cid not in _READ_ONLY_CAPS:
                mutating_step_ids.append(step_id)

            desc_en, desc_fa = self._describe_step(cap.capability_id, cap.title_en, cap.title_fa, params)
            step_conf = bool(cap.requires_confirmation or cap.is_destructive)
            if step_conf:
                requires_conf = True
                reasons.append(desc_en)

            steps.append(
                PlanStep(
                    step_id=step_id,
                    capability_id=cap.capability_id,
                    params=params,
                    description_en=desc_en,
                    description_fa=desc_fa,
                    depends_on=deps,
                    requires_confirmation=step_conf,
                    status=PlanExecutionStatus.PENDING,
                    param_provenance=dict(intent.param_provenance),
                    idempotent=cap.idempotent,
                )
            )

        # Ensure steps are stored in guaranteed valid topological order
        steps = self.topological_sort(steps)

        transactional_steps = [s for s in steps if s.capability_id not in _NON_TRANSACTIONAL_CAPS]
        has_history_or_reset = any(
            s.capability_id in (
                "cap.document.new",
                "cap.history.undo",
                "cap.history.redo",
                "cap.image.generate",
                "cap.image.edit",
                "cap.image.inpaint",
            )
            for s in steps
        )
        use_tx = (len(transactional_steps) > 1) and (not has_history_or_reset)
        rollback_strategy = "transaction" if use_tx else "none"

        if any(s.capability_id in ("cap.image.generate", "cap.image.edit", "cap.image.inpaint") for s in steps):
            verification_strategy = "preview_artifact"
        elif steps and all(s.capability_id in _READ_ONLY_CAPS for s in steps):
            verification_strategy = "read_only"
        else:
            verification_strategy = "state_diff"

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
            original_request=original_request,
            resolved_intents=list(ordered_intents),
            preconditions=all_preconditions,
            permission_requirements=all_permissions,
            rollback_strategy=rollback_strategy,
            verification_strategy=verification_strategy,
            idempotency_key=idempotency_key,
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
    def topological_sort(steps: List[PlanStep]) -> List[PlanStep]:
        """
        Deterministically sort PlanStep DAG using Kahn's algorithm preserving
        declaration order for parallel branches. Raises ValueError on cycles,
        duplicate step_ids, self-dependencies, or unknown dependency references.
        """
        if not steps:
            return []
        step_by_id: Dict[str, PlanStep] = {}
        order_idx: Dict[str, int] = {}
        for idx, step in enumerate(steps):
            if not step.step_id or step.step_id in step_by_id:
                raise ValueError(f"Duplicate or empty step_id in execution plan: {step.step_id!r}")
            step_by_id[step.step_id] = step
            order_idx[step.step_id] = idx

        indegree: Dict[str, int] = {s.step_id: 0 for s in steps}
        adj: Dict[str, List[str]] = {s.step_id: [] for s in steps}
        for s in steps:
            seen_deps: Set[str] = set()
            for dep in s.depends_on:
                if dep == s.step_id:
                    raise ValueError(f"Step '{s.step_id}' cannot depend on itself.")
                if dep not in step_by_id:
                    raise ValueError(f"Step '{s.step_id}' depends on unknown step '{dep}'.")
                if dep in seen_deps:
                    continue
                seen_deps.add(dep)
                adj[dep].append(s.step_id)
                indegree[s.step_id] += 1

        heap: List[tuple[int, str]] = [
            (order_idx[sid], sid) for sid, deg in indegree.items() if deg == 0
        ]
        heapq.heapify(heap)

        ordered: List[PlanStep] = []
        while heap:
            _, cur_id = heapq.heappop(heap)
            ordered.append(step_by_id[cur_id])
            for nxt in adj[cur_id]:
                indegree[nxt] -= 1
                if indegree[nxt] == 0:
                    heapq.heappush(heap, (order_idx[nxt], nxt))

        if len(ordered) != len(steps):
            raise ValueError("Execution plan dependency graph contains a cycle.")
        return ordered

    @classmethod
    def has_cycle(cls, steps: List[PlanStep]) -> bool:
        """Detect cycles or invalid dependency references in ExecutionPlan DAG."""
        try:
            cls.topological_sort(steps)
            return False
        except ValueError:
            return True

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
