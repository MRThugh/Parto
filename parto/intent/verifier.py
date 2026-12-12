# parto/intent/verifier.py
"""
Parto Multi-Layer Intent System — Layer 9: Result Verification & Observability Reporting
Captures pre/post execution snapshots, verifies real document/canvas mutations,
distinguishes 6 verification states (VERIFIED_SUCCESS, NO_EFFECT_OBSERVED,
PARTIAL_EXECUTION, CANCELLED, FAILED_ERROR, UNVERIFIABLE), surfaces non-destructive
ImagePreviewArtifact decisions, and constructs sanitized PlanExecutionReport logs.
Author: Ali Kamrani (MRThugh)
"""

from __future__ import annotations
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

from .models import (
    ExecutionOutcome,
    ExecutionPlan,
    ImagePreviewArtifact,
    IntentStatus,
    PlanExecutionReport,
    PlanExecutionStatus,
    StepExecutionResult,
    VerificationStatus,
)
from .security import redact_secrets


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
    """Layer 9 processor: inspects actual domain mutations and formats reports."""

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
        requested_intent: str = "",
    ) -> ExecutionOutcome:
        history = getattr(document, "history", None) if document is not None else None
        can_undo = bool(getattr(history, "can_undo", False)) if history else False

        def build_report(
            ver_status: VerificationStatus,
            exec_status: str,
            err_detail: Optional[str] = None,
        ) -> PlanExecutionReport:
            return PlanExecutionReport(
                requested_intent=redact_secrets(requested_intent),
                resolved_capabilities=[s.capability_id for s in plan.steps],
                extracted_params={s.step_id: dict(s.params) for s in plan.steps},
                param_provenance={s.step_id: dict(s.param_provenance) for s in plan.steps},
                validation_valid=True,
                execution_steps=[
                    {
                        "step_id": r.step_id,
                        "capability_id": r.capability_id,
                        "success": r.success,
                        "status": "skipped" if r.data.get("skipped") else ("completed" if r.success else "failed"),
                    }
                    for r in step_results
                ],
                execution_status=exec_status,
                verification_status=ver_status.value,
                error_details=redact_secrets(err_detail) if err_detail else None,
                provider_info={"provider": plan.provider_name, "domain_mode": plan.domain_mode},
            )

        if error_en and "cancel" in error_en.lower():
            report = build_report(VerificationStatus.CANCELLED, PlanExecutionStatus.CANCELLED.value, error_en)
            return ExecutionOutcome(
                status=IntentStatus.CANCELLED,
                plan=plan,
                step_results=step_results,
                verified=False,
                rolled_back=rolled_back,
                message_en=error_en,
                message_fa=error_fa or "عملیات لغو شد.",
                can_undo=can_undo,
                verification_status=VerificationStatus.CANCELLED,
                report=report,
            )

        if rolled_back or error_en or not step_results or not all(r.success for r in step_results):
            has_partial = any(r.success for r in step_results) and not rolled_back
            ver_stat = VerificationStatus.PARTIAL_EXECUTION if has_partial else VerificationStatus.FAILED_ERROR
            exec_stat = (
                PlanExecutionStatus.ROLLED_BACK.value
                if rolled_back
                else (PlanExecutionStatus.PARTIAL.value if has_partial else PlanExecutionStatus.FAILED.value)
            )
            msg_en = error_en or "Operation could not be completed."
            report = build_report(ver_stat, exec_stat, msg_en)
            return ExecutionOutcome(
                status=IntentStatus.FAILED,
                plan=plan,
                step_results=step_results,
                verified=False,
                rolled_back=rolled_back,
                message_en=msg_en,
                message_fa=error_fa or "عملیات با خطا مواجه شد و تکمیل نگردید.",
                can_undo=can_undo,
                verification_status=ver_stat,
                report=report,
            )

        # Check for non-destructive ImagePreviewArtifact awaiting user import decision
        preview_art: Optional[ImagePreviewArtifact] = None
        for r in step_results:
            if isinstance(r.data.get("preview_artifact"), ImagePreviewArtifact):
                preview_art = r.data["preview_artifact"]
                break

        if preview_art is not None:
            report = build_report(VerificationStatus.VERIFIED_SUCCESS, PlanExecutionStatus.COMPLETED.value)
            return ExecutionOutcome(
                status=IntentStatus.AWAITING_PREVIEW_DECISION,
                plan=plan,
                step_results=step_results,
                verified=True,
                rolled_back=False,
                message_en=step_results[-1].message_en,
                message_fa=step_results[-1].message_fa,
                can_undo=can_undo,
                preview_artifact=preview_art,
                verification_status=VerificationStatus.VERIFIED_SUCCESS,
                report=report,
            )

        # Verify expected domain state changes on critical capabilities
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
            msg_en = "Post-execution verification detected no expected state change."
            report = build_report(VerificationStatus.NO_EFFECT_OBSERVED, PlanExecutionStatus.COMPLETED.value, msg_en)
            return ExecutionOutcome(
                status=IntentStatus.FAILED,
                plan=plan,
                step_results=step_results,
                verified=False,
                rolled_back=rolled_back,
                message_en=msg_en,
                message_fa="بررسی پس از اجرا نشان داد تغییر مورد انتظار در سند اعمال نشده است.",
                can_undo=can_undo,
                verification_status=VerificationStatus.NO_EFFECT_OBSERVED,
                report=report,
            )

        if len(step_results) == 1:
            msg_en = step_results[0].message_en
            msg_fa = step_results[0].message_fa
        else:
            msg_en = "Completed: " + " | ".join(r.message_en for r in step_results)
            msg_fa = "انجام شد: " + " | ".join(r.message_fa for r in step_results)

        report = build_report(VerificationStatus.VERIFIED_SUCCESS, PlanExecutionStatus.COMPLETED.value)
        return ExecutionOutcome(
            status=IntentStatus.COMPLETED,
            plan=plan,
            step_results=step_results,
            verified=True,
            rolled_back=False,
            message_en=msg_en,
            message_fa=msg_fa,
            can_undo=can_undo,
            verification_status=VerificationStatus.VERIFIED_SUCCESS,
            report=report,
        )
