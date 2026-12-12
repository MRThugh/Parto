# parto/intent/context.py
"""
Parto Multi-Layer Intent System — Layer 4: Context & Reference Resolution
Extracts live document/canvas/selection/brush context snapshots, resolves anaphoric,
positional, and plural references ("that layer", "top layer", "previous layer",
"all layers", "همون لایه", "لایه بالایی", "همه لایه‌ها", "شفافیتش", "اسمشو"),
detects ambiguous layer names, tracks parameter provenance, merges follow-up
clarification replies, and exports restricted non-sensitive metadata.
Author: Ali Kamrani (MRThugh)
"""

from __future__ import annotations
from typing import Any, Dict, List, Optional
from .models import (
    ConversationContext,
    ExecutionOutcome,
    IntentStatus,
    NormalizedInput,
    ParameterProvenance,
    RecognizedIntent,
)

# Capabilities that legitimately accept a target layer_index parameter
_LAYER_TARGETABLE_CAPS = frozenset({
    "cap.layer.delete",
    "cap.layer.duplicate",
    "cap.layer.rename",
    "cap.layer.select",
    "cap.layer.move_up",
    "cap.layer.move_down",
    "cap.layer.set_visibility",
    "cap.layer.set_opacity",
})

_PLURAL_LAYER_CAPS = frozenset({
    "cap.layer.set_visibility",
    "cap.layer.set_opacity",
})


class ContextManager:
    """Layer 4 processor: maintains multi-turn context and resolves references."""

    def __init__(self):
        self.last_referenced_layer_id: Optional[str] = None
        self.last_referenced_layer_name: Optional[str] = None
        self.previous_layer_id: Optional[str] = None
        self.previous_layer_name: Optional[str] = None
        self.last_capability_id: Optional[str] = None
        self.pending_clarification: Optional[RecognizedIntent] = None
        self.recent_layer_ids: List[str] = []
        self.last_prompt: Optional[str] = None
        self.last_style: Optional[str] = None
        self.last_aspect_ratio: Optional[str] = None
        self.last_generated_preview_id: Optional[str] = None
        self.last_params: Dict[str, Any] = {}

    def reset(self) -> None:
        self.last_referenced_layer_id = None
        self.last_referenced_layer_name = None
        self.previous_layer_id = None
        self.previous_layer_name = None
        self.last_capability_id = None
        self.pending_clarification = None
        self.recent_layer_ids.clear()
        self.last_prompt = None
        self.last_style = None
        self.last_aspect_ratio = None
        self.last_generated_preview_id = None
        self.last_params.clear()

    def export_state(self) -> Dict[str, Any]:
        """Serialize context state for multi-session switching and disk persistence."""
        from .persistence import serialize_recognized_intent

        return {
            "last_referenced_layer_id": self.last_referenced_layer_id,
            "last_referenced_layer_name": self.last_referenced_layer_name,
            "previous_layer_id": self.previous_layer_id,
            "previous_layer_name": self.previous_layer_name,
            "last_capability_id": self.last_capability_id,
            "pending_clarification": serialize_recognized_intent(self.pending_clarification),
            "recent_layer_ids": list(self.recent_layer_ids),
            "last_prompt": self.last_prompt,
            "last_style": self.last_style,
            "last_aspect_ratio": self.last_aspect_ratio,
            "last_generated_preview_id": self.last_generated_preview_id,
            "last_params": dict(self.last_params),
        }

    def restore_state(self, state: Dict[str, Any]) -> None:
        """Restore context state when switching between sessions or loading from disk."""
        from .persistence import deserialize_recognized_intent

        self.reset()
        if not state:
            return
        self.last_referenced_layer_id = state.get("last_referenced_layer_id")
        self.last_referenced_layer_name = state.get("last_referenced_layer_name")
        self.previous_layer_id = state.get("previous_layer_id")
        self.previous_layer_name = state.get("previous_layer_name")
        self.last_capability_id = state.get("last_capability_id")
        self.pending_clarification = deserialize_recognized_intent(state.get("pending_clarification"))
        self.recent_layer_ids = list(state.get("recent_layer_ids") or [])
        self.last_prompt = state.get("last_prompt")
        self.last_style = state.get("last_style")
        self.last_aspect_ratio = state.get("last_aspect_ratio")
        self.last_generated_preview_id = state.get("last_generated_preview_id")
        self.last_params = dict(state.get("last_params") or {})

    def build_context(
        self,
        document: Any,
        canvas: Optional[Any] = None,
        brush_tool: Optional[Any] = None,
    ) -> ConversationContext:
        has_doc = bool(document is not None and getattr(document, "has_image", False))
        layers = list(getattr(document, "layers", [])) if document is not None else []
        layer_names = [getattr(l, "name", f"Layer {i}") for i, l in enumerate(layers)]
        active_idx = int(getattr(document, "active_layer_index", -1)) if has_doc else -1
        active_layer = getattr(document, "active_layer", None) if has_doc else None

        history = getattr(document, "history", None) if document is not None else None
        can_undo = bool(getattr(history, "can_undo", False)) if history else False
        can_redo = bool(getattr(history, "can_redo", False)) if history else False

        brush_size: Optional[int] = None
        brush_opacity: Optional[float] = None
        if brush_tool is not None and hasattr(brush_tool, "settings"):
            brush_size = getattr(brush_tool.settings, "size", None)
            brush_opacity = getattr(brush_tool.settings, "opacity", None)

        zoom = float(getattr(canvas, "zoom_factor", 1.0)) if canvas is not None else 1.0

        # Detect live canvas selection / mask state safely without requiring GUI types
        sel_state = getattr(canvas, "selection_state", None) if canvas is not None else None
        if sel_state is None and canvas is not None:
            sel_obj = getattr(canvas, "selection", None)
            if sel_obj is not None:
                if hasattr(sel_obj, "has_selection"):
                    sel_state = "active" if sel_obj.has_selection() else None
                elif hasattr(sel_obj, "is_empty"):
                    sel_state = None if sel_obj.is_empty else "active"
        if sel_state is None and document is not None:
            sel_state = getattr(document, "selection_state", None)
        has_selection = bool(sel_state and str(sel_state).lower() not in ("none", "deselect", "empty"))

        # Ensure tracked layer IDs still exist in current document
        valid_ids = {getattr(l, "id", None) for l in layers}
        ref_id = self.last_referenced_layer_id
        ref_name = self.last_referenced_layer_name
        if ref_id is not None and ref_id not in valid_ids:
            ref_id = None
            ref_name = None

        prev_id = self.previous_layer_id
        prev_name = self.previous_layer_name
        if prev_id is not None and prev_id not in valid_ids:
            prev_id = None
            prev_name = None

        recent = [lid for lid in self.recent_layer_ids if lid in valid_ids]

        return ConversationContext(
            has_document=has_doc,
            width=int(getattr(document, "width", 0)) if has_doc else 0,
            height=int(getattr(document, "height", 0)) if has_doc else 0,
            layer_count=len(layers),
            active_layer_index=active_idx,
            active_layer_id=getattr(active_layer, "id", None) if active_layer else None,
            active_layer_name=getattr(active_layer, "name", None) if active_layer else None,
            layer_names=layer_names,
            can_undo=can_undo,
            can_redo=can_redo,
            last_referenced_layer_id=ref_id,
            last_referenced_layer_name=ref_name,
            previous_layer_id=prev_id,
            previous_layer_name=prev_name,
            last_capability_id=self.last_capability_id,
            brush_size=brush_size,
            brush_opacity=brush_opacity,
            zoom_factor=zoom,
            has_selection=has_selection,
            selection_state=sel_state,
            last_prompt=self.last_prompt,
            last_style=self.last_style,
            last_aspect_ratio=self.last_aspect_ratio,
            last_generated_preview_id=self.last_generated_preview_id,
            recent_layer_ids=recent,
            last_params=dict(self.last_params),
        )

    @staticmethod
    def export_restricted_snapshot(ctx: ConversationContext) -> Dict[str, Any]:
        """
        Return strictly non-sensitive editor metadata safe to pass to an optional
        external AI provider. Never includes pixel buffers, file paths, or secrets.
        """
        return {
            "has_document": ctx.has_document,
            "width": ctx.width,
            "height": ctx.height,
            "layer_count": ctx.layer_count,
            "active_layer_index": ctx.active_layer_index,
            "active_layer_name": ctx.active_layer_name,
            "layer_names": list(ctx.layer_names),
            "can_undo": ctx.can_undo,
            "can_redo": ctx.can_redo,
            "last_referenced_layer_name": ctx.last_referenced_layer_name,
            "previous_layer_name": ctx.previous_layer_name,
            "brush_size": ctx.brush_size,
            "brush_opacity": ctx.brush_opacity,
            "zoom_factor": round(ctx.zoom_factor, 3),
            "has_selection": ctx.has_selection,
            "last_capability_id": ctx.last_capability_id,
        }

    def merge_clarification_reply(
        self,
        norm: NormalizedInput,
        pending: RecognizedIntent,
    ) -> Optional[RecognizedIntent]:
        """Attempt to fill missing parameters on a pending clarification intent from free text."""
        cid = pending.capability_id
        txt = norm.normalized_text
        prov = dict(pending.param_provenance)

        # Ambiguous competing capabilities resolved by number or keyword
        if pending.alternatives and norm.numbers:
            choice_idx = int(norm.numbers[0]) - 1
            if 0 <= choice_idx < len(pending.alternatives):
                chosen_cid = pending.alternatives[choice_idx][0]
                return RecognizedIntent(
                    capability_id=chosen_cid,
                    params=dict(pending.params),
                    confidence=0.9,
                    source_clause=txt,
                    param_provenance=prov,
                )

        # Duplicate-layer ambiguity reply ("1" or "index 1")
        if (
            "Multiple layers" in (pending.clarification_en or "")
            or "کدام شماره لایه" in (pending.clarification_fa or "")
            or "Which layer" in (pending.clarification_en or "")
        ):
            if norm.numbers:
                params = dict(pending.params)
                params.pop("layer_name", None)
                params["layer_index"] = int(norm.numbers[0])
                prov["layer_index"] = ParameterProvenance.USER.value
                return RecognizedIntent(
                    cid,
                    params,
                    0.92,
                    txt,
                    anaphora_target=pending.anaphora_target,
                    anaphora_kind=pending.anaphora_kind,
                    param_provenance=prov,
                )

        if cid == "cap.layer.set_opacity":
            pct = None
            if norm.percentages:
                pct = norm.percentages[0]
            elif norm.numbers:
                val = norm.numbers[0]
                pct = val * 100.0 if 0.0 < val < 1.0 else val
            elif "نصف" in txt or "half" in txt:
                pct = 50.0
            if pct is not None:
                params = dict(pending.params)
                params["opacity_percent"] = pct
                prov["opacity_percent"] = ParameterProvenance.USER.value
                return RecognizedIntent(
                    cid,
                    params,
                    0.9,
                    txt,
                    anaphora_target=pending.anaphora_target,
                    anaphora_kind=pending.anaphora_kind,
                    param_provenance=prov,
                )

        elif cid == "cap.layer.rename":
            from .recognizer import IntentRecognizer

            extracted = IntentRecognizer._extract_quoted_or_after(
                txt,
                (
                    "rename this layer to", "rename that layer to", "rename layer to", "rename it to",
                    "change its name to", "change the name to", "change name to", "set its name to",
                    "set name to", "call it", "name it", "rename to",
                    "اسمش رو بذار", "اسمش رو بگذار", "نامش رو بذار", "نامش را بگذار",
                    "بذار", "بگذار", "به نام", "به اسم", "rename",
                ),
                raw_text=norm.raw_text,
            )
            candidate = (extracted or norm.raw_text).strip(" \"'«»")
            if candidate:
                params = dict(pending.params)
                params["new_name"] = candidate
                prov["new_name"] = ParameterProvenance.USER.value
                return RecognizedIntent(
                    cid,
                    params,
                    0.9,
                    txt,
                    anaphora_target=pending.anaphora_target,
                    anaphora_kind=pending.anaphora_kind,
                    param_provenance=prov,
                )

        elif cid == "cap.layer.select":
            if norm.numbers:
                prov["layer_index"] = ParameterProvenance.USER.value
                return RecognizedIntent(cid, {"layer_index": int(norm.numbers[0])}, 0.9, txt, param_provenance=prov)
            candidate = norm.raw_text.strip(" \"'«»")
            if candidate:
                prov["layer_name"] = ParameterProvenance.USER.value
                return RecognizedIntent(cid, {"layer_name": candidate}, 0.85, txt, param_provenance=prov)

        elif cid == "cap.transform.rotate":
            if "180" in txt:
                prov["direction"] = ParameterProvenance.USER.value
                return RecognizedIntent(cid, {"direction": "180"}, 0.95, txt, param_provenance=prov)
            if any(k in txt for k in ("ccw", "left", "counter", "چپ", "پادساعتگرد")):
                prov["direction"] = ParameterProvenance.USER.value
                return RecognizedIntent(cid, {"direction": "ccw"}, 0.95, txt, param_provenance=prov)
            if any(k in txt for k in ("cw", "right", "clockwise", "90", "راست", "ساعتگرد")):
                prov["direction"] = ParameterProvenance.USER.value
                return RecognizedIntent(cid, {"direction": "cw"}, 0.95, txt, param_provenance=prov)

        elif cid == "cap.transform.resize":
            if norm.dimensions:
                prov["width"] = ParameterProvenance.USER.value
                prov["height"] = ParameterProvenance.USER.value
                return RecognizedIntent(
                    cid,
                    {"width": norm.dimensions[0], "height": norm.dimensions[1]},
                    0.95,
                    txt,
                    param_provenance=prov,
                )
            if norm.percentages:
                prov["scale_percent"] = ParameterProvenance.USER.value
                return RecognizedIntent(cid, {"scale_percent": norm.percentages[0]}, 0.95, txt, param_provenance=prov)
            if len(norm.numbers) >= 2:
                prov["width"] = ParameterProvenance.USER.value
                prov["height"] = ParameterProvenance.USER.value
                return RecognizedIntent(
                    cid,
                    {"width": int(norm.numbers[0]), "height": int(norm.numbers[1])},
                    0.9,
                    txt,
                    param_provenance=prov,
                )

        elif cid == "cap.transform.crop":
            if len(norm.numbers) >= 4:
                x1, y1, x2, y2 = [int(v) for v in norm.numbers[:4]]
                for k in ("x1", "y1", "x2", "y2"):
                    prov[k] = ParameterProvenance.USER.value
                return RecognizedIntent(cid, {"x1": x1, "y1": y1, "x2": x2, "y2": y2}, 0.92, txt, param_provenance=prov)

        elif cid == "cap.filter.apply":
            from .knowledge_base import get_knowledge_base

            kb = get_knowledge_base()
            for fname, kws in kb.FILTER_KEYWORDS:
                if any(kw in txt for kw in kws) or txt.strip() == fname:
                    prov["filter_name"] = ParameterProvenance.USER.value
                    return RecognizedIntent(cid, {"filter_name": fname}, 0.92, txt, param_provenance=prov)

        elif cid in ("cap.image.generate", "cap.image.edit", "cap.image.inpaint"):
            prompt_text = (norm.preserved_prompt or norm.raw_text or "").strip()
            if prompt_text:
                params = dict(pending.params)
                params["prompt"] = prompt_text
                prov["prompt"] = ParameterProvenance.USER.value
                if norm.aspect_ratio:
                    params["aspect_ratio"] = norm.aspect_ratio
                    prov["aspect_ratio"] = ParameterProvenance.USER.value
                return RecognizedIntent(
                    cid,
                    params,
                    0.92,
                    txt,
                    param_provenance=prov,
                    domain_mode=pending.domain_mode,
                )

        return None

    def resolve_intents(
        self,
        intents: List[RecognizedIntent],
        ctx: ConversationContext,
        document: Any = None,
    ) -> List[RecognizedIntent]:
        """Resolve anaphora, positional/plural layer roles, named layer targets, and ambiguities."""
        resolved: List[RecognizedIntent] = []
        layers = list(getattr(document, "layers", [])) if document is not None else []
        simulated_new_layer = False

        for intent in intents:
            params = dict(intent.params)
            prov = dict(intent.param_provenance)
            for k in params:
                prov.setdefault(k, ParameterProvenance.USER.value)

            needs_clarification = intent.needs_clarification
            clar_en = intent.clarification_en
            clar_fa = intent.clarification_fa

            # 0. Plural anaphora expansion ("hide all layers" / "همه لایه‌ها رو مخفی کن")
            if (
                (intent.anaphora_kind == "all" or params.get("target_scope") == "all")
                and intent.capability_id in _PLURAL_LAYER_CAPS
                and "layer_index" not in params
                and "layer_name" not in params
                and layers
            ):
                for idx in range(len(layers)):
                    p_copy = dict(params)
                    p_copy["layer_index"] = idx
                    prov_copy = dict(prov)
                    prov_copy["layer_index"] = ParameterProvenance.CONTEXT.value
                    resolved.append(
                        RecognizedIntent(
                            capability_id=intent.capability_id,
                            params=p_copy,
                            confidence=intent.confidence,
                            source_clause=intent.source_clause,
                            anaphora_target=True,
                            anaphora_kind="all",
                            explanation_en=intent.explanation_en,
                            explanation_fa=intent.explanation_fa,
                            param_provenance=prov_copy,
                            domain_mode=intent.domain_mode,
                        )
                    )
                continue

            # 1. Resolve explicit layer_name -> layer_index (and check duplicate-name ambiguity)
            if "layer_name" in params and params["layer_name"] and layers:
                target_name = str(params["layer_name"]).strip().lower()
                matches = [
                    i for i, lay in enumerate(layers)
                    if getattr(lay, "name", "").strip().lower() == target_name
                ]
                if len(matches) > 1:
                    resolved.append(
                        RecognizedIntent(
                            capability_id=intent.capability_id,
                            params=params,
                            confidence=intent.confidence,
                            source_clause=intent.source_clause,
                            needs_clarification=True,
                            clarification_en=(
                                f"Multiple layers are named '{params['layer_name']}' (indices {matches}). "
                                "Which layer index should I use?"
                            ),
                            clarification_fa=(
                                f"چند لایه با نام «{params['layer_name']}» وجود دارد (شماره‌های {matches}). "
                                "کدام شماره لایه مدنظر است؟"
                            ),
                            param_provenance=prov,
                            domain_mode=intent.domain_mode,
                        )
                    )
                    continue
                if len(matches) == 1:
                    params["layer_index"] = matches[0]
                    prov["layer_index"] = ParameterProvenance.CONTEXT.value
                    if intent.capability_id not in ("cap.layer.delete", "cap.layer.select"):
                        params.pop("layer_name", None)
                elif intent.capability_id not in ("cap.layer.delete", "cap.layer.select"):
                    resolved.append(
                        RecognizedIntent(
                            capability_id=intent.capability_id,
                            params={k: v for k, v in params.items() if k != "layer_name"},
                            confidence=0.45,
                            source_clause=intent.source_clause,
                            needs_clarification=True,
                            clarification_en=f"Layer '{params['layer_name']}' was not found. Which layer index should I use?",
                            clarification_fa=f"لایه «{params['layer_name']}» پیدا نشد. شماره لایه مورد نظر را مشخص کنید.",
                            param_provenance=prov,
                            domain_mode=intent.domain_mode,
                        )
                    )
                    continue

            # 2. Resolve positional & anaphoric layer references ONLY on layer-targetable capabilities
            if (
                intent.capability_id in _LAYER_TARGETABLE_CAPS
                and "layer_index" not in params
                and "layer_name" not in params
                and not simulated_new_layer
                and layers
            ):
                kind = intent.anaphora_kind or ("last_referenced" if intent.anaphora_target else None)

                if kind == "top":
                    params["layer_index"] = len(layers) - 1
                    prov["layer_index"] = ParameterProvenance.CONTEXT.value
                elif kind == "bottom":
                    params["layer_index"] = 0
                    prov["layer_index"] = ParameterProvenance.CONTEXT.value
                elif kind == "previous":
                    target_idx: Optional[int] = None
                    for candidate_id in (ctx.previous_layer_id, ctx.last_referenced_layer_id):
                        if candidate_id and candidate_id != ctx.active_layer_id:
                            for i, lay in enumerate(layers):
                                if getattr(lay, "id", None) == candidate_id:
                                    target_idx = i
                                    break
                        if target_idx is not None:
                            break
                    if target_idx is None and ctx.active_layer_index > 0:
                        target_idx = ctx.active_layer_index - 1
                    if target_idx is not None:
                        params["layer_index"] = target_idx
                        prov["layer_index"] = ParameterProvenance.CONTEXT.value
                    elif len(layers) > 1:
                        needs_clarification = True
                        clar_en = "There is no previous layer in context. Which layer index or name should I use?"
                        clar_fa = "لایه قبلی مشخص نیست. شماره یا نام لایه مورد نظر را بنویسید."
                elif kind == "active":
                    if 0 <= ctx.active_layer_index < len(layers):
                        params["layer_index"] = ctx.active_layer_index
                        prov["layer_index"] = ParameterProvenance.CONTEXT.value
                elif kind == "last_referenced":
                    if ctx.last_referenced_layer_id:
                        for i, lay in enumerate(layers):
                            if getattr(lay, "id", None) == ctx.last_referenced_layer_id:
                                params["layer_index"] = i
                                prov["layer_index"] = ParameterProvenance.CONTEXT.value
                                break
                    elif len(layers) == 1:
                        params["layer_index"] = 0
                        prov["layer_index"] = ParameterProvenance.CONTEXT.value
                    elif any(
                        cue in (intent.source_clause or "")
                        for cue in ("that layer", "همون لایه", "همان لایه", "اون لایه")
                    ) and len(layers) > 1:
                        needs_clarification = True
                        clar_en = "Which layer do you mean by 'that layer'? Please specify its name or index."
                        clar_fa = "منظورتان کدام لایه است؟ لطفاً نام یا شماره لایه را مشخص کنید."

            # 3. Context continuity for iterative image editing/generation ("change style to watercolor" / "again")
            if intent.capability_id == "cap.image.generate":
                if not params.get("prompt") and ctx.last_prompt and any(
                    cue in (intent.source_clause or "")
                    for cue in ("same", "again", "retry", "similar", "دوباره", "مشابه", "همون", "همان")
                ):
                    params["prompt"] = ctx.last_prompt
                    prov["prompt"] = ParameterProvenance.CONTEXT.value
                    needs_clarification = False

            if intent.capability_id in ("cap.image.create", "cap.layer.create", "cap.layer.duplicate"):
                if intent.capability_id in ("cap.layer.create", "cap.layer.duplicate"):
                    simulated_new_layer = True

            resolved.append(
                RecognizedIntent(
                    capability_id=intent.capability_id,
                    params=params,
                    confidence=intent.confidence,
                    source_clause=intent.source_clause,
                    needs_clarification=needs_clarification,
                    clarification_en=clar_en,
                    clarification_fa=clar_fa,
                    anaphora_target=intent.anaphora_target,
                    anaphora_kind=intent.anaphora_kind,
                    explanation_en=intent.explanation_en,
                    explanation_fa=intent.explanation_fa,
                    is_unsupported=intent.is_unsupported,
                    param_provenance=prov,
                    alternatives=list(intent.alternatives),
                    domain_mode=intent.domain_mode,
                )
            )
        return resolved

    def record_outcome(self, outcome: ExecutionOutcome, document: Any) -> None:
        if outcome.preview_artifact is not None:
            art = outcome.preview_artifact
            self.last_generated_preview_id = art.preview_id
            if art.prompt:
                self.last_prompt = art.prompt
            if art.style:
                self.last_style = art.style
            if art.aspect_ratio:
                self.last_aspect_ratio = art.aspect_ratio

        if outcome.status not in (IntentStatus.COMPLETED, IntentStatus.AWAITING_PREVIEW_DECISION):
            return

        if outcome.plan and outcome.plan.steps:
            last_step = outcome.plan.steps[-1]
            self.last_capability_id = last_step.capability_id
            self.last_params = dict(last_step.params)
            if last_step.params.get("prompt"):
                self.last_prompt = str(last_step.params["prompt"])
            if last_step.params.get("style"):
                self.last_style = str(last_step.params["style"])
            if last_step.params.get("aspect_ratio"):
                self.last_aspect_ratio = str(last_step.params["aspect_ratio"])

        if document is None:
            return

        layers = list(getattr(document, "layers", []))
        target_layer = getattr(document, "active_layer", None)

        if outcome.plan and outcome.plan.steps:
            last_step = outcome.plan.steps[-1]
            idx = last_step.params.get("layer_index")
            if isinstance(idx, int) and 0 <= idx < len(layers) and last_step.capability_id != "cap.layer.delete":
                target_layer = layers[idx]

        if target_layer is not None:
            new_id = getattr(target_layer, "id", None)
            new_name = getattr(target_layer, "name", None)
            if self.last_referenced_layer_id and self.last_referenced_layer_id != new_id:
                self.previous_layer_id = self.last_referenced_layer_id
                self.previous_layer_name = self.last_referenced_layer_name
            self.last_referenced_layer_id = new_id
            self.last_referenced_layer_name = new_name
            if new_id:
                self.recent_layer_ids = [new_id] + [x for x in self.recent_layer_ids if x != new_id]
                self.recent_layer_ids = self.recent_layer_ids[:10]
