# parto/intent/conversation.py
"""
Parto Multi-Layer Intent System — Layer 1: Conversation Manager & Orchestrator
Coordinates all layers cleanly:
- Multi-session management (create, switch, list, delete, state isolation)
- Domain routing (Auto | Create | Edit | Control)
- Universal Clarification Engine (single unified form + legacy text reply support)
- External pixel-upload privacy consent + destructive action confirmation gates
- Non-destructive Image Generation / Edit preview decision lifecycle
- Message editing & rerun / retry
- Cooperative cancellation & strict thread separation
Author: Ali Kamrani (MRThugh)
"""

from __future__ import annotations
from dataclasses import dataclass
import threading
import time
from typing import Any, Dict, List, Optional

from .clarification import UniversalClarificationEngine
from .context import ContextManager
from .executor import ExecutionAdapter
from .image_gen.base import ImageGenerationProvider
from .image_gen.providers import NullImageProvider
from .image_gen.workflow import ImageWorkflowCoordinator
from .models import (
    AgentPermissions,
    AssistantDomainMode,
    ClarificationForm,
    ConversationContext,
    ConversationSession,
    ExecutionOutcome,
    ExecutionPlan,
    FormSubmission,
    ImagePreviewArtifact,
    IntentMessage,
    IntentStatus,
    LanguageCode,
    NormalizedInput,
    PlanExecutionReport,
    PlanExecutionStatus,
    RecognizedIntent,
    VerificationStatus,
)
from .normalization import InputNormalizer
from .persistence import ConversationRepository
from .planner import ActionPlanner
from .recognizer import IntentRecognizer
from .registry import CapabilityRegistry, get_capability_registry
from .security import PromptSecurityGuard, redact_secrets
from .validator import PermissionValidator
from .verifier import ResultVerifier


@dataclass
class PreparedTurn:
    """Output of pure Layer 2-3 (+ optional external AI) processing safe for worker threads."""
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
    help_en: Optional[str] = None
    help_fa: Optional[str] = None
    cancelled: bool = False
    domain_mode: AssistantDomainMode = AssistantDomainMode.AUTO


class ConversationManager:
    """Layer 1 processor: stateful coordinator for multi-session bilingual agentic conversations."""

    def __init__(
        self,
        registry: Optional[CapabilityRegistry] = None,
        permissions: Optional[AgentPermissions] = None,
        provider: Optional[Any] = None,
        image_provider: Optional[ImageGenerationProvider] = None,
        repository: Optional[ConversationRepository] = None,
        auto_load: bool = True,
    ):
        self.registry = registry or get_capability_registry()
        self.permissions = permissions or AgentPermissions()
        self.provider = provider
        self.image_workflow = ImageWorkflowCoordinator(image_provider or NullImageProvider())
        self.repository: Optional[ConversationRepository] = repository

        self.normalizer = InputNormalizer()
        self.recognizer = IntentRecognizer()
        self.context_manager = ContextManager()
        self.clarifier = UniversalClarificationEngine(self.registry)
        self.planner = ActionPlanner(self.registry)
        self.validator = PermissionValidator(self.registry)
        self.executor = ExecutionAdapter(self.registry, self.image_workflow)
        self.verifier = ResultVerifier()

        # Multi-session storage; active session attributes stay synchronized for full backward compatibility
        default_session = ConversationSession(title="Session 1")
        self._sessions: Dict[str, ConversationSession] = {default_session.session_id: default_session}
        self._active_session_id: str = default_session.session_id
        self.messages: List[IntentMessage] = default_session.messages
        self.pending_plan: Optional[ExecutionPlan] = None
        self._pending_upload_consent: bool = False
        self.active_form: Optional[ClarificationForm] = None
        self.domain_mode: AssistantDomainMode = AssistantDomainMode.AUTO
        self._cancel_event = threading.Event()

        if self.repository is not None and auto_load:
            self.load_from_repository()

    # --- Multi-session & Persistence management ---
    @property
    def active_session(self) -> ConversationSession:
        return self._sessions[self._active_session_id]

    def _activate_session(self, sess: ConversationSession) -> None:
        self._active_session_id = sess.session_id
        self.messages = sess.messages
        self.pending_plan = sess.pending_plan
        self.active_form = sess.active_form
        self.domain_mode = sess.domain_mode
        self.context_manager.restore_state(sess.context_state)
        self._pending_upload_consent = False
        if sess.active_preview is not None and getattr(sess.active_preview, "image_bytes", b""):
            if hasattr(self.image_workflow, "register_preview"):
                self.image_workflow.register_preview(sess.active_preview)
            else:
                self.image_workflow._previews[sess.active_preview.preview_id] = sess.active_preview

    def load_from_repository(self) -> int:
        if self.repository is None:
            return 0
        summaries = self.repository.list_conversations()
        loaded: Dict[str, ConversationSession] = {}
        last_sid: Optional[str] = None
        for item in summaries:
            sid = str(item.get("session_id") or "")
            if not sid:
                continue
            sess = self.repository.load_conversation(sid)
            if sess is not None:
                loaded[sess.session_id] = sess
                last_sid = sess.session_id
        if loaded and last_sid is not None:
            self._sessions = loaded
            self._activate_session(loaded[last_sid])
            return len(loaded)
        # No persisted conversations yet -> persist initial default session
        self.repository.save_conversation(self.active_session)
        return 0

    def list_sessions(self) -> List[ConversationSession]:
        return sorted(self._sessions.values(), key=lambda s: s.created_at)

    def create_session(self, title: Optional[str] = None, switch: bool = True) -> ConversationSession:
        self._sync_to_active_session()
        idx = len(self._sessions) + 1
        clean_title = redact_secrets(title.strip()) if isinstance(title, str) and title.strip() else f"Session {idx}"
        sess = ConversationSession(title=clean_title)
        self._sessions[sess.session_id] = sess
        if self.repository is not None:
            self.repository.save_conversation(sess)
        if switch:
            self.switch_session(sess.session_id)
        return sess

    def rename_session(self, session_id: str, new_title: str) -> bool:
        sess = self._sessions.get(session_id)
        cleaned = redact_secrets((new_title or "").strip())[:120]
        if sess is None or not cleaned:
            return False
        sess.title = cleaned
        sess.updated_at = time.time()
        if self.repository is not None:
            self.repository.update_conversation(sess)
        return True

    def switch_session(self, session_id: str) -> bool:
        if session_id not in self._sessions:
            return False
        self._sync_to_active_session()
        self._activate_session(self._sessions[session_id])
        return True

    def delete_session(self, session_id: str) -> bool:
        if session_id not in self._sessions or len(self._sessions) <= 1:
            return False
        del self._sessions[session_id]
        if self.repository is not None:
            self.repository.delete_conversation(session_id)
        if self._active_session_id == session_id:
            next_id = next(iter(self._sessions))
            self._activate_session(self._sessions[next_id])
        return True

    def _sync_to_active_session(self) -> None:
        sess = self._sessions.get(self._active_session_id)
        if sess is None:
            return
        sess.messages = self.messages
        sess.pending_plan = self.pending_plan
        sess.active_form = self.active_form
        sess.domain_mode = self.domain_mode
        sess.context_state = self.context_manager.export_state()
        sess.updated_at = time.time()
        if self.repository is not None:
            self.repository.save_conversation(sess)

    # --- Configuration & Control ---
    def set_provider(self, provider: Optional[Any]) -> None:
        self.provider = provider

    def set_image_provider(self, image_provider: Optional[ImageGenerationProvider]) -> None:
        self.image_workflow.set_provider(image_provider)

    def set_permissions(self, permissions: AgentPermissions) -> None:
        self.permissions = permissions

    def set_domain_mode(self, mode: AssistantDomainMode | str) -> None:
        if isinstance(mode, AssistantDomainMode):
            self.domain_mode = mode
        else:
            try:
                self.domain_mode = AssistantDomainMode(str(mode).lower())
            except ValueError:
                self.domain_mode = AssistantDomainMode.AUTO
        self._sync_to_active_session()

    def request_cancel(self) -> None:
        self._cancel_event.set()
        if hasattr(self.image_workflow.provider, "cancel"):
            self.image_workflow.provider.cancel()

    def clear_cancel(self) -> None:
        self._cancel_event.clear()

    def clear_history(self) -> None:
        self.messages.clear()
        self.pending_plan = None
        self._pending_upload_consent = False
        self.active_form = None
        self.context_manager.reset()
        self._cancel_event.clear()
        self._sync_to_active_session()

    # --- Phase 1: Worker-thread safe recognition ---
    def prepare_turn(
        self,
        raw_text: str,
        context: ConversationContext,
        cancel_event: Optional[threading.Event] = None,
        domain_mode: Optional[AssistantDomainMode] = None,
    ) -> PreparedTurn:
        ce = cancel_event or self._cancel_event
        mode = domain_mode or self.domain_mode
        norm = self.normalizer.normalize(raw_text)
        if ce.is_set():
            return PreparedTurn(raw_text, norm, [], cancelled=True, domain_mode=mode)

        # Prompt-injection / spoofed control safety screen
        inj = PromptSecurityGuard.detect_injection(raw_text)
        if inj:
            return PreparedTurn(
                raw_text=raw_text,
                normalized=norm,
                intents=[],
                provider_name="security",
                provider_error_en="Rejected unsafe or spoofed control instruction in input.",
                provider_error_fa="عبارت ورودی به دلیل وجود الگوی کنترلی ناامن مسدود شد.",
                domain_mode=mode,
            )

        # Check pending clarification reply (backward-compatible conversational follow-up)
        if self.context_manager.pending_clarification is not None:
            merged = self.context_manager.merge_clarification_reply(
                norm, self.context_manager.pending_clarification
            )
            if merged is not None:
                return PreparedTurn(raw_text, norm, [merged], provider_name="native", domain_mode=mode)

        # Help / Capabilities inspection
        if self.recognizer.is_help_request(norm) and mode == AssistantDomainMode.AUTO:
            return PreparedTurn(
                raw_text=raw_text,
                normalized=norm,
                intents=[],
                provider_name="native",
                help_en="Here are Parto's registered capabilities:\n" + self.registry.describe_capabilities_text("en"),
                help_fa="فهرست قابلیت‌های ثبت‌شده در دستیار پارتو:\n" + self.registry.describe_capabilities_text("fa"),
                domain_mode=mode,
            )

        # Delegate to optional external AI provider if enabled, otherwise offline IntentRecognizer
        if self.provider is not None:
            restricted_ctx = self.context_manager.export_restricted_snapshot(context)
            resp = self.provider.recognize(
                norm=norm,
                context_snapshot=restricted_ctx,
                registry=self.registry,
                cancel_event=ce,
            )
            if ce.is_set() or getattr(resp, "cancelled", False):
                return PreparedTurn(raw_text, norm, [], provider_name=getattr(resp, "provider_name", "ai"), cancelled=True, domain_mode=mode)
            intents = list(getattr(resp, "intents", []))
            pname = getattr(resp, "provider_name", "ai")
            err_en = getattr(resp, "error_en", None)
            err_fa = getattr(resp, "error_fa", None)
            clar_en = getattr(resp, "clarification_en", None)
            clar_fa = getattr(resp, "clarification_fa", None)
        else:
            intents = self.recognizer.recognize(
                norm,
                domain_mode=mode,
                has_selection=context.has_selection,
            )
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
                    domain_mode=mode,
                )
            if self.recognizer.is_vague_request(norm):
                return PreparedTurn(
                    raw_text=raw_text,
                    normalized=norm,
                    intents=[],
                    provider_name=pname,
                    clarification_en=(
                        "What change would you like me to make? For example: add a layer, adjust brightness, "
                        "apply grayscale, generate an image, resize, rotate, or undo."
                    ),
                    clarification_fa=(
                        "چه تغییری روی تصویر انجام دهم؟ مثلاً: ساخت لایه جدید، افزایش نور، "
                        "سیاه و سفید کردن، تولید تصویر، تغییر اندازه، چرخش، یا واگرد."
                    ),
                    domain_mode=mode,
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
            domain_mode=mode,
        )

    # --- Phase 2: Main-thread validation, clarification, planning & execution ---
    def finalize_turn(
        self,
        prepared: PreparedTurn,
        document: Any,
        canvas: Optional[Any] = None,
        brush_tool: Optional[Any] = None,
        auto_confirm: bool = False,
        cancel_event: Optional[threading.Event] = None,
        attachment_path: Optional[str] = None,
    ) -> ExecutionOutcome:
        user_msg = IntentMessage(
            role="user",
            text=prepared.raw_text,
            attachment_path=attachment_path,
            domain_mode=prepared.domain_mode.value,
        )
        self.messages.append(user_msg)
        if (
            len(self.messages) == 1
            and prepared.raw_text.strip()
            and (not self.active_session.title or self.active_session.title.startswith("Session "))
        ):
            self.active_session.title = redact_secrets(prepared.raw_text.strip()[:36])

        if prepared.cancelled or (cancel_event is not None and cancel_event.is_set()):
            self.context_manager.pending_clarification = None
            self.active_form = None
            outcome = ExecutionOutcome(
                status=IntentStatus.CANCELLED,
                message_en="Request cancelled.",
                message_fa="درخواست لغو شد.",
                verification_status=VerificationStatus.CANCELLED,
            )
            self._append_assistant_outcome(outcome, prepared.normalized.language)
            return outcome

        if prepared.provider_error_en:
            outcome = ExecutionOutcome(
                status=IntentStatus.FAILED,
                message_en=prepared.provider_error_en,
                message_fa=prepared.provider_error_fa or prepared.provider_error_en,
                verification_status=VerificationStatus.FAILED_ERROR,
            )
            self._append_assistant_outcome(outcome, prepared.normalized.language)
            return outcome

        if prepared.help_en:
            self.context_manager.pending_clarification = None
            outcome = ExecutionOutcome(
                status=IntentStatus.COMPLETED,
                verified=True,
                message_en=prepared.help_en,
                message_fa=prepared.help_fa or prepared.help_en,
                verification_status=VerificationStatus.VERIFIED_SUCCESS,
            )
            self._append_assistant_outcome(outcome, prepared.normalized.language)
            return outcome

        if prepared.unsupported_en:
            self.context_manager.pending_clarification = None
            self.active_form = None
            outcome = ExecutionOutcome(
                status=IntentStatus.FAILED,
                message_en=prepared.unsupported_en,
                message_fa=prepared.unsupported_fa or prepared.unsupported_en,
                verification_status=VerificationStatus.FAILED_ERROR,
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
            self.active_form = None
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
                suggestions_en=["Add a new layer", "Make image brighter", "Generate an image", "Help"],
                suggestions_fa=["یه لایه جدید بساز", "روشن‌ترش کن", "یه تصویر بساز", "راهنما"],
                verification_status=VerificationStatus.FAILED_ERROR,
            )
            self._append_assistant_outcome(outcome, prepared.normalized.language)
            return outcome

        # Attach optional user reference image path to image generation intent if supplied
        if attachment_path:
            for it in prepared.intents:
                if it.capability_id == "cap.image.generate" and "reference_image_path" not in it.params:
                    it.params["reference_image_path"] = attachment_path

        ctx = self.context_manager.build_context(document, canvas, brush_tool)
        resolved = self.context_manager.resolve_intents(prepared.intents, ctx, document=document)

        return self._continue_after_resolution(
            resolved=resolved,
            ctx=ctx,
            language=prepared.normalized.language,
            provider_name=prepared.provider_name,
            raw_text=prepared.raw_text,
            document=document,
            canvas=canvas,
            brush_tool=brush_tool,
            auto_confirm=auto_confirm,
            cancel_event=cancel_event,
        )

    def _continue_after_resolution(
        self,
        resolved: List[RecognizedIntent],
        ctx: ConversationContext,
        language: LanguageCode,
        provider_name: str,
        raw_text: str,
        document: Any,
        canvas: Optional[Any],
        brush_tool: Optional[Any],
        auto_confirm: bool,
        cancel_event: Optional[threading.Event],
    ) -> ExecutionOutcome:
        # Check if any intent needs clarification -> build unified ClarificationForm
        form = self.clarifier.build_form_for_intents(resolved, ctx, document=document)
        for r in resolved:
            if r.needs_clarification or r.confidence < 0.55 or form is not None:
                self.context_manager.pending_clarification = r
                self.active_form = form
                c_en = (form.description_en if form else None) or r.clarification_en or "Could you clarify the missing details?"
                c_fa = (form.description_fa if form else None) or r.clarification_fa or "لطفاً جزئیات تکمیلی را مشخص کنید."
                outcome = ExecutionOutcome(
                    status=IntentStatus.NEEDS_CLARIFICATION,
                    clarification_en=c_en,
                    clarification_fa=c_fa,
                    message_en=c_en,
                    message_fa=c_fa,
                    clarification_form=form,
                )
                self._append_assistant_outcome(outcome, language)
                return outcome

        self.context_manager.pending_clarification = None
        self.active_form = None

        # Layer 6: Action Planner
        plan = self.planner.build_plan(
            resolved,
            ctx,
            language=language,
            provider_name=provider_name,
            domain_mode=self.domain_mode,
            original_request=raw_text,
        )

        # Layer 7: Permission, Precondition & Privacy Validation
        caps = self.image_workflow.provider.get_capabilities()
        val = self.validator.validate_plan(
            plan,
            document,
            canvas=canvas,
            permissions=self.permissions,
            image_provider_is_local=caps.supports_local_offline,
            upload_consent_granted=auto_confirm,
        )
        if not val.valid:
            report = PlanExecutionReport(
                requested_intent=raw_text,
                resolved_capabilities=[s.capability_id for s in plan.steps],
                validation_valid=False,
                validation_errors=list(val.errors_en),
                execution_status=PlanExecutionStatus.FAILED.value,
                verification_status=VerificationStatus.FAILED_ERROR.value,
                error_details=" ".join(val.errors_en),
            )
            outcome = ExecutionOutcome(
                status=IntentStatus.FAILED,
                plan=plan,
                message_en=" ".join(val.errors_en),
                message_fa=" ".join(val.errors_fa),
                verification_status=VerificationStatus.FAILED_ERROR,
                report=report,
            )
            self._append_assistant_outcome(outcome, language)
            return outcome

        min_conf = min((r.confidence for r in resolved), default=1.0)
        needs_medium_conf_confirm = 0.55 <= min_conf < 0.80

        if (val.requires_confirmation or val.requires_upload_consent or needs_medium_conf_confirm) and not auto_confirm:
            plan.requires_confirmation = True
            self.pending_plan = plan
            self._pending_upload_consent = bool(val.requires_upload_consent)
            if val.requires_upload_consent:
                msg_en = val.upload_disclosure_en
                msg_fa = val.upload_disclosure_fa
            elif val.requires_confirmation:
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
            self._append_assistant_outcome(outcome, language)
            return outcome

        return self._run_plan(
            plan=plan,
            document=document,
            canvas=canvas,
            brush_tool=brush_tool,
            language=language,
            cancel_event=cancel_event,
            requested_intent=raw_text,
        )

    # --- Dynamic Form Submission / Cancellation ---
    def submit_clarification_form(
        self,
        submission: FormSubmission,
        document: Any,
        canvas: Optional[Any] = None,
        brush_tool: Optional[Any] = None,
        language: LanguageCode = LanguageCode.EN,
        auto_confirm: bool = False,
    ) -> ExecutionOutcome:
        form = self.active_form
        if form is None or form.form_id != submission.form_id:
            return ExecutionOutcome(
                status=IntentStatus.FAILED,
                message_en="No active clarification form matches this submission.",
                message_fa="فرم تکمیلی فعالی برای این ارسال یافت نشد.",
            )

        if submission.cancelled:
            return self.cancel_clarification_form(language=language)

        ok, err_en, err_fa, updated_intents = self.clarifier.apply_submission_to_intents(form, submission)
        if not ok:
            return ExecutionOutcome(
                status=IntentStatus.NEEDS_CLARIFICATION,
                clarification_form=form,
                clarification_en=" ".join(err_en),
                clarification_fa=" ".join(err_fa),
                message_en=" ".join(err_en),
                message_fa=" ".join(err_fa),
            )

        ctx = self.context_manager.build_context(document, canvas, brush_tool)
        resolved = self.context_manager.resolve_intents(updated_intents, ctx, document=document)
        # Clear active clarification before planning/running
        self.active_form = None
        self.context_manager.pending_clarification = None
        return self._continue_after_resolution(
            resolved=resolved,
            ctx=ctx,
            language=language,
            provider_name="native",
            raw_text=form.title_en,
            document=document,
            canvas=canvas,
            brush_tool=brush_tool,
            auto_confirm=auto_confirm,
            cancel_event=None,
        )

    def cancel_clarification_form(self, language: LanguageCode = LanguageCode.EN) -> ExecutionOutcome:
        self.active_form = None
        self.context_manager.pending_clarification = None
        outcome = ExecutionOutcome(
            status=IntentStatus.CANCELLED,
            message_en="Clarification cancelled.",
            message_fa="تکمیل اطلاعات لغو شد.",
            verification_status=VerificationStatus.CANCELLED,
        )
        self._append_assistant_outcome(outcome, language)
        return outcome

    # --- Preview Artifact Decisions (Create & Edit workflows) ---
    def accept_image_preview(
        self,
        preview_id: str,
        document: Any,
        target_mode: str = "new_layer",
        layer_name: Optional[str] = None,
        language: LanguageCode = LanguageCode.EN,
    ) -> ExecutionOutcome:
        step = RecognizedIntent(
            "cap.image.import_generated",
            {
                "preview_id": preview_id,
                "target_mode": target_mode,
                **({"layer_name": layer_name} if layer_name else {}),
            },
            confidence=1.0,
        )
        ctx = self.context_manager.build_context(document)
        plan = self.planner.build_plan([step], ctx, language=language, provider_name="image_gen")
        outcome = self._run_plan(plan, document, None, None, language, None, requested_intent=f"import {preview_id}")
        self.active_session.active_preview = None
        self._sync_to_active_session()
        return outcome

    def reject_image_preview(self, preview_id: str, language: LanguageCode = LanguageCode.EN) -> ExecutionOutcome:
        self.image_workflow.reject_preview(preview_id)
        if self.active_session.active_preview and self.active_session.active_preview.preview_id == preview_id:
            self.active_session.active_preview = None
        outcome = ExecutionOutcome(
            status=IntentStatus.CANCELLED,
            message_en="Preview discarded without modifying your document.",
            message_fa="پیش‌نمایش بدون هیچ تغییری در سند حذف شد.",
            verification_status=VerificationStatus.CANCELLED,
        )
        self._append_assistant_outcome(outcome, language)
        return outcome

    def regenerate_image_preview(
        self,
        preview_id: str,
        document: Any,
        canvas: Optional[Any] = None,
        language: LanguageCode = LanguageCode.EN,
    ) -> ExecutionOutcome:
        art = self.image_workflow.get_preview(preview_id)
        if art is None:
            return ExecutionOutcome(
                status=IntentStatus.FAILED,
                message_en="Original preview parameters not found.",
                message_fa="مشخصات پیش‌نمایش قبلی یافت نشد.",
            )
        cid = "cap.image.generate" if art.mode == "create" else ("cap.image.inpaint" if art.mode == "inpaint" else "cap.image.edit")
        params: Dict[str, Any] = {"prompt": art.prompt}
        if art.style:
            params["style"] = art.style
        if art.mode == "create" and art.aspect_ratio:
            params["aspect_ratio"] = art.aspect_ratio
        # Clean up previous unaccepted preview temp file before generating a new attempt
        if not art.accepted:
            self.image_workflow.reject_preview(preview_id)
            if self.active_session.active_preview and self.active_session.active_preview.preview_id == preview_id:
                self.active_session.active_preview = None
        ctx = self.context_manager.build_context(document, canvas)
        plan = self.planner.build_plan([RecognizedIntent(cid, params)], ctx, language=language, provider_name="image_gen")
        return self._run_plan(plan, document, canvas, None, language, None, requested_intent=art.prompt)

    # --- Message Edit & Rerun ---
    def edit_and_rerun(
        self,
        message_index: int,
        new_text: str,
        document: Any,
        canvas: Optional[Any] = None,
        brush_tool: Optional[Any] = None,
    ) -> ExecutionOutcome:
        if 0 <= message_index < len(self.messages):
            del self.messages[message_index:]
        self.pending_plan = None
        self.active_form = None
        self.context_manager.pending_clarification = None
        return self.process_message(new_text, document, canvas=canvas, brush_tool=brush_tool)

    # --- Synchronous single-entry point ---
    def process_message(
        self,
        raw_text: str,
        document: Any,
        canvas: Optional[Any] = None,
        brush_tool: Optional[Any] = None,
        auto_confirm: bool = False,
        cancel_event: Optional[threading.Event] = None,
        attachment_path: Optional[str] = None,
    ) -> ExecutionOutcome:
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
            attachment_path=attachment_path,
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
        self._pending_upload_consent = False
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
        self._pending_upload_consent = False
        lang = plan.language if plan else LanguageCode.EN
        outcome = ExecutionOutcome(
            status=IntentStatus.CANCELLED,
            plan=plan,
            message_en="Action cancelled.",
            message_fa="عملیات لغو شد.",
            verification_status=VerificationStatus.CANCELLED,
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
        requested_intent: str = "",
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
            requested_intent=requested_intent,
        )
        if outcome.preview_artifact is not None:
            self.active_session.active_preview = outcome.preview_artifact
        if outcome.report is not None:
            self.active_session.reports.append(outcome.report)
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
                clarification_form=outcome.clarification_form,
                preview_id=outcome.preview_artifact.preview_id if outcome.preview_artifact else None,
                report=outcome.report,
                domain_mode=self.domain_mode.value,
            )
        )
        self._sync_to_active_session()
