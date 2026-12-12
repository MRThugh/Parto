# Parto Multi-Layer Intent System — Architecture Specification

## Overview

The `parto.intent` subsystem introduces a decoupled **nine-layer bilingual (English / Persian / mixed) intent processing architecture** engineered to sit strictly *above* Parto's Architecture 2.0 `Document -> DocumentController -> Command -> HistoryManager` boundary.

Key guarantees:
1. **Zero UI / Domain Leakage**: Every layer under `parto/intent/` operates on typed models (`parto/intent/models.py`) with zero PySide6 widget coupling.
2. **100% Offline Deterministic Baseline**: Native intent recognition operates completely offline without network access, API keys, or external services.
3. **Architecture 2.0 Enforcement**: Layer 8 (`ExecutionAdapter`) executes operations exclusively through `Document`, `DocumentController`, `HistoryManager`, `Canvas`, and `BrushTool`. Every mutating command supports deterministic Undo/Redo and clean-revision tracking.
4. **Transactional Rollback**: Multi-step plans group mutations inside `HistoryManager.transaction()`, rolling back all earlier steps atomically on step failure or user cancellation.
5. **Security & Privacy**: `CapabilityRegistry` exposes only typed, bounded Parto capabilities—no shell commands, filesystem traversal, or arbitrary code execution. When an optional External AI Provider is enabled, only restricted metadata (`width`, `height`, `layer_count`, `layer_names`, `active_layer_index`) is shared, never image pixel buffers or file paths.

---

## The Nine Layers

| Layer | Module | Responsibility |
| :--- | :--- | :--- |
| **Layer 1: Conversation Manager** | `parto/intent/conversation.py` | Coordinates turns, maintains message history (`IntentMessage`), tracks pending clarifications/confirmations, exposes two-phase `prepare_turn()` (worker-thread safe) and `finalize_turn()` (main-thread safe). |
| **Layer 2: Language Detection & Input Normalization** | `parto/intent/normalization.py` | Detects `en`, `fa`, or `mixed`; normalizes Arabic character variants (`ي`→`ی`, `ك`→`ک`, `ة`→`ه`, ZWNJ); converts Persian/Arabic digits (`۰–۹`, `٠–٩`) to ASCII; parses dimensions (`1280x720`, `۸۰۰ در ۶۰۰`), percentages, and multi-step clauses while preserving Persian compound expressions (`سیاه و سفید`). |
| **Layer 3: Intent Recognition** | `parto/intent/recognizer.py` | Deterministic bilingual rule + entity recognizer (Native mode) or pluggable `IntentProvider` (`parto/intent/providers/`). Maps natural language strictly onto registered capability IDs or triggers clarification when parameters are missing. |
| **Layer 4: Context & Reference Resolution** | `parto/intent/context.py` | Builds read-only `ConversationContext` snapshots; resolves anaphora (`"that layer"`, `"همون لایه"`, `"شفافیتش"`) using `last_referenced_layer_id`; detects ambiguous duplicate layer names and asks targeted clarification; exports privacy-filtered snapshots (`export_restricted_snapshot`). |
| **Layer 5: Capability Registry** | `parto/intent/registry.py` | Authoritative catalog of 24 typed Parto capabilities (`cap.*`), complete with parameter schemas (`CapabilityParameter`), bounds, choices, destructiveness flags, confirmation metadata, and OpenAI JSON tool definitions (`to_tool_schema`). |
| **Layer 6: Action Planning** | `parto/intent/planner.py` | Compiles `List[RecognizedIntent]` into an ordered `ExecutionPlan` of `PlanStep`s with explicit dependencies (`depends_on`), sets `use_transaction=True` for multi-step mutations, computes confirmation requirements, and generates localized EN/FA plan summaries. |
| **Layer 7: Permission & Precondition Validation** | `parto/intent/validator.py` | Validates step capability existence, user `AgentPermissions` policy toggles, simulated multi-step virtual document/layer preconditions (e.g. minimum layers, crop intersection, undo availability), and strict parameter types/ranges before any execution occurs. |
| **Layer 8: Execution Adapter** | `parto/intent/executor.py` | Executes validated steps strictly via `Document` / `DocumentController` / `Canvas` / `BrushTool` and wraps transactional multi-step plans in `document.history.transaction(...)` with cooperative `threading.Event` cancellation checks. |
| **Layer 9: Result Verification & Response Formatter** | `parto/intent/verifier.py` | Captures pre/post `StateSnapshot`s, verifies actual domain mutations occurred (never reporting false success), and formats localized EN/FA `ExecutionOutcome` messages and `can_undo` metadata. |

---

## Optional External AI Provider & Security Boundary

- **Dual-Mode Engine (`parto/intent/providers/`)**:
  - `NativeIntentProvider`: Always available offline; wraps `IntentRecognizer`.
  - `OpenAICompatibleProvider`: Optional HTTP client using Python stdlib `urllib.request`. Maps registered capabilities to OpenAI function tool schemas and validates every returned tool call through Layers 4, 6, 7, 8, and 9. Unregistered tools or invalid arguments are rejected before reaching the document.
- **Credential Isolation (`parto/intent/security.py`)**:
  - API keys are never written to plain `settings.json` or logs. `CredentialStore` uses OS keyring when installed and falls back to an isolated `0o600` credentials store with secret masking in UI and audit logs.
- **UI Thread Safety (`parto/ui/panels/intent_chat.py`)**:
  - `prepare_turn()` runs off the Qt UI thread (`QThread`) so HTTP latency or recognition never freezes the canvas.
  - `finalize_turn()`, confirmation execution, and all `Document` / `HistoryManager` mutations execute strictly on the Qt main thread.
