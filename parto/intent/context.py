# parto/intent/context.py
"""
Parto Multi-Layer Intent System — Layer 4: Context & Reference Resolution
Extracts live document/canvas/brush context snapshots, resolves anaphoric references
("that layer", "همون لایه", "شفافیتش"), detects ambiguous layer names, and merges
follow-up clarification replies without exposing raw image data or filesystem paths.
Author: Ali Kamrani (MRThugh)
"""

from __future__ import annotations
from typing import Any, Dict, List, Optional
from .models import (
    ConversationContext,
    ExecutionOutcome,
    IntentStatus,
    NormalizedInput,
    RecognizedIntent,
)


class ContextManager:
    """Layer 4 processor: maintains multi-turn context and resolves references."""

    def __init__(self):
        self.last_referenced_layer_id: Optional[str] = None
        self.last_referenced_layer_name: Optional[str] = None
        self.last_capability_id: Optional[str] = None
        self.pending_clarification: Optional[RecognizedIntent] = None

    def reset(self) -> None:
        self.last_referenced_layer_id = None
        self.last_referenced_layer_name = None
        self.last_capability_id = None
        self.pending_clarification = None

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

        # Ensure last_referenced_layer_id is still valid in current document
        ref_id = self.last_referenced_layer_id
        ref_name = self.last_referenced_layer_name
        if ref_id is not None and not any(getattr(l, "id", None) == ref_id for l in layers):
            ref_id = None
            ref_name = None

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
            last_capability_id=self.last_capability_id,
            brush_size=brush_size,
            brush_opacity=brush_opacity,
            zoom_factor=zoom,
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
            "brush_size": ctx.brush_size,
            "brush_opacity": ctx.brush_opacity,
            "zoom_factor": round(ctx.zoom_factor, 3),
        }

    def merge_clarification_reply(
        self,
        norm: NormalizedInput,
        pending: RecognizedIntent,
    ) -> Optional[RecognizedIntent]:
        """Attempt to fill missing parameters on a pending clarification intent."""
        cid = pending.capability_id
        txt = norm.normalized_text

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
                return RecognizedIntent(cid, params, 0.9, txt, anaphora_target=pending.anaphora_target)

        elif cid == "cap.layer.rename":
            candidate = norm.raw_text.strip(" \"'«»")
            if candidate:
                params = dict(pending.params)
                params["new_name"] = candidate
                return RecognizedIntent(cid, params, 0.9, txt, anaphora_target=pending.anaphora_target)

        elif cid == "cap.layer.select":
            if norm.numbers:
                return RecognizedIntent(cid, {"layer_index": int(norm.numbers[0])}, 0.9, txt)
            candidate = norm.raw_text.strip(" \"'«»")
            if candidate:
                return RecognizedIntent(cid, {"layer_name": candidate}, 0.85, txt)

        elif cid == "cap.transform.rotate":
            if "180" in txt:
                return RecognizedIntent(cid, {"direction": "180"}, 0.95, txt)
            if any(k in txt for k in ("ccw", "left", "counter", "چپ", "پادساعتگرد")):
                return RecognizedIntent(cid, {"direction": "ccw"}, 0.95, txt)
            if any(k in txt for k in ("cw", "right", "clockwise", "90", "راست", "ساعتگرد")):
                return RecognizedIntent(cid, {"direction": "cw"}, 0.95, txt)

        elif cid == "cap.transform.resize":
            if norm.dimensions:
                return RecognizedIntent(
                    cid, {"width": norm.dimensions[0], "height": norm.dimensions[1]}, 0.95, txt
                )
            if norm.percentages:
                return RecognizedIntent(cid, {"scale_percent": norm.percentages[0]}, 0.95, txt)
            if len(norm.numbers) >= 2:
                return RecognizedIntent(
                    cid, {"width": int(norm.numbers[0]), "height": int(norm.numbers[1])}, 0.9, txt
                )

        elif cid == "cap.transform.crop":
            if len(norm.numbers) >= 4:
                x1, y1, x2, y2 = [int(v) for v in norm.numbers[:4]]
                return RecognizedIntent(cid, {"x1": x1, "y1": y1, "x2": x2, "y2": y2}, 0.92, txt)

        return None

    def resolve_intents(
        self,
        intents: List[RecognizedIntent],
        ctx: ConversationContext,
        document: Any = None,
    ) -> List[RecognizedIntent]:
        """Resolve anaphora, named layer targets, and detect layer-name ambiguities."""
        resolved: List[RecognizedIntent] = []
        layers = list(getattr(document, "layers", [])) if document is not None else []
        simulated_new_layer = False

        for intent in intents:
            params = dict(intent.params)

            # 1. Resolve explicit layer_name -> layer_index (and check ambiguity)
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
                        )
                    )
                    continue
                if len(matches) == 1:
                    params["layer_index"] = matches[0]

            # 2. Resolve anaphora ("that layer", "همون لایه", "شفافیتش")
            if (
                intent.anaphora_target
                and "layer_index" not in params
                and not simulated_new_layer
                and ctx.last_referenced_layer_id
                and layers
            ):
                for i, lay in enumerate(layers):
                    if getattr(lay, "id", None) == ctx.last_referenced_layer_id:
                        params["layer_index"] = i
                        break

            # Track if a prior step in this multi-step chain creates/duplicates a layer
            if intent.capability_id in ("cap.layer.create", "cap.layer.duplicate"):
                simulated_new_layer = True

            resolved.append(
                RecognizedIntent(
                    capability_id=intent.capability_id,
                    params=params,
                    confidence=intent.confidence,
                    source_clause=intent.source_clause,
                    needs_clarification=intent.needs_clarification,
                    clarification_en=intent.clarification_en,
                    clarification_fa=intent.clarification_fa,
                    anaphora_target=intent.anaphora_target,
                )
            )
        return resolved

    def record_outcome(self, outcome: ExecutionOutcome, document: Any) -> None:
        if outcome.status != IntentStatus.COMPLETED or document is None:
            return
        if outcome.plan and outcome.plan.steps:
            self.last_capability_id = outcome.plan.steps[-1].capability_id
        active = getattr(document, "active_layer", None)
        if active is not None:
            self.last_referenced_layer_id = getattr(active, "id", None)
            self.last_referenced_layer_name = getattr(active, "name", None)
