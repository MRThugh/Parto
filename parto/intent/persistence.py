# parto/intent/persistence.py
"""
Parto Multi-Layer Intent System — Persistent Conversation Repository
Provides thread-safe, atomic, schema-versioned disk persistence and migration
for ConversationSession state, message history, context snapshots, pending
execution plans, and incomplete clarification forms.
Zero GUI or Pillow dependency.
Author: Ali Kamrani (MRThugh)
"""

from __future__ import annotations
import json
import logging
import os
import re
import shutil
import tempfile
import threading
import time
from abc import ABC, abstractmethod
from typing import Any, Dict, List, Optional

from .models import (
    AssistantDomainMode,
    ClarificationForm,
    ConversationSession,
    ExecutionPlan,
    FieldWidgetType,
    FormFieldOption,
    FormFieldSpec,
    ImagePreviewArtifact,
    IntentMessage,
    IntentStatus,
    LanguageCode,
    ParameterProvenance,
    PlanExecutionReport,
    PlanExecutionStatus,
    PlanStep,
    RecognizedIntent,
)
from .security import redact_secrets, validate_path_confinement

CONVERSATION_SCHEMA_VERSION = 2
_LOGGER = logging.getLogger("parto.intent.persistence")
_SAFE_SESSION_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def _default_conversations_dir() -> str:
    return os.path.join(os.path.expanduser("~"), ".parto", "conversations")


def _sanitize_session_id(session_id: str) -> str:
    sid = str(session_id or "").strip()
    if not _SAFE_SESSION_ID_RE.match(sid):
        raise ValueError(f"Invalid session_id for persistence: {session_id!r}")
    return sid


# ---------------------------------------------------------------------------
# Typed Serialization Helpers (zero secrets, schema-versioned)
# ---------------------------------------------------------------------------

def serialize_recognized_intent(intent: Optional[RecognizedIntent]) -> Optional[Dict[str, Any]]:
    if intent is None:
        return None
    return {
        "capability_id": intent.capability_id,
        "params": _scrub_dict(intent.params),
        "confidence": float(intent.confidence),
        "source_clause": redact_secrets(intent.source_clause),
        "needs_clarification": bool(intent.needs_clarification),
        "clarification_en": redact_secrets(intent.clarification_en),
        "clarification_fa": redact_secrets(intent.clarification_fa),
        "anaphora_target": bool(intent.anaphora_target),
        "anaphora_kind": intent.anaphora_kind,
        "explanation_en": redact_secrets(intent.explanation_en),
        "explanation_fa": redact_secrets(intent.explanation_fa),
        "is_unsupported": bool(intent.is_unsupported),
        "param_provenance": dict(intent.param_provenance),
        "alternatives": [[cid, float(conf)] for cid, conf in intent.alternatives],
        "domain_mode": intent.domain_mode,
    }


def deserialize_recognized_intent(raw: Optional[Dict[str, Any]]) -> Optional[RecognizedIntent]:
    if not isinstance(raw, dict) or not raw.get("capability_id"):
        return None
    alts: List[tuple[str, float]] = []
    for item in raw.get("alternatives") or []:
        if isinstance(item, (list, tuple)) and len(item) == 2:
            alts.append((str(item[0]), float(item[1])))
    return RecognizedIntent(
        capability_id=str(raw["capability_id"]),
        params=dict(raw.get("params") or {}),
        confidence=float(raw.get("confidence", 1.0)),
        source_clause=str(raw.get("source_clause") or ""),
        needs_clarification=bool(raw.get("needs_clarification", False)),
        clarification_en=str(raw.get("clarification_en") or ""),
        clarification_fa=str(raw.get("clarification_fa") or ""),
        anaphora_target=bool(raw.get("anaphora_target", False)),
        anaphora_kind=raw.get("anaphora_kind"),
        explanation_en=str(raw.get("explanation_en") or ""),
        explanation_fa=str(raw.get("explanation_fa") or ""),
        is_unsupported=bool(raw.get("is_unsupported", False)),
        param_provenance=dict(raw.get("param_provenance") or {}),
        alternatives=alts,
        domain_mode=str(raw.get("domain_mode") or AssistantDomainMode.CONTROL.value),
    )


def _scrub_dict(obj: Any) -> Any:
    if isinstance(obj, dict):
        cleaned: Dict[str, Any] = {}
        for k, v in obj.items():
            kl = str(k).lower()
            if any(s in kl for s in ("api_key", "secret", "token", "password", "authorization")):
                continue
            cleaned[str(k)] = _scrub_dict(v)
        return cleaned
    if isinstance(obj, (list, tuple)):
        return [_scrub_dict(x) for x in obj]
    if isinstance(obj, str):
        return redact_secrets(obj)
    if isinstance(obj, bytes):
        return None
    return obj


def _serialize_form_field(spec: FormFieldSpec) -> Dict[str, Any]:
    return {
        "name": spec.name,
        "widget_type": spec.widget_type.value,
        "label_en": spec.label_en,
        "label_fa": spec.label_fa,
        "required": bool(spec.required),
        "value": _scrub_dict(spec.value),
        "default_value": _scrub_dict(spec.default_value),
        "provenance": spec.provenance.value,
        "options": [
            {"value": _scrub_dict(o.value), "label_en": o.label_en, "label_fa": o.label_fa}
            for o in spec.options
        ],
        "min_value": spec.min_value,
        "max_value": spec.max_value,
        "step": spec.step,
        "unit": spec.unit,
        "placeholder_en": spec.placeholder_en,
        "placeholder_fa": spec.placeholder_fa,
        "help_en": spec.help_en,
        "help_fa": spec.help_fa,
        "allow_custom": bool(spec.allow_custom),
    }


def _deserialize_form_field(raw: Dict[str, Any]) -> FormFieldSpec:
    try:
        wt = FieldWidgetType(str(raw.get("widget_type", "text")))
    except ValueError:
        wt = FieldWidgetType.TEXT
    try:
        prov = ParameterProvenance(str(raw.get("provenance", "default")))
    except ValueError:
        prov = ParameterProvenance.DEFAULT
    opts = [
        FormFieldOption(
            value=o.get("value"),
            label_en=str(o.get("label_en", "")),
            label_fa=str(o.get("label_fa", "")),
        )
        for o in (raw.get("options") or [])
        if isinstance(o, dict)
    ]
    return FormFieldSpec(
        name=str(raw.get("name", "")),
        widget_type=wt,
        label_en=str(raw.get("label_en", "")),
        label_fa=str(raw.get("label_fa", "")),
        required=bool(raw.get("required", False)),
        value=raw.get("value"),
        default_value=raw.get("default_value"),
        provenance=prov,
        options=opts,
        min_value=raw.get("min_value"),
        max_value=raw.get("max_value"),
        step=raw.get("step"),
        unit=str(raw.get("unit", "")),
        placeholder_en=str(raw.get("placeholder_en", "")),
        placeholder_fa=str(raw.get("placeholder_fa", "")),
        help_en=str(raw.get("help_en", "")),
        help_fa=str(raw.get("help_fa", "")),
        allow_custom=bool(raw.get("allow_custom", True)),
    )


def _serialize_form(form: Optional[ClarificationForm]) -> Optional[Dict[str, Any]]:
    if form is None:
        return None
    return {
        "form_id": form.form_id,
        "capability_id": form.capability_id,
        "title_en": form.title_en,
        "title_fa": form.title_fa,
        "description_en": redact_secrets(form.description_en),
        "description_fa": redact_secrets(form.description_fa),
        "fields": [_serialize_form_field(f) for f in form.fields],
        "prefilled_params": _scrub_dict(form.prefilled_params),
        "param_provenance": dict(form.param_provenance),
        "source_intent": serialize_recognized_intent(form.source_intent),
        "pending_intents": [
            x for x in (serialize_recognized_intent(i) for i in form.pending_intents) if x is not None
        ],
        "target_intent_index": int(form.target_intent_index),
        "is_ambiguity_choice": bool(form.is_ambiguity_choice),
    }


def _deserialize_form(raw: Optional[Dict[str, Any]]) -> Optional[ClarificationForm]:
    if not isinstance(raw, dict) or not raw.get("form_id"):
        return None
    fields = [_deserialize_form_field(f) for f in (raw.get("fields") or []) if isinstance(f, dict)]
    pending_intents = [
        x for x in (deserialize_recognized_intent(i) for i in (raw.get("pending_intents") or [])) if x is not None
    ]
    return ClarificationForm(
        form_id=str(raw["form_id"]),
        capability_id=str(raw.get("capability_id", "")),
        title_en=str(raw.get("title_en", "")),
        title_fa=str(raw.get("title_fa", "")),
        description_en=str(raw.get("description_en", "")),
        description_fa=str(raw.get("description_fa", "")),
        fields=fields,
        prefilled_params=dict(raw.get("prefilled_params") or {}),
        param_provenance=dict(raw.get("param_provenance") or {}),
        source_intent=deserialize_recognized_intent(raw.get("source_intent")),
        pending_intents=pending_intents,
        target_intent_index=int(raw.get("target_intent_index", 0)),
        is_ambiguity_choice=bool(raw.get("is_ambiguity_choice", False)),
    )


def _serialize_plan(plan: Optional[ExecutionPlan]) -> Optional[Dict[str, Any]]:
    if plan is None:
        return None
    data: Dict[str, Any] = {
        "plan_id": plan.plan_id,
        "steps": [
            {
                "step_id": s.step_id,
                "capability_id": s.capability_id,
                "params": _scrub_dict(s.params),
                "description_en": redact_secrets(s.description_en),
                "description_fa": redact_secrets(s.description_fa),
                "depends_on": list(s.depends_on),
                "requires_confirmation": bool(s.requires_confirmation),
                "status": s.status.value,
                "param_provenance": dict(s.param_provenance),
                "idempotent": bool(s.idempotent),
                "idempotency_key": redact_secrets(getattr(s, "idempotency_key", "")),
                "is_critical": bool(getattr(s, "is_critical", True)),
            }
            for s in plan.steps
        ],
        "use_transaction": bool(plan.use_transaction),
        "requires_confirmation": bool(plan.requires_confirmation),
        "confirmation_reasons": [redact_secrets(r) for r in plan.confirmation_reasons],
        "summary_en": redact_secrets(plan.summary_en),
        "summary_fa": redact_secrets(plan.summary_fa),
        "language": plan.language.value,
        "provider_name": plan.provider_name,
        "status": plan.status.value,
        "domain_mode": plan.domain_mode,
    }
    # Preserve optional typed planner fields seamlessly when present
    for attr in ("original_request", "rollback_strategy", "verification_strategy", "idempotency_key"):
        if hasattr(plan, attr):
            val = getattr(plan, attr)
            data[attr] = redact_secrets(val) if isinstance(val, str) else _scrub_dict(val)
    for attr in ("preconditions", "permission_requirements"):
        if hasattr(plan, attr):
            data[attr] = list(getattr(plan, attr) or [])
    if hasattr(plan, "resolved_intents"):
        data["resolved_intents"] = [
            x for x in (serialize_recognized_intent(i) for i in (getattr(plan, "resolved_intents") or []))
            if x is not None
        ]
    return data


def _deserialize_plan(raw: Optional[Dict[str, Any]]) -> Optional[ExecutionPlan]:
    if not isinstance(raw, dict) or not raw.get("plan_id"):
        return None
    steps: List[PlanStep] = []
    for sr in raw.get("steps") or []:
        if not isinstance(sr, dict):
            continue
        try:
            st = PlanExecutionStatus(str(sr.get("status", "pending")))
        except ValueError:
            st = PlanExecutionStatus.PENDING
        steps.append(
            PlanStep(
                step_id=str(sr.get("step_id", "")),
                capability_id=str(sr.get("capability_id", "")),
                params=dict(sr.get("params") or {}),
                description_en=str(sr.get("description_en", "")),
                description_fa=str(sr.get("description_fa", "")),
                depends_on=list(sr.get("depends_on") or []),
                requires_confirmation=bool(sr.get("requires_confirmation", False)),
                status=st,
                param_provenance=dict(sr.get("param_provenance") or {}),
                idempotent=bool(sr.get("idempotent", False)),
                idempotency_key=str(sr.get("idempotency_key") or ""),
                is_critical=bool(sr.get("is_critical", True)),
            )
        )
    try:
        lang = LanguageCode(str(raw.get("language", "en")))
    except ValueError:
        lang = LanguageCode.EN
    try:
        pstat = PlanExecutionStatus(str(raw.get("status", "pending")))
    except ValueError:
        pstat = PlanExecutionStatus.PENDING

    kwargs: Dict[str, Any] = {
        "plan_id": str(raw["plan_id"]),
        "steps": steps,
        "use_transaction": bool(raw.get("use_transaction", False)),
        "requires_confirmation": bool(raw.get("requires_confirmation", False)),
        "confirmation_reasons": list(raw.get("confirmation_reasons") or []),
        "summary_en": str(raw.get("summary_en", "")),
        "summary_fa": str(raw.get("summary_fa", "")),
        "language": lang,
        "provider_name": str(raw.get("provider_name", "native")),
        "status": pstat,
        "domain_mode": str(raw.get("domain_mode", AssistantDomainMode.CONTROL.value)),
    }
    plan = ExecutionPlan(**kwargs)
    for attr in ("original_request", "rollback_strategy", "verification_strategy", "idempotency_key"):
        if attr in raw and hasattr(plan, attr):
            setattr(plan, attr, raw[attr])
    for attr in ("preconditions", "permission_requirements"):
        if attr in raw and hasattr(plan, attr):
            setattr(plan, attr, list(raw[attr] or []))
    if "resolved_intents" in raw and hasattr(plan, "resolved_intents"):
        setattr(
            plan,
            "resolved_intents",
            [x for x in (deserialize_recognized_intent(i) for i in (raw.get("resolved_intents") or [])) if x is not None],
        )
    return plan


def _serialize_report(rep: Optional[PlanExecutionReport]) -> Optional[Dict[str, Any]]:
    if rep is None:
        return None
    return {
        "report_id": rep.report_id,
        "requested_intent": redact_secrets(rep.requested_intent),
        "resolved_capabilities": list(rep.resolved_capabilities),
        "extracted_params": _scrub_dict(rep.extracted_params),
        "param_provenance": dict(rep.param_provenance),
        "validation_valid": bool(rep.validation_valid),
        "validation_errors": [redact_secrets(e) for e in rep.validation_errors],
        "execution_steps": _scrub_dict(rep.execution_steps),
        "execution_status": rep.execution_status,
        "verification_status": rep.verification_status,
        "error_details": redact_secrets(rep.error_details) if rep.error_details else None,
        "provider_info": _scrub_dict(rep.provider_info),
        "timestamp": float(rep.timestamp),
    }


def _deserialize_report(raw: Optional[Dict[str, Any]]) -> Optional[PlanExecutionReport]:
    if not isinstance(raw, dict):
        return None
    return PlanExecutionReport(
        report_id=str(raw.get("report_id", "")),
        requested_intent=str(raw.get("requested_intent", "")),
        resolved_capabilities=list(raw.get("resolved_capabilities") or []),
        extracted_params=dict(raw.get("extracted_params") or {}),
        param_provenance=dict(raw.get("param_provenance") or {}),
        validation_valid=bool(raw.get("validation_valid", True)),
        validation_errors=list(raw.get("validation_errors") or []),
        execution_steps=list(raw.get("execution_steps") or []),
        execution_status=str(raw.get("execution_status", PlanExecutionStatus.PENDING.value)),
        verification_status=str(raw.get("verification_status", "unverifiable")),
        error_details=raw.get("error_details"),
        provider_info=dict(raw.get("provider_info") or {}),
        timestamp=float(raw.get("timestamp", time.time())),
    )


def _serialize_message(msg: IntentMessage) -> Dict[str, Any]:
    return {
        "message_id": msg.message_id,
        "role": msg.role,
        "text": redact_secrets(msg.text),
        "status": msg.status.value if msg.status is not None else None,
        "plan": _serialize_plan(msg.plan),
        "timestamp": float(msg.timestamp),
        "clarification_form": _serialize_form(msg.clarification_form),
        "preview_id": msg.preview_id,
        "report": _serialize_report(msg.report),
        "attachment_path": msg.attachment_path,
        "domain_mode": msg.domain_mode,
    }


def _deserialize_message(raw: Dict[str, Any]) -> IntentMessage:
    status_val = raw.get("status")
    status_enum: Optional[IntentStatus] = None
    if status_val:
        try:
            status_enum = IntentStatus(str(status_val))
        except ValueError:
            status_enum = None
    return IntentMessage(
        message_id=str(raw.get("message_id", "")),
        role=str(raw.get("role", "user")),
        text=str(raw.get("text", "")),
        status=status_enum,
        plan=_deserialize_plan(raw.get("plan")),
        timestamp=float(raw.get("timestamp", time.time())),
        clarification_form=_deserialize_form(raw.get("clarification_form")),
        preview_id=raw.get("preview_id"),
        report=_deserialize_report(raw.get("report")),
        attachment_path=raw.get("attachment_path"),
        domain_mode=str(raw.get("domain_mode", AssistantDomainMode.AUTO.value)),
    )


def _serialize_preview_meta(art: Optional[ImagePreviewArtifact]) -> Optional[Dict[str, Any]]:
    if art is None:
        return None
    # Never persist raw pixel buffers into JSON history; only metadata and temp_path
    return {
        "preview_id": art.preview_id,
        "mode": art.mode,
        "prompt": redact_secrets(art.prompt),
        "style": art.style,
        "width": int(art.width),
        "height": int(art.height),
        "aspect_ratio": art.aspect_ratio,
        "provider_id": art.provider_id,
        "model": art.model,
        "image_format": art.image_format,
        "temp_path": art.temp_path,
        "source_layer_name": art.source_layer_name,
        "used_mask": bool(art.used_mask),
        "recommended_target": art.recommended_target,
        "created_at": float(art.created_at),
        "accepted": bool(art.accepted),
        "rejected": bool(art.rejected),
    }


def _deserialize_preview_meta(raw: Optional[Dict[str, Any]]) -> Optional[ImagePreviewArtifact]:
    if not isinstance(raw, dict) or not raw.get("preview_id"):
        return None
    img_bytes = b""
    temp_path = raw.get("temp_path")
    if isinstance(temp_path, str) and os.path.isfile(temp_path):
        try:
            with open(temp_path, "rb") as fh:
                img_bytes = fh.read()
        except OSError:
            img_bytes = b""
    return ImagePreviewArtifact(
        preview_id=str(raw["preview_id"]),
        mode=str(raw.get("mode", "create")),
        prompt=str(raw.get("prompt", "")),
        style=str(raw.get("style", "natural")),
        width=int(raw.get("width", 0)),
        height=int(raw.get("height", 0)),
        aspect_ratio=str(raw.get("aspect_ratio", "1:1")),
        provider_id=str(raw.get("provider_id", "")),
        model=str(raw.get("model", "")),
        image_bytes=img_bytes,
        image_format=str(raw.get("image_format", "png")),
        temp_path=temp_path if img_bytes else None,
        source_layer_name=raw.get("source_layer_name"),
        used_mask=bool(raw.get("used_mask", False)),
        recommended_target=str(raw.get("recommended_target", "new_layer")),
        created_at=float(raw.get("created_at", time.time())),
        accepted=bool(raw.get("accepted", False)),
        rejected=bool(raw.get("rejected", False)),
    )


def serialize_session(session: ConversationSession) -> Dict[str, Any]:
    return {
        "schema_version": CONVERSATION_SCHEMA_VERSION,
        "session_id": session.session_id,
        "title": redact_secrets(session.title),
        "created_at": float(session.created_at),
        "updated_at": float(session.updated_at),
        "domain_mode": session.domain_mode.value,
        "messages": [_serialize_message(m) for m in session.messages],
        "pending_plan": _serialize_plan(session.pending_plan),
        "active_form": _serialize_form(session.active_form),
        "active_preview": _serialize_preview_meta(session.active_preview),
        "reports": [x for x in (_serialize_report(r) for r in session.reports[-100:]) if x is not None],
        "context_state": _scrub_dict(session.context_state),
    }


def deserialize_session(raw: Dict[str, Any]) -> ConversationSession:
    try:
        mode = AssistantDomainMode(str(raw.get("domain_mode", "auto")))
    except ValueError:
        mode = AssistantDomainMode.AUTO
    return ConversationSession(
        session_id=str(raw["session_id"]),
        title=str(raw.get("title") or "Session"),
        created_at=float(raw.get("created_at", time.time())),
        updated_at=float(raw.get("updated_at", time.time())),
        domain_mode=mode,
        messages=[_deserialize_message(m) for m in (raw.get("messages") or []) if isinstance(m, dict)],
        pending_plan=_deserialize_plan(raw.get("pending_plan")),
        active_form=_deserialize_form(raw.get("active_form")),
        active_preview=_deserialize_preview_meta(raw.get("active_preview")),
        reports=[x for x in (_deserialize_report(r) for r in (raw.get("reports") or [])) if x is not None],
        context_state=dict(raw.get("context_state") or {}),
    )


# ---------------------------------------------------------------------------
# Repository Contract & Atomic Disk Implementation
# ---------------------------------------------------------------------------

class ConversationRepository(ABC):
    """Abstract storage contract keeping ConversationManager decoupled from filesystem details."""

    @abstractmethod
    def save_conversation(self, session: ConversationSession) -> bool:
        ...

    @abstractmethod
    def load_conversation(self, session_id: str) -> Optional[ConversationSession]:
        ...

    @abstractmethod
    def list_conversations(self) -> List[Dict[str, Any]]:
        ...

    @abstractmethod
    def delete_conversation(self, session_id: str) -> bool:
        ...

    @abstractmethod
    def update_conversation(self, session: ConversationSession) -> bool:
        ...

    @abstractmethod
    def migrate_conversation(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        ...


class JsonConversationRepository(ConversationRepository):
    """
    Thread-safe, crash-resilient, schema-versioned JSON repository storing one atomic
    file per conversation plus a `.bak` recovery copy inside `base_dir`.
    """

    def __init__(self, base_dir: Optional[str] = None):
        self.base_dir = os.path.abspath(base_dir or _default_conversations_dir())
        self._lock = threading.RLock()

    def _session_path(self, session_id: str) -> str:
        sid = _sanitize_session_id(session_id)
        os.makedirs(self.base_dir, mode=0o700, exist_ok=True)
        raw_path = os.path.join(self.base_dir, f"{sid}.json")
        return validate_path_confinement(raw_path, self.base_dir)

    def _backup_path(self, session_path: str) -> str:
        return f"{session_path}.bak"

    def migrate_conversation(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        """Upgrade legacy v0 / v1 conversation payloads to CONVERSATION_SCHEMA_VERSION."""
        if not isinstance(payload, dict):
            raise ValueError("Conversation payload must be a JSON object.")
        data = dict(payload)
        version = int(data.get("schema_version") or 0)

        if version < 1:
            # v0 legacy format: plain list of `{role, content/text}` messages without session metadata
            now = time.time()
            data.setdefault("session_id", data.get("id") or "migrated_session")
            data.setdefault("title", "Migrated Session")
            data.setdefault("created_at", now)
            data.setdefault("updated_at", now)
            data.setdefault("domain_mode", AssistantDomainMode.AUTO.value)
            norm_msgs: List[Dict[str, Any]] = []
            for idx, m in enumerate(data.get("messages") or []):
                if not isinstance(m, dict):
                    continue
                norm_msgs.append({
                    "message_id": str(m.get("message_id") or f"mig_{idx}"),
                    "role": str(m.get("role") or "user"),
                    "text": str(m.get("text") if m.get("text") is not None else (m.get("content") or "")),
                    "status": m.get("status"),
                    "plan": m.get("plan"),
                    "timestamp": float(m.get("timestamp", now)),
                    "clarification_form": m.get("clarification_form"),
                    "preview_id": m.get("preview_id"),
                    "report": m.get("report"),
                    "attachment_path": m.get("attachment_path"),
                    "domain_mode": str(m.get("domain_mode") or AssistantDomainMode.AUTO.value),
                })
            data["messages"] = norm_msgs
            data.setdefault("context_state", {})
            data.setdefault("reports", [])
            version = 1

        if version == 1:
            # v1 -> v2: ensure context_state supports pending_clarification, domain_mode exists, scrub secrets
            data.setdefault("domain_mode", AssistantDomainMode.AUTO.value)
            ctx_state = data.get("context_state")
            if not isinstance(ctx_state, dict):
                ctx_state = {}
            ctx_state.setdefault("pending_clarification", None)
            data["context_state"] = _scrub_dict(ctx_state)
            data.setdefault("reports", [])
            data.setdefault("pending_plan", None)
            data.setdefault("active_form", None)
            data.setdefault("active_preview", None)
            version = 2

        data["schema_version"] = CONVERSATION_SCHEMA_VERSION
        return data

    def save_conversation(self, session: ConversationSession) -> bool:
        with self._lock:
            try:
                target = self._session_path(session.session_id)
                bak = self._backup_path(target)
                payload = serialize_session(session)

                # Preserve valid previous version as backup before atomic replace
                if os.path.isfile(target):
                    try:
                        with open(target, "r", encoding="utf-8") as check_fh:
                            json.load(check_fh)
                        shutil.copy2(target, bak)
                    except Exception:
                        pass

                fd, tmp_path = tempfile.mkstemp(prefix=f".conv_{session.session_id}_", suffix=".tmp", dir=self.base_dir)
                try:
                    try:
                        os.chmod(tmp_path, 0o600)
                    except OSError:
                        pass
                    with os.fdopen(fd, "w", encoding="utf-8") as fh:
                        json.dump(payload, fh, indent=2, ensure_ascii=False)
                        fh.flush()
                        os.fsync(fh.fileno())
                    os.replace(tmp_path, target)
                    try:
                        os.chmod(target, 0o600)
                    except OSError:
                        pass
                except Exception:
                    if os.path.exists(tmp_path):
                        try:
                            os.remove(tmp_path)
                        except OSError:
                            pass
                    raise
                return True
            except Exception as exc:
                _LOGGER.warning("Failed to save conversation %r: %s", getattr(session, "session_id", ""), redact_secrets(str(exc)))
                return False

    def update_conversation(self, session: ConversationSession) -> bool:
        session.updated_at = time.time()
        return self.save_conversation(session)

    def _read_and_migrate_file(self, path: str) -> Optional[Dict[str, Any]]:
        with open(path, "r", encoding="utf-8") as fh:
            raw = json.load(fh)
        if not isinstance(raw, dict):
            return None
        orig_ver = int(raw.get("schema_version") or 0)
        migrated = self.migrate_conversation(raw)
        if orig_ver != CONVERSATION_SCHEMA_VERSION:
            migrated["_was_migrated"] = True
        return migrated

    def load_conversation(self, session_id: str) -> Optional[ConversationSession]:
        with self._lock:
            try:
                target = self._session_path(session_id)
            except ValueError:
                return None
            bak = self._backup_path(target)

            data: Optional[Dict[str, Any]] = None
            from_backup = False
            if os.path.isfile(target):
                try:
                    data = self._read_and_migrate_file(target)
                except Exception as exc:
                    _LOGGER.warning("Primary conversation file corrupt (%s): %s", session_id, redact_secrets(str(exc)))
                    data = None

            if data is None and os.path.isfile(bak):
                try:
                    data = self._read_and_migrate_file(bak)
                    from_backup = data is not None
                except Exception:
                    data = None

            if data is None:
                return None

            was_migrated = bool(data.pop("_was_migrated", False))
            if "session_id" not in data:
                data["session_id"] = session_id
            session = deserialize_session(data)
            if was_migrated or from_backup:
                self.save_conversation(session)
            return session

    def list_conversations(self) -> List[Dict[str, Any]]:
        with self._lock:
            if not os.path.isdir(self.base_dir):
                return []
            items: List[Dict[str, Any]] = []
            for fname in sorted(os.listdir(self.base_dir)):
                if not fname.endswith(".json") or fname.startswith("."):
                    continue
                sid = fname[:-5]
                if not _SAFE_SESSION_ID_RE.match(sid):
                    continue
                session = self.load_conversation(sid)
                if session is None:
                    continue
                items.append({
                    "session_id": session.session_id,
                    "title": session.title,
                    "created_at": session.created_at,
                    "updated_at": session.updated_at,
                    "message_count": len(session.messages),
                    "has_pending_clarification": bool(
                        session.active_form is not None
                        or (session.context_state or {}).get("pending_clarification") is not None
                    ),
                    "has_pending_plan": session.pending_plan is not None,
                    "domain_mode": session.domain_mode.value,
                    "schema_version": CONVERSATION_SCHEMA_VERSION,
                })
            items.sort(key=lambda d: (d["updated_at"], d["created_at"]))
            return items

    def delete_conversation(self, session_id: str) -> bool:
        with self._lock:
            try:
                target = self._session_path(session_id)
            except ValueError:
                return False
            bak = self._backup_path(target)
            removed = False
            for p in (target, bak):
                if os.path.isfile(p):
                    try:
                        os.remove(p)
                        removed = True
                    except OSError:
                        pass
            return removed
