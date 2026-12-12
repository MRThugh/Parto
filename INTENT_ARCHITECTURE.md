# Parto Multi-Layer Intent System — Architecture Specification

## Overview

The `parto.intent` subsystem implements an upgraded, backward-compatible **Agentic Creative Assistant** built on a modular **nine-layer bilingual (English / Persian / mixed) pipeline** with an extensible offline knowledge base, a universal clarification form engine, and a decoupled external image generation subsystem (`parto.intent.image_gen`), sitting strictly *above* Parto's Architecture 2.0 `Document -> DocumentController -> Command -> HistoryManager` boundary.

Key architectural guarantees:
1. **Zero UI / Domain Leakage**: Every layer under `parto/intent/` operates on typed dataclasses and enums (`parto/intent/models.py`) with zero PySide6 widget coupling.
2. **100% Offline Deterministic Baseline**: Native intent recognition (`NativeIntentProvider` + `IntentRecognizer` + `OfflineKnowledgeBase`) operates completely offline without network access, API keys, or external services.
3. **Architecture 2.0 Enforcement**: Layer 8 (`ExecutionAdapter`) executes document mutations strictly through `Document`, `DocumentController`, `HistoryManager`, `Canvas`, and `BrushTool`. Every mutating command supports deterministic Undo/Redo and clean-revision tracking.
4. **Transactional Rollback**: Multi-step plans group mutations inside `HistoryManager.transaction()`, rolling back earlier steps atomically on failure or cooperative cancellation (`threading.Event`).
5. **Non-Destructive Generative Workflows**: Image creation, editing, and inpainting (`cap.image.generate`, `cap.image.edit`, `cap.image.inpaint`) never alter the active document directly; generated results enter a staged temporary preview (`ImagePreviewArtifact`) for explicit user approval (**Apply as New Layer**, **Open as New Document**, **Regenerate**, or **Discard**).
6. **Strict Security & Privacy Isolation**:
   - Intent LLM API keys and Image Generation API keys are strictly isolated (`api_key:<provider>` vs `image_gen:<provider>`).
   - Text/command external AI providers receive only sanitized metadata (`width`, `height`, `layer_count`, `layer_names`, `active_layer_index`, `has_selection`), never pixel buffers or local file paths.
   - Sending canvas/layer/mask pixels to an external image generation provider requires `allow_external_image_upload=True` and explicit per-action user consent when `require_pixel_upload_confirmation=True`.

---

## The Nine Layers & Supporting Subsystems

| Layer / Module | Responsibility |
| :--- | :--- |
| **Layer 1: Conversation Manager & Persistence** (`parto/intent/conversation.py`, `parto/intent/persistence.py`) | Coordinates multi-session conversations (`ConversationSession`), maintains `IntentMessage` history, supports `domain_mode` (`auto`, `edit`, `create`, `chat`), handles edit-and-rerun (`edit_and_rerun()`), pending confirmations/clarifications, staged image preview accept/reject/regenerate actions, and worker-safe `prepare_turn()` / main-thread `finalize_turn()`. Backed by `ConversationRepository` / `JsonConversationRepository` (schema v2 with v0/v1 migration, `RLock`, atomic `mkstemp`+`fsync`+`os.replace`, `.bak` recovery, secret scrubbing, and explicit rename/delete). |
| **Layer 2: Language Detection & Input Normalization** (`parto/intent/normalization.py`) | Detects `en`, `fa`, or `mixed`; normalizes Arabic variants and Persian/Arabic numerals (`۰–۹`, `٠–٩`); preserves ZWNJ and compound terms; supports typo tolerance and domain classification while keeping creative image prompts uncorrupted via `creative_prompt`. |
| **Layer 3: Intent Recognition & Knowledge Base** (`parto/intent/recognizer.py`, `parto/intent/knowledge_base.py`) | Deterministic bilingual pattern/synonym/fuzzy recognizer backed by `OfflineKnowledgeBase` (supports custom rules/synonyms at runtime) plus optional `IntentProvider` (`parto/intent/providers/`). Handles multi-intent clauses, confidence gating, and help/creative-domain routing. |
| **Layer 4: Context & Reference Resolution** (`parto/intent/context.py`) | Tracks `active_layer_id`, `last_referenced_layer_id`, `previous_layer_id`, active selection bounds, brush preset/color, and `pending_clarification` per session; resolves singular and plural anaphora (`"it"`, `"all layers"`, `"همه لایه‌ها"`, `"لایه قبلی"`); exports privacy-filtered snapshots (`export_restricted_snapshot`). |
| **Layer 5: Capability Registry** (`parto/intent/registry.py`) | Authoritative extensible catalog of **28 core capabilities** (`cap.document.*`, `cap.history.*`, `cap.layer.*`, `cap.transform.*`, `cap.filter.*`, `cap.adjust.*`, `cap.brush.*`, `cap.view.*`, `cap.selection.*`, `cap.image.*`), supporting dynamic `register()`/`unregister()` for plugins, alias resolution (`resolve_alias()`), schema bounds, and OpenAI JSON tool schemas. |
| **Universal Clarification Engine** (`parto/intent/clarification.py`) | Schema-driven form generator collecting missing/ambiguous parameters via single-step structured forms across 11 typed widgets (`text`, `textarea`, `integer`, `float`, `percentage`, `boolean`, `select`, `radio`, `dimensions`, `color`, `file`), tracking `ParameterProvenance` (`user`, `context`, `default`, `form`). |
| **Layer 6: Action Planning** (`parto/intent/planner.py`) | Compiles recognized intents into a semantic DAG of `PlanStep`s with `depends_on` edges (avoiding false linear chaining across independent sibling operations), deterministic Kahn `topological_sort()`, step count limits (`MAX_PLAN_STEPS`), cycle detection, `use_transaction=True` for multi-step mutations, confirmation flags, and bilingual EN/FA plan summaries. |
| **Layer 7: Permission & Precondition Validation** (`parto/intent/validator.py`) | Enforces capability existence, `AgentPermissions` policies (including `allow_destructive`, `allow_external_image_upload`, `require_pixel_upload_confirmation`), plan DAG acyclicity/step bounds/dependency references, simulated document/layer preconditions, confined/valid reference image files (`is_safe_reference_file`), and parameter schema/range constraints. |
| **Layer 8: Execution Adapter** (`parto/intent/executor.py`) | Runs validated steps in topological DAG order strictly through `Document` / `DocumentController` / `Canvas` / `BrushTool` and `ImageWorkflowCoordinator`. Supports atomic rollback via `document.history.transaction(...)`, non-transactional `PARTIAL` execution with `SKIPPED` dependency propagation, cooperative cancellation (`threading.Event`), and explicit `idempotency_key` deduplication. |
| **Layer 9: Result Verification & Audit** (`parto/intent/verifier.py`) | Captures pre/post `StateSnapshot`s, verifies whether domain state or staged preview artifacts actually changed, checks `PlanExecutionStatus` (`COMPLETED`, `PARTIAL`, `SKIPPED`, `ROLLED_BACK`, `CANCELLED`, `FAILED`), detects unexpected side effects, and logs redacted audit entries via `IntentAuditLogger`. |

---

## Decoupled External Image Generation (`parto/intent/image_gen/`)

- **Providers (`parto/intent/image_gen/providers.py`)**:
  - `NullImageProvider`: Safe default offline fallback returning explicit configuration guidance.
  - `OpenAIImagesProvider`: Supports `generations`, `edits` (multipart mask/image), HTTP header-aware error classification, and connection probing.
  - `GeminiImagenProvider`: Supports Google Gemini / Imagen REST image synthesis with isolated header authentication (`x-goog-api-key`) and explicit rejection of unsupported masked inpaint calls.
  - `Automatic1111LocalProvider`: Supports local Stable Diffusion WebUI (`txt2img` / `img2img` / inpaint) on `localhost`.
- **Binary Validation & Workflow Coordinator (`parto/intent/image_gen/providers.py`, `workflow.py`)**:
  - `validate_image_bytes` / `inspect_image_header` enforce strict structural validation without requiring Pillow (PNG magic, `IHDR`, CRC32 checksums, `IDAT`, `zlib` decompression; JPEG markers/SOF; WEBP headers; MIME match; pixel/dimension bomb limits; plus `Image.verify()` when Pillow is installed).
  - Pure-Python `encode_solid_rgba_png` generates valid PNG previews without Pillow; `ImageWorkflowCoordinator` confines temp previews to staging directories and cleans up rejected/expired files.

---

## Security & UI Thread Safety

- **Prompt, Network & Output Guard (`parto/intent/security.py`, `parto/intent/providers/openai_compatible.py`)**:
  - Blocks prompt-injection patterns and spoofed tool-call tags (`<tool_call>`, `[SYSTEM]`, etc.), redacts secrets across logs and exceptions (`redact_secrets`), and isolates credentials (`api_key:<provider>` vs `image_gen:<provider>`).
  - `OpenAICompatibleProvider.validate_endpoint()` rejects control characters and embedded URL userinfo (`user:pass@`); HTTP reads are bounded (`2 MB` payload / `64 KB` error body), and tool calls are capped (`_MAX_TOOL_CALLS = 12`).
- **Qt Thread Safety & Watchdogs (`parto/ui/panels/intent_chat.py`, `parto/ui/dialogs/ai_settings.py`, `parto/workers/image_worker.py`)**:
  - `prepare_turn()`, provider connection probes, and external HTTP calls execute off the UI thread with tracked worker sets, `task_key`/`_is_busy()` concurrency guards, `QTimer` timeout cancellation watchdogs, and clean `deleteLater` / `closeEvent` shutdown.
  - `finalize_turn()`, inline `_ClarificationFormWidget` submissions, `_ImagePreviewWidget` approvals, session rename/delete persistence updates, and all `Document`/`HistoryManager` commands execute strictly on the Qt main thread.
