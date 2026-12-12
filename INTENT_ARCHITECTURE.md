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
| **Layer 1: Conversation Manager** (`parto/intent/conversation.py`) | Coordinates multi-session conversations (`ConversationSession`), maintains `IntentMessage` history, supports `domain_mode` (`auto`, `edit`, `create`, `chat`), handles edit-and-rerun (`edit_and_rerun()`), pending confirmations/clarifications, staged image preview accept/reject/regenerate actions, and worker-safe `prepare_turn()` / main-thread `finalize_turn()`. |
| **Layer 2: Language Detection & Input Normalization** (`parto/intent/normalization.py`) | Detects `en`, `fa`, or `mixed`; normalizes Arabic variants and Persian/Arabic numerals (`۰–۹`, `٠–٩`); preserves ZWNJ and compound terms; supports typo tolerance and domain classification while keeping creative image prompts uncorrupted via `creative_prompt`. |
| **Layer 3: Intent Recognition & Knowledge Base** (`parto/intent/recognizer.py`, `parto/intent/knowledge_base.py`) | Deterministic bilingual pattern/synonym/fuzzy recognizer backed by `OfflineKnowledgeBase` (supports custom rules/synonyms at runtime) plus optional `IntentProvider` (`parto/intent/providers/`). Handles multi-intent clauses, confidence gating, and help/creative-domain routing. |
| **Layer 4: Context & Reference Resolution** (`parto/intent/context.py`) | Tracks `active_layer_id`, `last_referenced_layer_id`, `previous_layer_id`, active selection bounds, brush preset/color, and `pending_clarification` per session; resolves singular and plural anaphora (`"it"`, `"all layers"`, `"همه لایه‌ها"`, `"لایه قبلی"`); exports privacy-filtered snapshots (`export_restricted_snapshot`). |
| **Layer 5: Capability Registry** (`parto/intent/registry.py`) | Authoritative extensible catalog of **28 core capabilities** (`cap.document.*`, `cap.history.*`, `cap.layer.*`, `cap.transform.*`, `cap.filter.*`, `cap.adjust.*`, `cap.brush.*`, `cap.view.*`, `cap.selection.*`, `cap.image.*`), supporting dynamic `register()`/`unregister()` for plugins, alias resolution (`resolve_alias()`), schema bounds, and OpenAI JSON tool schemas. |
| **Universal Clarification Engine** (`parto/intent/clarification.py`) | Schema-driven form generator collecting missing/ambiguous parameters via single-step structured forms across 11 typed widgets (`text`, `textarea`, `integer`, `float`, `percentage`, `boolean`, `select`, `radio`, `dimensions`, `color`, `file`), tracking `ParameterProvenance` (`user`, `context`, `default`, `form`). |
| **Layer 6: Action Planning** (`parto/intent/planner.py`) | Compiles recognized intents into an ordered DAG of `PlanStep`s with `depends_on` edges, step count limits, cycle detection, `use_transaction=True` for multi-step mutations, confirmation flags, and bilingual EN/FA plan summaries. |
| **Layer 7: Permission & Precondition Validation** (`parto/intent/validator.py`) | Enforces capability existence, `AgentPermissions` policies (including `allow_destructive`, `allow_external_image_upload`, `require_pixel_upload_confirmation`), plan DAG acyclicity/step bounds, simulated document/layer preconditions, reference file existence, and parameter schema/range constraints. |
| **Layer 8: Execution Adapter** (`parto/intent/executor.py`) | Runs validated steps strictly through `Document` / `DocumentController` / `Canvas` / `BrushTool` and `ImageWorkflowCoordinator`, wrapping transactional mutations in `document.history.transaction(...)` with cooperative cancellation (`threading.Event`). |
| **Layer 9: Result Verification & Audit** (`parto/intent/verifier.py`) | Captures pre/post `StateSnapshot`s, verifies whether domain state or staged preview artifacts actually changed, detects unexpected side effects, builds structured `VerificationReport`s, and redacts secrets cleanly. |

---

## Decoupled External Image Generation (`parto/intent/image_gen/`)

- **Providers (`parto/intent/image_gen/providers.py`)**:
  - `NullImageProvider`: Safe default offline fallback returning explicit configuration guidance.
  - `OpenAIImagesProvider`: Supports `generations`, `edits` (multipart mask/image), HTTP header-aware error classification, and connection probing.
  - `GeminiImagenProvider`: Supports Google Gemini / Imagen REST image synthesis with isolated header authentication (`x-goog-api-key`).
  - `Automatic1111LocalProvider`: Supports local Stable Diffusion WebUI (`txt2img` / `img2img` / inpaint) on `localhost`.
- **Workflow Coordinator (`parto/intent/image_gen/workflow.py`)**:
  - Isolates output files into temporary app staging storage, validates image magic headers and pixel dimensions (`inspect_image_header`), prevents unsafe external uploads unless explicitly permitted, and handles deterministic cleanup on reject or session disposal.

---

## Security & UI Thread Safety

- **Prompt & Output Guard (`parto/intent/security.py`)**: Blocks prompt-injection patterns and spoofed tool-call tags (`<tool_call>`, `[SYSTEM]`, etc.), sanitizes exceptions (`_redact_secrets`), and enforces per-provider `CredentialStore` isolation (`api_key:<provider>` vs `image_gen:<provider>`).
- **Qt Thread Safety (`parto/ui/panels/intent_chat.py`, `parto/ui/dialogs/ai_settings.py`)**:
  - `prepare_turn()`, provider connection tests, and external HTTP calls execute off the UI thread (`QThread`) so canvas rendering stays responsive.
  - `finalize_turn()`, inline `_ClarificationFormWidget` submissions, `_ImagePreviewWidget` approval actions, and all `Document`/`HistoryManager` commands execute strictly on the Qt main thread.
