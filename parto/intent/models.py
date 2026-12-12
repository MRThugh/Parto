# parto/intent/models.py
"""
Parto Multi-Layer Intent System — Core Data Models & Contracts
Pure Python dataclasses and enums with zero GUI coupling.
Supports dynamic capability schemas, parameter provenance, clarification forms,
multi-session conversations, image preview artifacts, DAG plans, and observability.
Author: Ali Kamrani (MRThugh)
"""

from __future__ import annotations
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Dict, List, Optional, Tuple
import time
import uuid


class IntentStatus(str, Enum):
    """Lifecycle states surfaced to headless callers and Intent Chat UI."""
    RECOGNIZED = "recognized"
    NEEDS_CLARIFICATION = "needs_clarification"
    PROPOSED = "proposed"
    AWAITING_CONFIRMATION = "awaiting_confirmation"
    AWAITING_PREVIEW_DECISION = "awaiting_preview_decision"
    EXECUTING = "executing"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class LanguageCode(str, Enum):
    EN = "en"
    FA = "fa"
    MIXED = "mixed"
    UNKNOWN = "unknown"


class AssistantDomainMode(str, Enum):
    """Unified assistant routing domain."""
    AUTO = "auto"
    CREATE = "create"
    EDIT = "edit"
    CONTROL = "control"


class ExecutionMode(str, Enum):
    """Where / how a capability is executed."""
    OFFLINE = "offline"
    AI_ASSISTED = "ai_assisted"
    EXTERNAL_IMAGE_API = "external_image_api"
    LOCAL_IMAGE_MODEL = "local_image_model"


class ParameterProvenance(str, Enum):
    """Tracks origin of every parameter value for auditability & clarification."""
    USER = "user"
    CONTEXT = "context"
    DEFAULT = "default"
    FORM = "form"


class FieldWidgetType(str, Enum):
    """Dynamic clarification form field types."""
    TEXT = "text"
    NUMBER = "number"
    DROPDOWN = "dropdown"
    RADIO = "radio"
    CHECKBOX = "checkbox"
    TOGGLE = "toggle"
    SLIDER = "slider"
    FILE = "file"
    ASPECT_RATIO = "aspect_ratio"
    RESOLUTION = "resolution"
    COLOR = "color"


class VerificationStatus(str, Enum):
    """Distinguishes exact post-execution verification states."""
    VERIFIED_SUCCESS = "verified_success"
    NO_EFFECT_OBSERVED = "no_effect_observed"
    PARTIAL_EXECUTION = "partial_execution"
    CANCELLED = "cancelled"
    FAILED_ERROR = "failed_error"
    UNVERIFIABLE = "unverifiable"


class PlanExecutionStatus(str, Enum):
    """Lifecycle status of an ActionPlanner ExecutionPlan."""
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    PARTIAL = "partial"
    FAILED = "failed"
    SKIPPED = "skipped"
    ROLLED_BACK = "rolled_back"
    CANCELLED = "cancelled"


@dataclass(frozen=True)
class CapabilityParameter:
    name: str
    param_type: str  # "int", "float", "str", "bool", "color", "rect", "file"
    required: bool = False
    default: Any = None
    min_value: Optional[float] = None
    max_value: Optional[float] = None
    choices: Optional[Tuple[Any, ...]] = None
    description: str = ""
    # Extended schema metadata for dynamic forms & intelligent defaults
    title_en: str = ""
    title_fa: str = ""
    description_fa: str = ""
    widget_type: Optional[str] = None
    step: Optional[float] = None
    unit: str = ""
    placeholder_en: str = ""
    placeholder_fa: str = ""
    choices_labels: Optional[Dict[str, Tuple[str, str]]] = None
    prompt_when_missing: bool = False
    advanced: bool = False

    def effective_widget_type(self) -> FieldWidgetType:
        if self.widget_type:
            try:
                return FieldWidgetType(self.widget_type)
            except ValueError:
                pass
        if self.param_type == "bool":
            return FieldWidgetType.TOGGLE
        if self.param_type == "color":
            return FieldWidgetType.COLOR
        if self.param_type == "file":
            return FieldWidgetType.FILE
        if self.choices:
            return FieldWidgetType.RADIO if len(self.choices) <= 4 else FieldWidgetType.DROPDOWN
        if self.param_type in ("int", "float"):
            if self.min_value is not None and self.max_value is not None and (self.max_value - self.min_value) <= 500:
                return FieldWidgetType.SLIDER
            return FieldWidgetType.NUMBER
        return FieldWidgetType.TEXT

    def to_json_schema(self) -> Dict[str, Any]:
        type_map = {
            "int": "integer",
            "float": "number",
            "bool": "boolean",
            "str": "string",
            "color": "string",
            "rect": "array",
            "file": "string",
        }
        schema: Dict[str, Any] = {
            "type": type_map.get(self.param_type, "string"),
            "description": self.description or self.name,
        }
        if self.min_value is not None:
            schema["minimum"] = self.min_value
        if self.max_value is not None:
            schema["maximum"] = self.max_value
        if self.choices:
            schema["enum"] = list(self.choices)
        if self.param_type == "rect":
            schema["items"] = {"type": "integer"}
            schema["minItems"] = 4
            schema["maxItems"] = 4
        return schema


@dataclass(frozen=True)
class CapabilityDefinition:
    capability_id: str
    category: str  # "document", "history", "layer", "transform", "filter", "adjust", "brush", "view", "selection", "image_gen"
    title_en: str
    title_fa: str
    description: str
    parameters: Tuple[CapabilityParameter, ...] = ()
    requires_document: bool = True
    requires_active_layer: bool = False
    is_destructive: bool = False
    is_reversible: bool = True
    requires_confirmation: bool = False
    action_id: Optional[str] = None
    # Dynamic registry extensions
    description_fa: str = ""
    aliases_en: Tuple[str, ...] = ()
    aliases_fa: Tuple[str, ...] = ()
    supported_languages: Tuple[str, ...] = ("en", "fa")
    preconditions: Tuple[str, ...] = ()
    permission_requirements: Tuple[str, ...] = ()
    execution_modes: Tuple[str, ...] = (ExecutionMode.OFFLINE.value,)
    verification_strategy: str = "state_diff"  # "state_diff" | "step_result" | "preview_artifact" | "read_only"
    domain_mode: str = AssistantDomainMode.CONTROL.value
    idempotent: bool = False

    def required_parameters(self) -> Tuple[CapabilityParameter, ...]:
        return tuple(p for p in self.parameters if p.required)

    def optional_parameters(self) -> Tuple[CapabilityParameter, ...]:
        return tuple(p for p in self.parameters if not p.required)

    def default_values(self) -> Dict[str, Any]:
        return {p.name: p.default for p in self.parameters if p.default is not None}

    def to_tool_schema(self) -> Dict[str, Any]:
        """Export OpenAI-compatible function tool schema for optional AI provider."""
        props: Dict[str, Any] = {}
        required: List[str] = []
        for param in self.parameters:
            props[param.name] = param.to_json_schema()
            if param.required:
                required.append(param.name)
        return {
            "type": "function",
            "function": {
                "name": self.capability_id.replace(".", "__"),
                "description": self.description,
                "parameters": {
                    "type": "object",
                    "properties": props,
                    "required": required,
                    "additionalProperties": False,
                },
            },
        }


@dataclass
class NormalizedInput:
    raw_text: str
    normalized_text: str
    language: LanguageCode
    tokens: List[str] = field(default_factory=list)
    numbers: List[float] = field(default_factory=list)
    dimensions: Optional[Tuple[int, int]] = None
    percentages: List[float] = field(default_factory=list)
    clauses: List[str] = field(default_factory=list)
    # Extended normalization metadata
    aspect_ratio: Optional[str] = None
    preserved_prompt: str = ""
    typo_corrections: Dict[str, str] = field(default_factory=dict)
    detected_domain: AssistantDomainMode = AssistantDomainMode.AUTO


@dataclass
class RecognizedIntent:
    capability_id: str
    params: Dict[str, Any] = field(default_factory=dict)
    confidence: float = 1.0
    source_clause: str = ""
    needs_clarification: bool = False
    clarification_en: str = ""
    clarification_fa: str = ""
    anaphora_target: bool = False
    anaphora_kind: Optional[str] = None  # "active" | "last_referenced" | "previous" | "top" | "bottom" | "all"
    explanation_en: str = ""
    explanation_fa: str = ""
    is_unsupported: bool = False
    param_provenance: Dict[str, str] = field(default_factory=dict)
    alternatives: List[Tuple[str, float]] = field(default_factory=list)
    domain_mode: str = AssistantDomainMode.CONTROL.value


@dataclass
class FormFieldOption:
    value: Any
    label_en: str
    label_fa: str


@dataclass
class FormFieldSpec:
    name: str
    widget_type: FieldWidgetType
    label_en: str
    label_fa: str
    required: bool = False
    value: Any = None
    default_value: Any = None
    provenance: ParameterProvenance = ParameterProvenance.DEFAULT
    options: List[FormFieldOption] = field(default_factory=list)
    min_value: Optional[float] = None
    max_value: Optional[float] = None
    step: Optional[float] = None
    unit: str = ""
    placeholder_en: str = ""
    placeholder_fa: str = ""
    help_en: str = ""
    help_fa: str = ""
    allow_custom: bool = True


@dataclass
class ClarificationForm:
    """Single unified dynamic form produced by UniversalClarificationEngine."""
    form_id: str = field(default_factory=lambda: uuid.uuid4().hex[:10])
    capability_id: str = ""
    title_en: str = ""
    title_fa: str = ""
    description_en: str = ""
    description_fa: str = ""
    fields: List[FormFieldSpec] = field(default_factory=list)
    prefilled_params: Dict[str, Any] = field(default_factory=dict)
    param_provenance: Dict[str, str] = field(default_factory=dict)
    source_intent: Optional[RecognizedIntent] = None
    pending_intents: List[RecognizedIntent] = field(default_factory=list)
    target_intent_index: int = 0
    is_ambiguity_choice: bool = False


@dataclass
class FormSubmission:
    form_id: str
    capability_id: str
    values: Dict[str, Any]
    cancelled: bool = False


@dataclass
class ConversationContext:
    has_document: bool = False
    width: int = 0
    height: int = 0
    layer_count: int = 0
    active_layer_index: int = -1
    active_layer_id: Optional[str] = None
    active_layer_name: Optional[str] = None
    layer_names: List[str] = field(default_factory=list)
    can_undo: bool = False
    can_redo: bool = False
    last_referenced_layer_id: Optional[str] = None
    last_referenced_layer_name: Optional[str] = None
    previous_layer_id: Optional[str] = None
    previous_layer_name: Optional[str] = None
    last_capability_id: Optional[str] = None
    brush_size: Optional[int] = None
    brush_opacity: Optional[float] = None
    zoom_factor: float = 1.0
    # Extended context state
    has_selection: bool = False
    selection_state: Optional[Any] = None
    last_prompt: Optional[str] = None
    last_style: Optional[str] = None
    last_aspect_ratio: Optional[str] = None
    last_generated_preview_id: Optional[str] = None
    recent_layer_ids: List[str] = field(default_factory=list)
    last_params: Dict[str, Any] = field(default_factory=dict)


@dataclass
class PlanStep:
    step_id: str
    capability_id: str
    params: Dict[str, Any] = field(default_factory=dict)
    description_en: str = ""
    description_fa: str = ""
    depends_on: List[str] = field(default_factory=list)
    requires_confirmation: bool = False
    status: PlanExecutionStatus = PlanExecutionStatus.PENDING
    param_provenance: Dict[str, str] = field(default_factory=dict)
    idempotent: bool = False
    idempotency_key: str = ""
    is_critical: bool = True


@dataclass
class ExecutionPlan:
    plan_id: str = field(default_factory=lambda: uuid.uuid4().hex[:10])
    steps: List[PlanStep] = field(default_factory=list)
    use_transaction: bool = False
    requires_confirmation: bool = False
    confirmation_reasons: List[str] = field(default_factory=list)
    summary_en: str = ""
    summary_fa: str = ""
    language: LanguageCode = LanguageCode.EN
    provider_name: str = "native"
    status: PlanExecutionStatus = PlanExecutionStatus.PENDING
    domain_mode: str = AssistantDomainMode.CONTROL.value
    original_request: str = ""
    resolved_intents: List[RecognizedIntent] = field(default_factory=list)
    preconditions: List[str] = field(default_factory=list)
    permission_requirements: List[str] = field(default_factory=list)
    rollback_strategy: str = "none"
    verification_strategy: str = "state_diff"
    idempotency_key: str = ""


@dataclass
class ValidationResult:
    valid: bool
    errors_en: List[str] = field(default_factory=list)
    errors_fa: List[str] = field(default_factory=list)
    requires_confirmation: bool = False
    confirmation_reasons_en: List[str] = field(default_factory=list)
    confirmation_reasons_fa: List[str] = field(default_factory=list)
    requires_upload_consent: bool = False
    upload_disclosure_en: str = ""
    upload_disclosure_fa: str = ""


@dataclass
class StepExecutionResult:
    step_id: str
    capability_id: str
    success: bool
    message_en: str = ""
    message_fa: str = ""
    data: Dict[str, Any] = field(default_factory=dict)


@dataclass
class ImagePreviewArtifact:
    """Non-destructive generated/edited image preview awaiting user acceptance."""
    preview_id: str = field(default_factory=lambda: uuid.uuid4().hex[:10])
    mode: str = "create"  # "create" | "edit" | "inpaint"
    prompt: str = ""
    style: str = ""
    width: int = 0
    height: int = 0
    aspect_ratio: str = "1:1"
    provider_id: str = ""
    model: str = ""
    image_bytes: bytes = b""
    image_format: str = "png"
    temp_path: Optional[str] = None
    source_layer_name: Optional[str] = None
    used_mask: bool = False
    recommended_target: str = "new_layer"  # "new_layer" | "new_document"
    created_at: float = field(default_factory=time.time)
    accepted: bool = False
    rejected: bool = False


@dataclass
class PlanExecutionReport:
    """Structured observability report for every planned/executed turn."""
    report_id: str = field(default_factory=lambda: uuid.uuid4().hex[:10])
    requested_intent: str = ""
    resolved_capabilities: List[str] = field(default_factory=list)
    extracted_params: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    param_provenance: Dict[str, Dict[str, str]] = field(default_factory=dict)
    validation_valid: bool = True
    validation_errors: List[str] = field(default_factory=list)
    execution_steps: List[Dict[str, Any]] = field(default_factory=list)
    execution_status: str = PlanExecutionStatus.PENDING.value
    verification_status: str = VerificationStatus.UNVERIFIABLE.value
    error_details: Optional[str] = None
    provider_info: Dict[str, Any] = field(default_factory=dict)
    timestamp: float = field(default_factory=time.time)


@dataclass
class ExecutionOutcome:
    status: IntentStatus
    plan: Optional[ExecutionPlan] = None
    step_results: List[StepExecutionResult] = field(default_factory=list)
    verified: bool = False
    rolled_back: bool = False
    message_en: str = ""
    message_fa: str = ""
    clarification_en: str = ""
    clarification_fa: str = ""
    can_undo: bool = False
    # Extended agentic fields
    clarification_form: Optional[ClarificationForm] = None
    preview_artifact: Optional[ImagePreviewArtifact] = None
    verification_status: VerificationStatus = VerificationStatus.UNVERIFIABLE
    report: Optional[PlanExecutionReport] = None
    suggestions_en: List[str] = field(default_factory=list)
    suggestions_fa: List[str] = field(default_factory=list)

    def localized_message(self, locale_id: str = "en") -> str:
        if locale_id.startswith("fa"):
            return self.message_fa or self.clarification_fa or self.message_en
        return self.message_en or self.clarification_en or self.message_fa


@dataclass
class IntentMessage:
    message_id: str = field(default_factory=lambda: uuid.uuid4().hex[:10])
    role: str = "user"  # "user" | "assistant" | "system"
    text: str = ""
    status: Optional[IntentStatus] = None
    plan: Optional[ExecutionPlan] = None
    timestamp: float = field(default_factory=time.time)
    clarification_form: Optional[ClarificationForm] = None
    preview_id: Optional[str] = None
    report: Optional[PlanExecutionReport] = None
    attachment_path: Optional[str] = None
    domain_mode: str = AssistantDomainMode.AUTO.value


@dataclass
class ConversationSession:
    """Isolated multi-turn session state allowing switching & restoring conversations."""
    session_id: str = field(default_factory=lambda: uuid.uuid4().hex[:10])
    title: str = "New Session"
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    domain_mode: AssistantDomainMode = AssistantDomainMode.AUTO
    messages: List[IntentMessage] = field(default_factory=list)
    pending_plan: Optional[ExecutionPlan] = None
    active_form: Optional[ClarificationForm] = None
    active_preview: Optional[ImagePreviewArtifact] = None
    reports: List[PlanExecutionReport] = field(default_factory=list)
    context_state: Dict[str, Any] = field(default_factory=dict)


@dataclass
class AgentPermissions:
    """User-configurable runtime permissions governing what intent plans can run."""
    allow_layer_ops: bool = True
    allow_transforms: bool = True
    allow_filters: bool = True
    allow_adjustments: bool = True
    allow_brush_ops: bool = True
    allow_destructive: bool = True
    require_confirmation_for_destructive: bool = True
    allow_document_reset: bool = True
    allow_image_generation: bool = True
    allow_external_image_upload: bool = True
    require_pixel_upload_confirmation: bool = True

    def is_category_allowed(self, category: str) -> bool:
        mapping = {
            "layer": self.allow_layer_ops,
            "transform": self.allow_transforms,
            "filter": self.allow_filters,
            "adjust": self.allow_adjustments,
            "brush": self.allow_brush_ops,
            "document": self.allow_document_reset,
            "image_gen": self.allow_image_generation,
        }
        return mapping.get(category, True)


CapabilityHandler = Callable[[PlanStep, Any, Optional[Any], Optional[Any]], StepExecutionResult]
