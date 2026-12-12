# parto/intent/verifier.py
"""
Parto Multi-Layer Intent System — Layer 9: Result Verification & Bilingual Response Formatter
Captures pre/post execution snapshots, verifies real document/canvas mutations,
and builds concise honest EN/FA outcomes. Never claims success unless verified.
Author: Ali Kamrani (MRThugh)
"""

from __future__ import annotations
from dataclasses import dataclass
from typing import Any, List, Optional

from .models import (
    ExecutionOutcome,
    ExecutionPlan,
    IntentStatus,
    StepExecutionResult,
)


@dataclass
class StateSnapshot:
    has_image: bool
    width: int
    height: int
    layer_count: int
    active_index: int
    active_name: Optional[str]
    undo_count: int
    redo_count: int
    zoom_factor: float


class ResultVerifier:
    """Layer 9 processor: inspects actual domain mutations and formats responses."""

    @staticmethod
    def capture_state(document: Any, canvas: Optional[Any] = None) -> StateSnapshot:
        has_img = bool(document is not None and getattr(document, "has_image", False))
        layers = list(getattr(document, "layers", [])) if has_img else []
        active = getattr(document, "active_layer", None) if has_img else None
        hist = getattr(document, "history", None) if document is not None else None
        return StateSnapshot(
            has_image=has_img,
            width=int(getattr(document, "width", 0)) if has_img else 0,
            height=int(getattr(document, "height", 0)) if has_img else 0,
            layer_count=len(layers),
            active_index=int(getattr(document, "active_layer_index", -1)) if has_img else -1,
            active_name=getattr(active, "name", None),
            undo_count=int(getattr(hist, "undo_count", 0)) if hist else 0,
            redo_count=int(getattr(hist, "redo_count", 0)) if hist else 0,
            zoom_factor=float(getattr(canvas, "zoom_factor", 1.0)) if canvas else 1.0,
        )

    def verify(
        self,
        plan: ExecutionPlan,
        step_results: List[StepExecutionResult],
        before: StateSnapshot,
        after: StateSnapshot,
        rolled_back: bool,
        error_en: Optional[str],
        error_fa: Optional[str],
        document: Any,
    ) -> ExecutionOutcome:
        history = getattr(document, "history", None) if document is not None else None
        can_undo = bool(getattr(history, "can_undo", False)) if history else False

        if rolled_back or error_en or not step_results or not all(r.success for r in step_results):
            status = IntentStatus.CANCELLED if (error_en and "cancel" in error_en.lower()) else IntentStatus.FAILED
            return ExecutionOutcome(
                status=status,
                plan=plan,
                step_results=step_results,
                verified=False,
                rolled_back=rolled_back,
                message_en=error_en or "Operation could not be completed.",
                message_fa=error_fa or "عملیات با خطا مواجه شد و تکمیل نگردید.",
                can_undo=can_undo,
            )

        # Verify expected domain state changes on single-step critical capabilities
        verified = True
        if len(plan.steps) == 1:
            cid = plan.steps[0].capability_id
            if cid == "cap.document.new" and not after.has_image:
                verified = False
            elif cid == "cap.layer.create" and after.layer_count <= before.layer_count:
                verified = False
            elif cid == "cap.layer.duplicate" and after.layer_count <= before.layer_count:
                verified = False
            elif cid == "cap.layer.delete" and after.layer_count >= before.layer_count:
                verified = False
            elif cid == "cap.layer.merge_down" and after.layer_count >= before.layer_count:
                verified = False

        if not verified:
            return ExecutionOutcome(
                status=IntentStatus.FAILED,
                plan=plan,
                step_results=step_results,
                verified=False,
                rolled_back=rolled_back,
                message_en="Post-execution verification detected no expected state change.",
                message_fa="بررسی پس از اجرا نشان داد تغییر مورد انتظار در سند اعمال نشده است.",
                can_undo=can_undo,
            )

        if len(step_results) == 1:
            msg_en = step_results[0].message_en
            msg_fa = step_results[0].message_fa
        else:
            msg_en = "Completed: " + " | ".join(r.message_en for r in step_results)
            msg_fa = "انجام شد: " + " | ".join(r.message_fa for r in step_results)

        return ExecutionOutcome(
            status=IntentStatus.COMPLETED,
            plan=plan,
            step_results=step_results,
            verified=True,
            rolled_back=False,
            message_en=msg_en,
            message_fa=msg_fa,
            can_undo=can_undo,
        )
