# PARTO ARCHITECTURE SPECIFICATION 2.0

**Author & Project Owner:** Ali Kamrani (MRThugh)  
**System:** Parto (پرتو) — Lightweight Desktop Image Editor  
**Declared Package Version:** 0.3.1  
**Active Release Line:** v0.4.0 (In Development)  
**Status:** Architecture 2.0 Finalized in v0.3.1; Localization Core Implemented for v0.4.0 (Unit-Verified, Integration Verification Pending)  

```text
PARTO ARCHITECTURE SPECIFICATION
Action + Command + History Architecture 2.0: FINALIZED (v0.3.1)
Localization Core Architecture: IMPLEMENTED / INTEGRATION PENDING (v0.4.0)
```

---

## 1. Executive Summary

Parto Architecture 2.0 establishes a decoupled, predictable, and fully reversible interaction model.
It strictly enforces the separation of concerns:

> **UI triggers Actions. Actions coordinate Commands. Commands modify Domain state. History tracks reversible Commands.**

```text
USER INTERFACE (Mouse / Keyboard / Menu / Toolbar / Command Palette / Dock)
                                   │
                                   ↓
                         ACTION SUBSYSTEM
                    (Action / ActionRegistry)
                                   │
                                   ↓
                       CONTROLLER / FAÇADE
                (DocumentController / BrushController)
                                   │
                                   ↓
                         COMMAND SUBSYSTEM
              (Reversible Domain Commands & Transactions)
                                   │
                                   ↓
                           DOMAIN MODEL
              (Document / LayerStack / Layer / BrushEngine)
                                   │
                                   ↓
                         HISTORY SUBSYSTEM
                (HistoryManager / Undo & Redo Stacks)
```

---

## 2. Core Subsystems

### 2.1 Action Subsystem (`parto/actions/`)

An **Action** represents *what the user intends to do*. It is completely decoupled from Qt widgets, GUI layouts, and low-level pixel manipulation.

* **Action (`parto/actions/action.py`)**:
  * `id`: Stable, dotted global identifier (e.g. `document.save`, `layer.create`, `brush.activate`).
  * `name`: User-facing label (e.g. "Save", "New Layer").
  * `description`: Contextual tooltip or status text.
  * `category`: Categorization (`File`, `Edit`, `View`, `Layer`, `Brush`, `Transform`, `Filter`, `Help`).
  * `default_shortcut`: Baseline key combination (e.g. `Ctrl+S`, `Ctrl+Shift+N`).
  * `shortcut`: Active key combination synced with `ShortcutManager`.
  * `icon_name`: Vector icon key.
  * `checkable` & `checked`: Toggleable state representation.
  * `contexts`: Permitted execution scopes (`GLOBAL`, `CANVAS`, `BRUSH`, `LAYERS`, `TEXT_INPUT`, `DIALOG`).
  * `is_enabled(context)`: Pure evaluation function determining availability.
  * `execute(context)`: Triggers controllers or domain operations.

* **ActionRegistry (`parto/actions/registry.py`)**:
  * Central repository of all available application actions.
  * Supports alias mappings for backward compatibility (e.g. `file_save` → `document.save`, `edit_undo` → `history.undo`).
  * Provides fuzzy/substring searching for Command Palette filtering.

* **ActionContext & ActionContextManager (`parto/actions/context.py`)**:
  * Evaluates current execution scope and injects domain references (`document`, `window`, `canvas`, `active_tool`) without coupling Actions to widget layout.

* **ActionManager (`parto/actions/manager.py`)**:
  * Generates and synchronizes `QAction` objects with menus, toolbars, and `ShortcutManager`.

---

### 2.2 Shortcut Subsystem (`parto/shortcuts/`)

Shortcuts target Action IDs, rather than directly referencing widget callbacks:

```text
Keyboard Event → ShortcutManager → Action ID → Action → Controller / Command
```

* Retains deterministic conflict resolution policies:
  * `track`: Default logging and dual tracking for discovery dialogs.
  * `override`: Overrides previous assignment and clears colliding actions.
  * `reject`: Raises explicit conflict errors.
* Resolves legacy shortcut IDs to canonical Action IDs transparently.

---

### 2.3 Command Subsystem (`parto/commands/`)

A **Command** represents *a reversible domain mutation that alters document or layer state*. Commands operate purely against domain models and never manipulate GUI widgets directly.

* **Command Contract (`parto/commands/base.py`)**:
  * `id`: Semantic identifier.
  * `name`: Human-readable description displayed in Undo/Redo labels (e.g. `"Add Layer 2"`, `"Brush Stroke (15px)"`).
  * `execute()`: Initial state execution.
  * `undo()`: Reverses domain state to prior state.
  * `redo()`: Re-applies domain state.
  * `can_execute() -> bool`: Precondition validation.
  * `can_merge(other: Command) -> bool`: Coalescing detection.
  * `merge_with(other: Command) -> bool`: State merging for continuous inputs.

* **Domain Commands**:
  * `CreateLayerCommand`: Inserts layer at target index. Reverses by removing.
  * `DeleteLayerCommand`: Removes layer with index restoration on undo.
  * `DuplicateLayerCommand`: Duplicates active layer.
  * `MoveLayerCommand`: Reorders layers safely.
  * `MergeDownCommand`: Merges upper layer into lower layer with non-destructive layer backups.
  * `ChangeLayerOpacityCommand`: Merges continuous slider adjustments into a single history entry.
  * `ToggleLayerVisibilityCommand`: Toggles layer rendering visibility.
  * `RenameLayerCommand`: Renames layer metadata.
  * `PaintStrokeCommand`: Memory-safe raster stroke undo/redo capturing solely the affected layer's image buffer.
  * `RotateCommand`, `FlipCommand`, `ResizeCommand`, `CropCommand`: Geometric canvas transformations with offset-aware layer handling.
  * `ApplyFilterCommand`, `ColorAdjustmentsCommand`, `RemoveBackgroundCommand`: Photographic filter mutations.
  * `SelectAllCommand`, `DeselectCommand`, `InvertSelectionCommand`: Selection region state management.

---

### 2.4 History Subsystem (`parto/history/`)

* **HistoryManager (`parto/history/manager.py`)**:
  * Standardized entry point: `history.execute(command)`.
  * Validates preconditions via `can_execute()`.
  * Merges consecutive commands if `can_merge()` is True.
  * Manages undo stack, redo stack, and revision indices.
  * Tracks dirty state accurately through clean revision markers (`is_clean`, `set_clean`).

* **Transaction Architecture (`parto/commands/compound.py`)**:
  * `history.begin_transaction(name)`
  * `history.commit_transaction() -> bool`
  * `history.rollback_transaction() -> bool`
  * `with history.transaction("Name"):` context manager.
  * Groups complex multi-step user workflows (e.g. multi-layer batch transforms or composite filter pipelines) into one atomic `TransactionCommand`.
  * Nest-safe: inner transactions nest into outer transaction scope.
  * Exception-safe: rolling back a transaction unrolls all intermediate changes in reverse order, leaving no partial state behind.

---

## 3. Architecture Interaction Diagram

```text
┌─────────────────────────────────────────────────────────────┐
│                      USER INTERFACE                         │
│  [Menu Item]    [Toolbar Button]   [Shortcut]   [Palette]   │
└───────┬─────────────────┬───────────────┬────────────┬──────┘
        │                 │               │            │
        └─────────────────┼───────────────┼────────────┘
                          ↓
               ┌──────────────────────┐
               │    ActionRegistry    │
               │   Action.execute()   │
               └──────────┬───────────┘
                          ↓
               ┌──────────────────────┐
               │  DocumentController  │
               │  (Facade / Pipeline) │
               └──────────┬───────────┘
                          ↓
               ┌──────────────────────┐
               │   HistoryManager     │
               │  .execute(command)   │
               └──────────┬───────────┘
                          │
             ┌────────────┴────────────┐
             ↓                         ↓
   [In Transaction?]            [Can Merge?]
     YES: append to tx           YES: coalesce state
     NO:  execute & push         NO:  execute & push
             │                         │
             └────────────┬────────────┘
                          ↓
               ┌──────────────────────┐
               │     DOMAIN MODEL     │
               │ Document / LayerStack│
               └──────────────────────┘
```

---

## 4. Architectural Rules

1. **Rule 1 — UI does not own domain logic.**  
   Widgets, dialogs, and toolbar buttons only capture user input and trigger Actions.

2. **Rule 2 — Shortcuts target Actions.**  
   Keyboard shortcuts map to stable Action IDs, not widget callback methods.

3. **Rule 3 — Actions do not directly manipulate widgets.**  
   Actions interact with Controllers and Domain objects.

4. **Rule 4 — Commands do not manipulate UI.**  
   Commands operate strictly on domain models (`Document`, `LayerStack`, `Layer`).

5. **Rule 5 — Commands are reversible when appropriate.**  
   Every state-altering command implements symmetric `undo()` and `redo()`.

6. **Rule 6 — History tracks logical user operations.**  
   Continuous interactions (e.g. opacity sliders) merge into a single history entry.

7. **Rule 7 — Document remains authoritative for document state.**  
   `Document` and `DocumentState` own authoritative layer and canvas state.

8. **Rule 8 — Domain code must not depend on UI.**  
   Domain subsystems never import from `parto.ui`.

9. **Rule 9 — Compatibility layers are migration mechanisms, not new feature locations.**  
   Legacy shims are maintained for backward compatibility, while new features target Architecture 2.0.

10. **Rule 10 — Memory Safety.**  
    Commands must store only the necessary state or layer delta rather than duplicating entire document images.

---

## 5. Backward Compatibility Architecture

To prevent regressions across existing test suites, Parto 2.0 provides compatibility adapters:

* `parto.history.commands.SnapshotCommand` is preserved as a fallback checkpoint.
* Legacy command classes (`LayerAddCommand`, `LayerDeleteCommand`, etc.) continue to exist in `parto.history.commands`.
* `ShortcutManager` transparently resolves legacy IDs (`file_save`, `edit_undo`, `tool_brush`, `layer_new`) to Architecture 2.0 Action IDs.
* `Document._record_operation` and `Document._create_snapshot` remain operational for legacy tests and external callers.

---

## 6. Architecture 2.0 Final Closure Verification

The final stabilization pass permanently closed all remaining migration bypasses in Parto v0.3.1:

1. **Layers Panel Opacity Migration**:
   * Removed manual `_opacity_snap` and `record_operation` bypass from `LayersDock`.
   * Routed opacity changes through `ChangeLayerOpacityCommand` via `HistoryManager.execute()`.
   * Added `seal()` support to `ChangeLayerOpacityCommand` to ensure continuous slider interactions coalesce into a single history entry while subsequent gestures create distinct entries.

2. **Brush Snapshot Elimination & Memory Localized Buffering**:
   * Removed full-document `_create_snapshot()` from normal `BrushDocumentAdapter.capture_pre_stroke` and `commit_stroke`.
   * Brush strokes now store only the affected layer's pre- and post-stroke image buffers in `PaintStrokeCommand`.
   * Unrelated layers in multi-layer documents are never duplicated or cloned.
   * Byte-for-byte exact equality between initial/modified pixels verified across undo/redo cycles.

3. **Transform Command History Ownership**:
   * Geometric transforms (`RotateCommand`, `FlipCommand`, `ResizeCommand`, `CropCommand`) are fully encapsulated commands executed via `HistoryManager.execute()`.
   * Controllers never manage or expose snapshot state for transform operations.

4. **ActionManager Full Integration**:
   * Initialized in `MainWindow` with `get_action_manager()`.
   * Fully coordinates canonical Action lookups, legacy alias resolution, dynamic `QAction` generation, bidirectional state synchronization (`update_states`), shortcut synchronization (`sync_shortcut`), and direct trigger dispatch.
   * Full Command Palette compatibility with search filtering and direct Action invocation.

5. **Single Authoritative History Source of Truth**:
   * `HistoryManager` is the sole authoritative history manager in Parto. No UI panel, controller, adapter, or tool maintains private undo/redo stacks.
   * Dirty state (`is_clean`, `is_modified`) is strictly maintained across command executions, undos, redos, saves, and atomic transactions.

6. **Brush Studio Contextual Lifecycle & Elimination of Standalone Toggle**:
   * Brush Studio has no standalone toolbar button, View menu toggle, or F9 shortcut.
   * Brush Studio is strictly contextual to the Brush Tool (`B`): activating the Brush tool reveals the Brush Studio dock and contextual `&Brush` menu; switching to Move (`V`), Crop (`C`), or Eyedropper (`I`) automatically hides them.
   * All active brush parameters (tip size, opacity, hardness, palette colors, eraser mode) remain strictly preserved across arbitrary tool switches.
   * Reset to Defaults is canonically mapped to `Shift+F9` (`brush_reset_settings`), leaving zero standalone `F9` bindings.

---

## 7. Localization Core Architecture (`parto/localization/`)

Parto v0.4.0 establishes a robust, decoupled, and failure-tolerant internationalization and localization architecture.

```text
┌────────────────────────────────────────────────────────────────────────┐
│                          LOCALIZATION SERVICE                          │
│                                                                        │
│   ┌─────────────────────┐               ┌──────────────────────────┐   │
│   │ LanguageCatalog     │  Discover &   │   TranslationCatalog     │   │
│   │     Loader          │ ────────────> │  (Metadata & Entries)    │   │
│   └─────────────────────┘   Validate    └──────────────────────────┘   │
│                                                      │                 │
│                                                      ▼                 │
│   ┌────────────────────────────────────────────────────────────────┐   │
│   │                    LocalizationManager                         │   │
│   │   - Active Locale & Fallback Chain ('fa' -> 'en' -> default)   │   │
│   │   - Layout Direction Synchronization (LTR <-> RTL)             │   │
│   │   - Future Intent Subsystem Contract (format_intent_response)  │   │
│   └────────────────────────────────────────────────────────────────┘   │
│                 │                                │                     │
│                 ▼                                ▼                     │
│   ┌───────────────────────────┐    ┌───────────────────────────────┐   │
│   │    LocalePreferences      │    │       Subscriber Isolation    │   │
│   │ (Atomic Disk Persistence) │    │  (Qt Signals & Observers)     │   │
│   └───────────────────────────┘    └───────────────────────────────┘   │
└────────────────────────────────────────────────────────────────────────┘
```

### 7.1 Architecture Components

1. **`LocalizationManager` (`parto/localization/manager.py`)**:
   - Central singleton service coordinating active language selection, catalog registry, translation lookup, layout direction, and observer notifications.
   - Decoupled from UI widgets; fully usable in headless environments and background workers.
2. **`TranslationCatalog` (`parto/localization/catalog.py`)**:
   - Pure domain model encapsulating catalog metadata (BCP 47 identifier, native name, text direction, version) and dictionary of translation keys.
   - Implements strict validation: ensures non-empty IDs, valid schema versions, and rejection of malformed translation types.
3. **`LanguageCatalogLoader` (`parto/localization/loader.py`)**:
   - Discovers catalogs across bundled package paths (`parto/resources/locales/`) and user directories (`~/.parto/locales/`).
   - Safely parses JSON files without code execution risks and logs diagnostics for corrupted files.
4. **`safe_interpolate` & Formatter (`parto/localization/formatting.py`)**:
   - Regex-based named placeholder interpolation without `eval()` or code execution.
   - Tolerant of missing parameters (retains unresolved `{param}` placeholders while returning diagnostic missing sets).
   - Cardinal pluralization engine supporting English (`one`, `other`) and Persian (`one` for 0–1, `other` for $\ge 2$).
5. **`LocalePreferences` (`parto/localization/persistence.py`)**:
   - Atomic disk persistence using temporary file writing and atomic replace (`os.replace`).
   - Resilient against corrupted configuration files and read-only storage.
6. **Layout Direction Synchronization**:
   - Automatically synchronizes application layout direction (`QApplication.setLayoutDirection`) and window layout directions between `Qt.LeftToRight` (English) and `Qt.RightToLeft` (Persian).
7. **Subscriber Isolation & Error Recovery**:
   - Observers and Qt signals are invoked inside isolated `try...except` blocks.
   - An exception in one observer or UI callback is recorded in `last_listener_failures` and sets `last_refresh_completed = False`, without halting other subscribers.
   - If the core locale-state transition succeeds, `set_locale()` returns `True`, allowing callers to inspect `last_refresh_completed` and `last_listener_failures` for partial UI refresh issues.
8. **Settings Persistence Contract & Strict Rollback**:
   - **Default Mode (`strict_persistence=False`)**: Persistence is treated as a non-fatal post-commit side effect. If disk writing fails, `last_persistence_succeeded` is set to `False`, `last_persistence_error` records the exception, and the active session remains in the newly selected language. `MainWindow` notifies the user via toast notification (`toast.language_switched_not_saved`).
   - **Strict Mode (`strict_persistence=True`)**: If disk writing fails, an atomic rollback is triggered: the active locale reverts to the previous working locale, `QApplication.setLayoutDirection` is restored to the previous direction, `last_persistence_succeeded = False` is set, and `set_locale()` returns `False`.
9. **UI Refresh Pipeline (`MainWindow._on_locale_changed`)**:
   - Handles `locale_changed` signal by updating window layout direction and title.
   - Retranslates attached modular components (`toolbar`, `statusbar`, `welcome_screen`, `crop_bar`, `brush_bar`, `layers_dock`, `adjustments_dock`, `brush_dock`, `intent_dock`) and menus (`EditorMenuBar.retranslate_menus`) in isolated blocks.
   - Dispatches user feedback toast (`toast.language_switched` or `toast.language_switched_not_saved`).
   - *Limitation:* In-flight open modal dialogs are bound at instantiation (except `AISettingsDialog`, which exposes explicit `retranslate_ui()`).
10. **State Preservation Guarantee & Verification Status**:
    - The localization subsystem strictly isolates document state, canvas geometry, layer stacks, undo/redo history, brush tool parameters, zoom factor, and active theme from language switching.
    - *Catalog Parity Evidence:* Bundled `en` and `fa` catalogs maintain **449** translation keys (**458** leaf strings) with **100%** key parity, **0** placeholder mismatches, and **419** AST-scanned codebase keys covered in both languages.

---

## 8. Multi-Layer Intent System & Optional AI Provider (`parto/intent/`)

Parto implements a 9-layer intent pipeline sitting strictly above Architecture 2.0:

1. **Layer 1 — Conversation Manager & Persistence (`parto/intent/conversation.py`, `parto/intent/persistence.py`)**: Orchestrates turns, clarifications, pending confirmations, cancellation, splits worker-safe `prepare_turn()` from Qt main-thread `finalize_turn()`, and persists sessions atomically via `JsonConversationRepository` (schema v2 with v0/v1 migration, `RLock`, `.bak` recovery, and secret scrubbing).
2. **Layer 2 — Language Detection & Input Normalization (`parto/intent/normalization.py`)**: Detects EN/FA/mixed text, normalizes Arabic/Persian glyphs and numerals (`۰–۹`, `٠–٩`), extracts dimensions/percentages, and splits multi-step clauses while preserving Persian compound expressions and creative prompts.
3. **Layer 3 — Intent Recognition (`parto/intent/recognizer.py`)**: Deterministic offline EN/FA/mixed rule engine (Native mode) or pluggable `IntentProvider`.
4. **Layer 4 — Context & Reference Resolution (`parto/intent/context.py`)**: Resolves singular and plural anaphora (`"that layer"`, `"all layers"`, `"همون لایه"`, `"شفافیتش"`), detects duplicate-name ambiguity, and exports privacy-filtered snapshots (`export_restricted_snapshot()`).
5. **Layer 5 — Capability Registry (`parto/intent/registry.py`)**: Catalogs **28** core typed, bounded capabilities (`cap.*`), supports dynamic plugin registration, and generates OpenAI JSON tool schemas with zero arbitrary code/shell execution.
6. **Layer 6 — Action Planner (`parto/intent/planner.py`)**: Compiles semantic DAG `ExecutionPlan` steps with `depends_on` edges, deterministic Kahn `topological_sort()`, cycle checks, and `use_transaction=True` for multi-step mutations.
7. **Layer 7 — Permission & Precondition Validator (`parto/intent/validator.py`)**: Simulates virtual multi-step document state, validates DAG acyclicity/dependencies, enforces schema types/ranges, domain preconditions, `is_safe_reference_file`, and user `AgentPermissions`.
8. **Layer 8 — Execution Adapter (`parto/intent/executor.py`)**: Executes strictly via `Document`, `DocumentController`, `HistoryManager`, `Canvas`, `BrushTool`, and `ImageWorkflowCoordinator`, supporting transactional rollback, non-transactional `PARTIAL`/`SKIPPED` DAG propagation, cooperative cancellation, and explicit `idempotency_key` deduplication.
9. **Layer 9 — Result Verification (`parto/intent/verifier.py`)**: Compares pre/post `StateSnapshot`s, validates `PlanExecutionStatus`, records redacted `IntentAuditLogger` events, and produces honest localized EN/FA outcomes.

### Dual-Mode Provider, Image Validation & Credential Security (`parto/intent/providers/`, `parto/intent/image_gen/`, `parto/intent/security.py`)

- **Native Offline Mode** (`NativeIntentProvider`): 100% offline default requiring zero keys or network access.
- **Optional External AI Mode** (`OpenAICompatibleProvider`): Validates endpoints (blocking control chars and `user:pass@` userinfo), bounds response/error reads (`2 MB` / `64 KB`), caps/validates `tool_calls`, receives restricted metadata only, and stores keys in isolated `CredentialStore` namespaces, masked by `redact_secrets`.
- **Image Generation & Preview Staging** (`parto/intent/image_gen/`): Enforces `validate_image_bytes` (PNG CRC32/IHDR/IDAT/zlib, JPEG SOF, WEBP, MIME/dimension bomb checks) and non-destructive preview staging (`ImagePreviewArtifact`).
- **UI Integration**: `IntentChatDock` (`F6`), `AISettingsDialog`, and `AsyncOperationRunner` execute off-thread HTTP/recognition tasks with tracked worker sets, concurrency guards, `QTimer` timeout watchdogs, and clean `deleteLater` / `closeEvent` shutdown while keeping all domain mutations on the Qt main thread. See [`INTENT_ARCHITECTURE.md`](INTENT_ARCHITECTURE.md) for full details.
