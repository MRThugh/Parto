# parto/intent/models.py
"""
Parto Multi-Layer Intent System — Core Data Models & Contracts
Pure Python dataclasses and enums with zero GUI coupling.
Author: Ali Kamrani (MRThugh)
"""

from __future__ import annotations
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional, Tuple
import time
import uuid


class IntentStatus(str, Enum):
    """Lifecycle states surfaced to headless callers and Intent Chat UI."""
    RECOGNIZED = "recognized"
    NEEDS_CLARIFICATION = "needs_clarification"
    PROPOSED = "proposed"
    AWAITING_CONFIRMATION = "awaiting_confirmation"
    EXECUTING = "executing"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class LanguageCode(str, Enum):
    EN = "en"
    FA = "fa"
    MIXED = "mixed"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class CapabilityParameter:
    name: str
    param_type: str  # "int", "float", "str", "bool", "color", "rect"
    required: bool = False
    default: Any = None
    min_value: Optional[float] = None
    max_value: Optional[float] = None
    choices: Optional[Tuple[Any, ...]] = None
    description: str = ""

    def to_json_schema(self) -> Dict[str, Any]:
        type_map = {
            "int": "integer",
            "float": "number",
            "bool": "boolean",
            "str": "string",
            "color": "string",
            "rect": "array",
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
    category: str  # "document", "history", "layer", "transform", "filter", "adjust", "brush", "view", "selection"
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
    anaphora_kind: Optional[str] = None  # "active" | "last_referenced" | "previous" | "top" | "bottom"
    explanation_en: str = ""
    explanation_fa: str = ""
    is_unsupported: bool = False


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


@dataclass
class PlanStep:
    step_id: str
    capability_id: str
    params: Dict[str, Any] = field(default_factory=dict)
    description_en: str = ""
    description_fa: str = ""
    depends_on: List[str] = field(default_factory=list)
    requires_confirmation: bool = False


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


@dataclass
class ValidationResult:
    valid: bool
    errors_en: List[str] = field(default_factory=list)
    errors_fa: List[str] = field(default_factory=list)
    requires_confirmation: bool = False
    confirmation_reasons_en: List[str] = field(default_factory=list)
    confirmation_reasons_fa: List[str] = field(default_factory=list)


@dataclass
class StepExecutionResult:
    step_id: str
    capability_id: str
    success: bool
    message_en: str = ""
    message_fa: str = ""
    data: Dict[str, Any] = field(default_factory=dict)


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

    def is_category_allowed(self, category: str) -> bool:
        mapping = {
            "layer": self.allow_layer_ops,
            "transform": self.allow_transforms,
            "filter": self.allow_filters,
            "adjust": self.allow_adjustments,
            "brush": self.allow_brush_ops,
            "document": self.allow_document_reset,
        }
        return mapping.get(category, True)
