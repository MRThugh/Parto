# parto/intent/conversation.py
"""
Parto Multi-Layer Intent System — Layer 1: Conversation Manager & Orchestrator
Coordinates all 9 layers cleanly, manages turn history, confirmation gates,
clarification state, cooperative cancellation, and strict separation between
off-thread intent recognition/AI calls and Qt main-thread domain execution.
Author: Ali Kamrani (MRThugh)
"""

from __future__ import annotations
from dataclasses import dataclass
import threading
from typing import Any, List, Optional

from .models import (
    AgentPermissions,
    ConversationContext,
    ExecutionOutcome,
    ExecutionPlan,
    IntentMessage,
    IntentStatus,
    LanguageCode,
    NormalizedInput,
    RecognizedIntent,
)
from .normalization import InputNormalizer
from .registry import CapabilityRegistry, get_capability_registry
from .recognizer import IntentRecognizer
from .context import ContextManager
from .planner import ActionPlanner
from .validator import PermissionValidator
from .executor import ExecutionAdapter
from .verifier import ResultVerifier


@dataclass
class PreparedTurn:
    """Output of pure Layer 2-4 (+ optional external AI) processing safe for worker threads."""
    raw_text: str
    normalized: NormalizedInput
    intents: List[RecognizedIntent]
    provider_name: str = "native"
    provider_error_en: Optional[str] = None
    provider_error_fa: Optional[str] = None
    clarification_en: Optional[str] = None
    clarification_fa: Optional[str] = None
    unsupported_en: Optional[str] = None
    unsupported_fa: Optional[str] = None
    cancelled: bool = False


class ConversationManager:
    """Layer 1 processor: stateful coordinator for multi-turn bilingual intent sessions."""

    def __init__(
        self,
        registry: Optional[CapabilityRegistry] = None,
        permissions: Optional[AgentPermissions] = None,
        provider: Optional[Any] = None,
    ):
        self.registry = registry or get_capability_registry()
        self.permissions = permissions or AgentPermissions()
        self.provider = provider  # Optional IntentProvider (Native by default if None)

        self.normalizer = InputNormalizer()
        self.recognizer = IntentRecognizer()
        self.context_manager = ContextManager()
        self.planner = ActionPlanner(self.registry)
        self.validator = PermissionValidator(self.registry)
        self.executor = ExecutionAdapter()
        self.verifier = ResultVerifier()

        self.messages: List[IntentMessage] = []
        self.pending_plan: Optional[ExecutionPlan] = None
        self._cancel_event = threading.Event()

    def set_provider(self, provider: Optional[Any]) -> None:
        self.provider = provider

    def set_permissions(self, permissions: AgentPermissions) -> None:
        self.permissions = permissions

    def request_cancel(self) -> None:
        self._cancel_event.set()

    def clear_cancel(self) -> None:
        self._cancel_event.clear()

    def clear_history(self) -> None:
        self.messages.clear()
        self.pending_plan = None
        self.context_manager.reset()
        self._cancel_event.clear()

    def prepare_turn(
        self,
        raw_text: str,
        context: ConversationContext,
        cancel_event: Optional[threading.Event] = None,
    ) -> PreparedTurn:
        """
        Thread-safe Phase 1 (Layers 2-3 + optional AI call).
        Touches NO Qt widgets or Document state; safe to execute in background thread.
        """
        ce = cancel_event or self._cancel_event
        norm = self.normalizer.normalize(raw_text)
        if ce.is_set():
            return PreparedTurn(raw_text, norm, [], cancelled=True)

        # Check pending clarification reply before running fresh recognition
        if self.context_manager.pending_clarification is not None:
            merged = self.context_manager.merge_clarification_reply(
                norm, self.context_manager.pending_clarification
            )
            if merged is not None:
                return PreparedTurn(raw_text, norm, [merged], provider_name="native")

        # Delegate to configured provider if present
        if self.provider is not None:
            restricted_ctx = self.context_manager.export_restricted_snapshot(context)
            resp = self.provider.recognize(
                norm=norm,
                context_snapshot=restricted_ctx,
                registry=self.registry,
                cancel_event=ce,
            )
            if ce.is_set() or getattr(resp, "cancelled", False):
                return PreparedTurn(raw_text, norm, [], provider_name=getattr(resp, "provider_name", "ai"), cancelled=True)
            intents = list(getattr(resp, "intents", []))
            pname = getattr(resp, "provider_name", "ai")
            err_en = getattr(resp, "error_en", None)
            err_fa = getattr(resp, "error_fa", None)
            clar_en = getattr(resp, "clarification_en", None)
            clar_fa = getattr(resp, "clarification_fa", None)
        else:
            intents = self.recognizer.recognize(norm)
            pname = "native"
            err_en = None
            err_fa = None
            clar_en = None
            clar_fa = None

        if not intents and not err_en and not clar_en:
            unsupported = self.recognizer.detect_unsupported(norm)
            if unsupported is not None:
                return PreparedTurn(
                    raw_text=raw_text,
                    normalized=norm,
                    intents=[],
                    provider_name=pname,
                    unsupported_en=unsupported[0],
                    unsupported_fa=unsupported[1],
                )
            if self.recognizer.is_vague_request(norm):
                return PreparedTurn(
                    raw_text=raw_text,
                    normalized=norm,
                    intents=[],
                    provider_name=pname,
                    clarification_en=(
                        "What change would you like me to make? For example: add a layer, adjust brightness, "
                        "apply grayscale, resize, rotate, or undo."
                    ),
                    clarification_fa=(
                        "چه تغییری روی تصویر انجام دهم؟ مثلاً: ساخت لایه جدید، افزایش نور، "
                        "سیاه و سفید کردن، تغییر اندازه، چرخش، یا واگرد."
                    ),
                )

        return PreparedTurn(
            raw_text=raw_text,
            normalized=norm,
            intents=intents,
            provider_name=pname,
            provider_error_en=err_en,
            provider_error_fa=err_fa,
            clarification_en=clar_en,
            clarification_fa=clar_fa,
        )

    def finalize_turn(
        self,
        prepared: PreparedTurn,
        document: Any,
        canvas: Optional[Any] = None,
        brush_tool: Optional[Any] = None,
        auto_confirm: bool = False,
        cancel_event: Optional[threading.Event] = None,
    ) -> ExecutionOutcome:
        """
        Main-thread Phase 2 (Layers 4, 6, 7, 8, 9).
        Mutates Document/History/Canvas strictly on the owning thread.
        """
        self.messages.append(IntentMessage(role="user", text=prepared.raw_text))

        if prepared.cancelled or (cancel_event is not None and cancel_event.is_set()):
            self.context_manager.pending_clarification = None
            outcome = ExecutionOutcome(
                status=IntentStatus.CANCELLED,
                message_en="Request cancelled.",
                message_fa="درخواست لغو شد.",
            )
            self._append_assistant_outcome(outcome, prepared.normalized.language)
            return outcome

        if prepared.provider_error_en:
            outcome = ExecutionOutcome(
                status=IntentStatus.FAILED,
                message_en=prepared.provider_error_en,
                message_fa=prepared.provider_error_fa or prepared.provider_error_en,
            )
            self._append_assistant_outcome(outcome, prepared.normalized.language)
            return outcome

        if prepared.unsupported_en:
            self.context_manager.pending_clarification = None
            outcome = ExecutionOutcome(
                status=IntentStatus.FAILED,
                message_en=prepared.unsupported_en,
                message_fa=prepared.unsupported_fa or prepared.unsupported_en,
            )
            self._append_assistant_outcome(outcome, prepared.normalized.language)
            return outcome

        if prepared.clarification_en and not prepared.intents:
            outcome = ExecutionOutcome(
                status=IntentStatus.NEEDS_CLARIFICATION,
                clarification_en=prepared.clarification_en,
                clarification_fa=prepared.clarification_fa or prepared.clarification_en,
                message_en=prepared.clarification_en,
                message_fa=prepared.clarification_fa or prepared.clarification_en,
            )
            self._append_assistant_outcome(outcome, prepared.normalized.language)
            return outcome

        if not prepared.intents:
            self.context_manager.pending_clarification = None
            outcome = ExecutionOutcome(
                status=IntentStatus.FAILED,
                message_en=(
                    "I couldn't recognize a supported Parto command from that phrasing. "
                    "Try e.g. 'add a new layer', 'make the image brighter', 'black and white', 'opacity 50%', or 'undo'."
                ),
                message_fa=(
                    "این عبارت به دستور مشخصی در پارتو نگاشت نشد. "
                    "نمونه‌ها: «یه لایه جدید بساز»، «یکم روشن‌ترش کن»، «سیاه و سفید کن»، «شفافیت ۵۰ درصد»، «برگردون»."
                ),
            )
            self._append_assistant_outcome(outcome, prepared.normalized.language)
            return outcome

        # Layer 4: Resolve references against live document
        ctx = self.context_manager.build_context(document, canvas, brush_tool)
        resolved = self.context_manager.resolve_intents(prepared.intents, ctx, document=document)

        # Check if any resolved intent requires clarification before planning/execution
        for r in resolved:
            if r.needs_clarification or r.confidence < 0.55:
                self.context_manager.pending_clarification = r
                c_en = r.clarification_en or "Could you clarify what operation and parameters you want?"
                c_fa = r.clarification_fa or "لطفاً واضح‌تر مشخص کنید چه عملیاتی انجام شود؟"
                outcome = ExecutionOutcome(
                    status=IntentStatus.NEEDS_CLARIFICATION,
                    clarification_en=c_en,
                    clarification_fa=c_fa,
                    message_en=c_en,
                    message_fa=c_fa,
                )
                self._append_assistant_outcome(outcome, prepared.normalized.language)
                return outcome

        self.context_manager.pending_clarification = None

        # Layer 6: Action Planner
        plan = self.planner.build_plan(
            resolved,
            ctx,
            language=prepared.normalized.language,
            provider_name=prepared.provider_name,
        )

        # Layer 7: Permission & Precondition Validation
        val = self.validator.validate_plan(plan, document, canvas=canvas, permissions=self.permissions)
        if not val.valid:
            outcome = ExecutionOutcome(
                status=IntentStatus.FAILED,
                plan=plan,
                message_en=" ".join(val.errors_en),
                message_fa=" ".join(val.errors_fa),
            )
            self._append_assistant_outcome(outcome, prepared.normalized.language)
            return outcome

        # Confidence & destructive confirmation gate:
        # Medium confidence (0.55..0.79) always explains interpretation and pauses for confirmation.
        min_conf = min((r.confidence for r in resolved), default=1.0)
        needs_medium_conf_confirm = 0.55 <= min_conf < 0.80
        if (val.requires_confirmation or needs_medium_conf_confirm) and not auto_confirm:
            plan.requires_confirmation = True
            self.pending_plan = plan
            if val.requires_confirmation:
                reasons_en = "; ".join(val.confirmation_reasons_en)
                reasons_fa = "؛ ".join(val.confirmation_reasons_fa)
                msg_en = f"Please confirm destructive action: {reasons_en}"
                msg_fa = f"لطفاً عملیات حساس زیر را تأیید کنید: {reasons_fa}"
            else:
                pct_conf = int(round(min_conf * 100))
                msg_en = f"I interpreted this as: {plan.summary_en} ({pct_conf}% confidence). Please confirm to execute."
                msg_fa = f"برداشت من از دستور شما: «{plan.summary_fa}» (اطمینان {pct_conf}٪). برای اجرا تأیید کنید."
            outcome = ExecutionOutcome(
                status=IntentStatus.AWAITING_CONFIRMATION,
                plan=plan,
                message_en=msg_en,
                message_fa=msg_fa,
            )
            self._append_assistant_outcome(outcome, prepared.normalized.language)
            return outcome

        return self._run_plan(
            plan=plan,
            document=document,
            canvas=canvas,
            brush_tool=brush_tool,
            language=prepared.normalized.language,
            cancel_event=cancel_event,
        )

    def process_message(
        self,
        raw_text: str,
        document: Any,
        canvas: Optional[Any] = None,
        brush_tool: Optional[Any] = None,
        auto_confirm: bool = False,
        cancel_event: Optional[threading.Event] = None,
    ) -> ExecutionOutcome:
        """One-shot synchronous entry point for headless scripts and unit/integration tests."""
        self.clear_cancel()
        ctx = self.context_manager.build_context(document, canvas, brush_tool)
        prepared = self.prepare_turn(raw_text, ctx, cancel_event=cancel_event or self._cancel_event)
        return self.finalize_turn(
            prepared=prepared,
            document=document,
            canvas=canvas,
            brush_tool=brush_tool,
            auto_confirm=auto_confirm,
            cancel_event=cancel_event or self._cancel_event,
        )

    def confirm_pending(
        self,
        document: Any,
        canvas: Optional[Any] = None,
        brush_tool: Optional[Any] = None,
        cancel_event: Optional[threading.Event] = None,
    ) -> ExecutionOutcome:
        if self.pending_plan is None:
            return ExecutionOutcome(
                status=IntentStatus.FAILED,
                message_en="No pending action to confirm.",
                message_fa="عملیات در انتظار تأییدی وجود ندارد.",
            )
        plan = self.pending_plan
        self.pending_plan = None
        return self._run_plan(
            plan=plan,
            document=document,
            canvas=canvas,
            brush_tool=brush_tool,
            language=plan.language,
            cancel_event=cancel_event or self._cancel_event,
        )

    def cancel_pending(self) -> ExecutionOutcome:
        plan = self.pending_plan
        self.pending_plan = None
        lang = plan.language if plan else LanguageCode.EN
        outcome = ExecutionOutcome(
            status=IntentStatus.CANCELLED,
            plan=plan,
            message_en="Action cancelled.",
            message_fa="عملیات لغو شد.",
        )
        self._append_assistant_outcome(outcome, lang)
        return outcome

    def _run_plan(
        self,
        plan: ExecutionPlan,
        document: Any,
        canvas: Optional[Any],
        brush_tool: Optional[Any],
        language: LanguageCode,
        cancel_event: Optional[threading.Event],
    ) -> ExecutionOutcome:
        before = self.verifier.capture_state(document, canvas)
        step_results, rolled_back, err_en, err_fa = self.executor.execute_plan(
            plan=plan,
            document=document,
            canvas=canvas,
            brush_tool=brush_tool,
            cancel_event=cancel_event,
        )
        after = self.verifier.capture_state(document, canvas)
        outcome = self.verifier.verify(
            plan=plan,
            step_results=step_results,
            before=before,
            after=after,
            rolled_back=rolled_back,
            error_en=err_en,
            error_fa=err_fa,
            document=document,
        )
        self.context_manager.record_outcome(outcome, document)
        self._append_assistant_outcome(outcome, language)
        return outcome

    def _append_assistant_outcome(self, outcome: ExecutionOutcome, language: LanguageCode) -> None:
        locale = "fa" if language == LanguageCode.FA else "en"
        self.messages.append(
            IntentMessage(
                role="assistant",
                text=outcome.localized_message(locale),
                status=outcome.status,
                plan=outcome.plan,
            )
        )
