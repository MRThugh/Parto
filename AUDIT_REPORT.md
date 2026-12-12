# PARTO — Phase 1 Complete Codebase Audit Report

**Project:** Parto (`پرتو`) Desktop Image Editor  
**Version Audited:** `0.3.1`  
**Architecture Baseline:** Architecture 2.0 (`UI -> Actions -> DocumentController -> Commands -> HistoryManager -> Domain`)  
**Baseline Test Run:** `QT_QPA_PLATFORM=offscreen python3.10 -m pytest` — 394 passed, 0 failed, 0 skipped

---

## Executive Summary

The Parto codebase demonstrates a clean, well-separated Architecture 2.0 core across `parto/document`, `parto/layers`, `parto/brush`, `parto/commands`, `parto/history`, and `parto/localization`. However, comprehensive static and behavioral inspection identified **15 concrete defects** across crash paths, history dirty-state tracking, multithreaded worker lifecycles, brush rasterization, selection actions, shortcut collisions, command preconditions, UI synchronization, filter edge cases, and Python packaging/resource distribution.

| Severity | Count | Key Subsystems Affected |
|---|---:|---|
| **Critical** | 1 | Main Window runtime locale switching |
| **High** | 5 | History dirty tracking, Background workers, Brush renderer, Selection/Shortcuts, Packaging & assets |
| **Medium** | 7 | Brush eraser dab, Toast animations, Layers UI, Filters (`P` transparency), Command preconditions/snapshots, DockAnimator lifecycle, Command Palette |
| **Low** | 2 | Toast resize/crop messages & fallback formatting, Pytest dual-config warning |

---

## Detailed Findings

### AUD-001 — `NameError` crash and missing active dialog tracking in runtime locale switch
1. **File path:** `parto/ui/main_window.py`
2. **Relevant class or function:** `MainWindow._on_locale_changed`, `MainWindow.action_resize_image`, `MainWindow.action_show_filter_gallery`, `MainWindow.action_show_command_palette`
3. **Description of the problem:**  
   `_on_locale_changed` references `logger.error(...)` across five exception handlers (lines 359, 364, 389, 395, 421), yet `logging` is never imported and `logger` is never defined in `main_window.py`. Any exception inside `_on_locale_changed` raises an unhandled `NameError`. Furthermore, lines 378–380 look up `_current_filter_dialog`, `_current_resize_dialog`, and `_current_command_palette`, which are never assigned when `FilterDialog`, `ResizeDialog`, or `CommandPalette` are opened.
4. **Severity:** Critical
5. **Root cause:** Incomplete error-logging wiring and missing instance attributes when modal dialogs were refactored to support live retranslation.
6. **Proposed solution:** Import `logging`, define module-level `logger = logging.getLogger(__name__)`, and track `_current_filter_dialog`, `_current_resize_dialog`, and `_current_command_palette` with `try/finally` cleanup matching `AboutDialog` and `ShortcutsDialog`. Ensure `ResizeDialog` and `FilterDialog` implement `retranslate_ui()` safely if open during a locale change.
7. **Verification method:** Unit/UI regression test verifying `logger` exists, forcing a fault in `_on_locale_changed` without raising `NameError`, and opening `ResizeDialog`/`FilterDialog`/`CommandPalette` with active instance tracking.

---

### AUD-002 — False-positive `HistoryManager.is_clean` after undo followed by new command push
1. **File path:** `parto/history/manager.py`
2. **Relevant class or function:** `HistoryManager`, `HistoryManager.push`, `HistoryManager.execute`, `HistoryManager.is_clean`
3. **Description of the problem:**  
   `HistoryManager` tracks dirty state via `_current_revision` and `_clean_revision`. Upon `undo()`, `_current_revision` resets to the previous command's `_revision` (or `_base_revision`). When a new command is then executed (`push()`), `_current_revision += 1` reuses the exact integer revision ID that had been assigned before the undo. If a clean save point existed on the undone branch (e.g., save after `cmd1` at revision `1`, undo `cmd1`, execute `cmd2`), `cmd2` gets `_revision = 1 == _clean_revision`, and `_clean_marker` is not `_UNREACHABLE_MARKER`, causing `is_clean` to falsely report `True` while the document differs from the saved file.
4. **Severity:** High
5. **Root cause:** Reusing `_current_revision` as both a monotonic sequence generator (`_current_revision += 1`) and a cursor pointer (`_current_revision = prev_revision`).
6. **Proposed solution:** Separate monotonically increasing `_next_revision` (incremented on every new push/merge, never decremented) from `_current_revision`, and compare both revision ID and clean marker object identity (`_clean_marker is _CLEAN_MARKER` only when at `_base_revision == 0` on the original unbranched timeline, or `self._undo_stack[-1] is self._clean_marker` otherwise).
7. **Verification method:** Regression test: execute `c1`, call `set_clean()`, execute `c2` (clean=False), undo `c2` (clean=True), undo `c1` (clean=False), execute `c3` -> assert `is_clean is False`. Verify existing eviction tests continue to pass.

---

### AUD-003 — `QThread.finished` signal shadowing and unsafe worker lifecycle
1. **File path:** `parto/workers/image_worker.py`
2. **Relevant class or function:** `ImageWorkerThread`, `AsyncOperationRunner.run_task`, `AsyncOperationRunner._cleanup`
3. **Description of the problem:**  
   `ImageWorkerThread` defines `finished = Signal(object)`, shadowing Qt's built-in `QThread.finished()` signal emitted only after the OS thread genuinely terminates. `AsyncOperationRunner._cleanup` connects to the shadowed `finished` and `error` signals and calls `deleteLater()` while `run()` may still be unwinding, creating a race (`QThread: Destroyed while thread is still running`). Additionally, `run_task` calls `self._current_worker.wait(500)` synchronously on the GUI thread and overwrites `self._current_worker` even if the previous worker is still running after 500ms.
4. **Severity:** High
5. **Root cause:** Naming a custom result signal `finished` on a `QThread` subclass and maintaining only a single `_current_worker` reference without tracking active threads until `QThread.finished` (`super().finished`).
6. **Proposed solution:** Introduce `completed = Signal(object)` (or `result_ready`) and avoid emitting/shadowing Qt's native lifecycle cleanly—specifically use `result_ready = Signal(object)` while keeping a helper or distinct signal so Qt's native `QThread.finished` stays intact (verify no external callers break, or maintain `task_finished` / check if `finished` must remain aliased carefully: wait—if `finished` is only used inside `AsyncOperationRunner`, we can use `result_ready = Signal(object)` and never shadow `QThread.finished`!), keep active workers in a `_active_workers: set[ImageWorkerThread]` cleaned up on Qt's native `QThread.finished`, and avoid blocking the UI thread with `wait(500)` when starting new tasks.
7. **Verification method:** Unit/UI regression test running multiple sequential and overlapping tasks via `AsyncOperationRunner`, asserting both `on_success` and `on_error` callbacks execute without Qt warnings or premature `deleteLater`.

---

### AUD-004 — `BrushRenderer.render_segment` double-stamps zero-length strokes and segment joints, plus redundant composite updates
1. **File path:** `parto/brush/engine/renderer.py`, `parto/brush/engine/brush_engine.py`, `parto/brush/controller/stroke_controller.py`, `parto/brush/tools/brush_tool.py`
2. **Relevant class or function:** `BrushRenderer.render_segment`, `BrushTool.mouse_press`, `BrushTool.mouse_move`
3. **Description of the problem:**  
   - In `BrushRenderer.render_segment` (lines 81, 93), when `x1 == x2` and `y1 == y2` (`dist == 0`), `num_steps = max(1, 0) = 1` and `for i in range(num_steps + 1):` executes twice (`i = 0, 1`), stamping the initial dab **twice** at the same coordinates (e.g., 50% opacity yields 75% alpha on a single click).
   - During continuous drag (`continue_stroke` -> `render_segment(x1, y1, x2, y2)`), `i = 0` re-stamps `(x1, y1)`, which was already stamped as the endpoint of the previous segment or `start_stroke`.
   - `BrushTool.mouse_press` and `mouse_move` call `doc.invalidate_composite()` (which already triggers `document_changed` -> `Canvas.update_composite_pixmap()`) and immediately call `canvas.update_composite_pixmap()` a second time redundantly.
4. **Severity:** High
5. **Root cause:** Treating `dist == 0` identically to multi-step interpolation, including `i = 0` unconditionally on continuation segments, and manually calling `canvas.update_composite_pixmap()` after `doc.invalidate_composite()`.
6. **Proposed solution:** When `dist < 1e-6`, stamp once at `(x1, y1)`. Add an optional `include_start: bool = True` parameter to `render_segment` (default `True` for backward compatibility of standalone callers) and pass `include_start=False` during `StrokeController.continue_stroke` / `BrushTool.continue_stroke` when the previous point was already stamped; skip `dist == 0` duplicate stamps on move. Remove the redundant `canvas.update_composite_pixmap()` calls immediately following `doc.invalidate_composite()`.
7. **Verification method:** Regression tests verifying: (a) a single 50% opacity brush dot stamps once (~127 alpha, not ~191); (b) multi-segment drag doesn't double-darken intermediate vertices; (c) canvas composite updates once per pointer event.

---

### AUD-005 — Non-functional Selection actions and shortcut collisions across builtin Actions
1. **File path:** `parto/actions/builtins/selection.py`, `parto/actions/builtins/layers.py`, `parto/actions/builtins/brush.py`, `parto/editor/canvas.py`
2. **Relevant class or function:** `create_selection_actions`, `create_layer_actions`, `create_brush_actions`, `Canvas`
3. **Description of the problem:**  
   - `selection.select_all`, `selection.deselect`, and `selection.invert` invoke `ctx.canvas.select_all()`, `deselect()`, and `invert_selection()`, none of which exist on `Canvas`. Clicking them in the Command Palette silently does nothing.
   - `layer.move_up` / `layer.move_down` bind `"Ctrl+]"` / `"Ctrl+["` in `parto/actions/builtins/layers.py`, inconsistent with `EditorMenuBar` (`"Ctrl+Up"` / `"Ctrl+Down"`).
   - `brush.activate` (`parto/actions/builtins/brush.py`) and `tool.brush` (`parto/actions/builtins/canvas.py`) both bind `"B"`.
4. **Severity:** High
5. **Root cause:** Incomplete Selection 2.0 integration between `ActionRegistry`, `Canvas`, and `parto/commands/selection.py`, plus divergent shortcut definitions between `actions/builtins/` and `ui/menus.py`.
6. **Proposed solution:** Implement explicit selection state (`selection_state` + `set_selection`, `select_all`, `deselect`, `invert_selection`) on `Canvas` backed by `SelectAllCommand`, `DeselectCommand`, and `InvertSelectionCommand` pushed through `document.history`; align `layer.move_up`/`move_down` shortcuts in `builtins/layers.py` to `"Ctrl+Up"` / `"Ctrl+Down"` and remove duplicate `"B"` on `brush.activate` (keep `"B"` on canonical `tool.brush` or assign `""` on duplicate); ensure `ActionRegistry` + `ShortcutManager` produce zero shortcut conflicts even if all builtin actions are instantiated into `QAction`s.
7. **Verification method:** Regression tests executing `selection.select_all`, `selection.invert`, `selection.deselect` with undo/redo verification, plus `ShortcutManager` conflict test registering all builtin actions.

---

### AUD-006 — Incomplete Python packaging configuration and runtime writes into read-only package assets
1. **File path:** `pyproject.toml`, `pytest.ini`, `parto/themes/palettes.py`, `parto/resources/assets/`
2. **Relevant class or function:** `[tool.setuptools.*]`, `[project.scripts]`, `get_spinbox_arrow_icons`
3. **Description of the problem:**  
   - `pyproject.toml` lacks `[tool.setuptools.packages.find]` / `py-modules` / `[tool.setuptools.package-data]` (or equivalent wheel inclusion rules) to bundle `parto/resources/locales/*/locale.json` and `parto/resources/assets/*.svg`, and `[project.scripts] parto = "main:main"` references top-level `main.py` which is not included in packages unless exposed via `py-modules` or `parto/main.py`.
   - `get_spinbox_arrow_icons()` writes `.svg` files into `parto/resources/assets/` on demand, and the `"graphite"` and `"nord"` theme SVGs are missing from `parto/resources/assets/`. In a standard site-packages or read-only installation, switching to Graphite or Nord theme raises `PermissionError`.
   - Both `pytest.ini` and `[tool.pytest.ini_options]` exist simultaneously.
4. **Severity:** High
5. **Root cause:** Package metadata was written for editable/source checkout execution rather than wheel installation, and theme SVG generation assumed a writable package directory.
6. **Proposed solution:** Configure `[tool.setuptools.packages.find]`, `py-modules = ["main", "editor", "icons", "image"]` (and/or expose `parto.cli:main`), `[tool.setuptools.package-data]` for `resources/locales/*/*.json` and `resources/assets/*.svg`, pre-generate `graphite` and `nord` SVG files into `parto/resources/assets/`, update `get_spinbox_arrow_icons` to gracefully fall back to a writable user/temp cache directory if the package asset directory is read-only, and consolidate pytest configuration cleanly.
7. **Verification method:** Build a wheel (`pip wheel`), inspect archive contents for all `.json`/`.svg` resources, install into an isolated clean environment, and verify `parto` console script import, `LanguageCatalogLoader`, and `get_spinbox_arrow_icons` for all themes without write access to site-packages.

---

### AUD-007 — Eraser brush produces zero-alpha dabs when foreground color alpha is 0
1. **File path:** `parto/brush/engine/dab.py`
2. **Relevant class or function:** `DabGenerator.generate_dab`
3. **Description of the problem:**  
   Line 78 computes `effective_alpha = settings.color[3] * settings.opacity * flow` unconditionally, even when `is_eraser=True`. If the user sets a transparent or low-alpha foreground color (`color[3] == 0`), the eraser stamps `dab_alpha == 0` and fails to erase anything despite `BrushRenderer.render_segment` permitting `is_eraser` when `color[3] <= 0`.
4. **Severity:** Medium
5. **Root cause:** Foreground color alpha leaked into the eraser opacity calculation.
6. **Proposed solution:** When `is_eraser` is `True`, compute `effective_alpha = 255.0 * settings.opacity * flow`.
7. **Verification method:** Unit regression test setting `BrushSettings(color=(0, 0, 0, 0), is_eraser=True, opacity=1.0)` and confirming `render_segment` erases opaque pixels.

---

### AUD-008 — `Toast.show_message` can immediately hide after fade-in when interrupting a fade-out
1. **File path:** `parto/ui/widgets/toast.py`
2. **Relevant class or function:** `Toast.show_message`, `Toast._fade_out`, `Toast._on_fade_out_finished`
3. **Description of the problem:**  
   `_fade_out()` connects `self.anim.finished.connect(self._on_fade_out_finished)`. If `show_message()` is called while `_fade_out` is running, `self.anim.stop()` does not disconnect `_on_fade_out_finished`. When the new fade-in finishes 220ms later, `_on_fade_out_finished` triggers and hides the newly displayed toast.
4. **Severity:** Medium
5. **Root cause:** Stale signal connection left on shared `QPropertyAnimation` instance when fade-out is interrupted.
6. **Proposed solution:** Safely disconnect `_on_fade_out_finished` in `show_message()` (and guard double-connections in `_fade_out()`) before starting fade-in.
7. **Verification method:** UI regression test triggering `_fade_out()`, interrupting with `show_message()`, running the fade-in animation to completion, and verifying the toast remains visible until `timer` expires.

---

### AUD-009 — Opacity slider float truncation and destructive layer list rebuilds
1. **File path:** `parto/ui/panels/layers_panel.py`
2. **Relevant class or function:** `LayersDock.refresh_layers`, `LayersDock._on_layer_selection_changed`
3. **Description of the problem:**  
   `int(active_layer.opacity * 100)` truncates IEEE-754 floating-point representations such as `0.29 * 100 == 28.999999999999996 -> 28`, causing UI drift relative to slider input. Additionally, `refresh_layers()` tears down and recreates every `QListWidgetItem` and `LayerItemWidget` on every `document_changed` event (including opacity drags).
4. **Severity:** Medium
5. **Root cause:** Truncating with `int(...)` instead of `int(round(...))` and omitting an incremental diff/update path in `refresh_layers()`.
6. **Proposed solution:** Use `int(round(active_layer.opacity * 100))`, and update existing `LayerItemWidget` text/visibility/opacity in place when the layer count and IDs match instead of clearing and rebuilding widgets on every property change.
7. **Verification method:** UI regression test verifying `0.29` and `0.57` display as `29%` / `57%` and layer row widgets persist across opacity updates.

---

### AUD-010 — Palette-indexed (`P`) images with transparency lose alpha in grayscale, sepia, and invert filters
1. **File path:** `parto/image/filters.py`
2. **Relevant class or function:** `filter_grayscale`, `filter_sepia`, `filter_invert`
3. **Description of the problem:**  
   Unlike `filter_blur`, `filter_sharpen`, `filter_edge_detect`, and `filter_emboss`, `filter_grayscale`, `filter_sepia`, and `filter_invert` only check `image.mode in ("RGBA", "LA")`, dropping the transparency channel of `"P"` mode images that carry `"transparency"` in `image.info`.
4. **Severity:** Medium
5. **Root cause:** Missing `"P"` palette transparency expansion helper across point/matrix filters.
6. **Proposed solution:** Convert `"P"` images with `"transparency" in getattr(image, "info", {})` to `"RGBA"` (or `"RGB"` otherwise) before applying `filter_grayscale`, `filter_sepia`, and `filter_invert`.
7. **Verification method:** Unit regression test constructing a palette `"P"` image with transparency and verifying `"RGBA"` output and preserved alpha after grayscale, sepia, and invert.

---

### AUD-011 — Command preconditions, compositing invalidation, eager snapshots, and invalid crop dirty-flag
1. **File path:** `parto/commands/layers.py`, `parto/commands/transform.py`, `parto/document/controller/document_controller.py`
2. **Relevant class or function:** `RenameLayerCommand`, `DuplicateLayerCommand`, `MergeDownCommand`, `RotateCommand`, `FlipCommand`, `ResizeCommand`, `CropCommand`, `DocumentController.crop_document`
3. **Description of the problem:**  
   - `RenameLayerCommand.execute()`/`undo()` does not call `_invalidate(self.target)` to notify observers of layer metadata changes and lacks a `can_execute()` guard for empty/invalid names.
   - `DuplicateLayerCommand` and `MergeDownCommand` lack `can_execute()` preconditions (`original_layer in stack.layers`, `0 < upper_index < len(stack)`).
   - `RotateCommand`, `FlipCommand`, `ResizeCommand`, and `CropCommand` capture `self._before_snap` eagerly in `__init__` rather than lazily on `execute()`, which corrupts undo restoration if commands are queued in a multi-step plan/compound transaction before earlier steps mutate the document.
   - `DocumentController.crop_document` unconditionally sets `self.state.is_modified = True` even when `TransformEngine.crop` returns `None` (no-op / invalid crop rectangle).
4. **Severity:** Medium
5. **Root cause:** Inconsistent command lifecycle contracts across `commands/layers.py` and `commands/transform.py`.
6. **Proposed solution:** Add `can_execute()` checks to `RenameLayerCommand`, `DuplicateLayerCommand`, `MergeDownCommand`, `ResizeCommand`, and `CropCommand`; call `_invalidate(self.target)` in `RenameLayerCommand`; capture `_before_snap` at `execute()` time (`if self._before_snap is None`) in transform commands; make `apply_crop_domain` return `bool` and have `DocumentController.crop_document` mark `is_modified = True` only when the crop actually changed the document.
7. **Verification method:** Unit/integration tests verifying deferred transform execution in compound plans, invalid crop leaving `is_clean == True`, and `RenameLayerCommand` invalidation/undo.

---

### AUD-012 — `DockAnimator` callbacks lack C++ deletion guard on dock/container widgets
1. **File path:** `parto/ui/dock_animator.py`
2. **Relevant class or function:** `DockAnimator.set_visible` (`_on_expand_step`, `_on_expand_done`, `_on_collapse_step`, `_on_collapse_done`)
3. **Description of the problem:**  
   If a dock widget or window is closed/destroyed while an expand or collapse `QVariantAnimation` is mid-flight, animation callbacks access `container` and `self.dock` without checking widget validity, risking `RuntimeError: Internal C++ object already deleted`.
4. **Severity:** Medium
5. **Root cause:** Unprotected closures referencing Qt QObject instances across asynchronous animation ticks.
6. **Proposed solution:** Guard widget accesses in animation step/finished callbacks with `shiboken6.isValid` (or `RuntimeError` guard) and parent animation cleanly.
7. **Verification method:** UI regression test starting an animation on a `DockAnimator`, deleting/closing the dock widget, and ticking the event loop without raising exceptions.

---

### AUD-013 — `CommandPalette` ignores `Action.is_enabled(ctx)` when actions list is passed explicitly
1. **File path:** `parto/ui/dialogs/command_palette.py`
2. **Relevant class or function:** `CommandPalette.__init__`
3. **Description of the problem:**  
   `MainWindow.action_show_command_palette()` passes `self.action_registry.get_all()` directly to `CommandPalette`. In the `commands is not None` branch (lines 64–76), `CommandPalette` never checks `item.is_enabled(ctx)`, presenting disabled actions (e.g., `Delete Layer`, `Merge Down`, `Crop`) as executable when no image or only one layer exists.
4. **Severity:** Medium
5. **Root cause:** Filtering `is_enabled(ctx)` was only implemented in the `commands is None` branch.
6. **Proposed solution:** Filter `Action` items in `commands is not None` using `item.is_enabled(ctx)` (and cache `ctx` once per construction), matching `commands is None`.
7. **Verification method:** UI regression test instantiating `CommandPalette(reg.get_all())` with no open document and confirming document-only commands (e.g., `document.save`, `layer.merge_down`) are filtered out.

---

### AUD-014 — `MainWindow` resize/crop toast arguments mismatch fallback placeholders
1. **File path:** `parto/ui/main_window.py`, `parto/resources/locales/en/locale.json`, `parto/resources/locales/fa/locale.json`
2. **Relevant class or function:** `MainWindow.action_resize_image`, `MainWindow.apply_crop`
3. **Description of the problem:**  
   Lines 631 and 665 call `t("toast.image_resized", default=f"Resized image to {nw} × {nh} px")` and `t("toast.canvas_cropped", default=f"Cropped to {self.document.width} × {self.document.height} px")`, which works only because the bundled locale strings omit `{width}`/`{height}` placeholders (`"Image resized"` / `"Canvas cropped"`). While not crashing, dimensions are omitted whenever the translation catalog is loaded.
4. **Severity:** Low
5. **Root cause:** Fallback strings embedded interpolated f-strings instead of named format parameters.
6. **Proposed solution:** Keep catalog compatibility intact (or cleanly support named parameters while preserving placeholder parity across EN/FA catalogs if updated).
7. **Verification method:** Localization catalog parity and placeholder validation tests.

---

### AUD-015 — Duplicate pytest configuration across `pytest.ini` and `pyproject.toml`
1. **File path:** `pytest.ini`, `pyproject.toml`
2. **Relevant class or function:** `[pytest]` / `[tool.pytest.ini_options]`
3. **Description of the problem:**  
   Maintaining both `pytest.ini` and `[tool.pytest.ini_options]` causes pytest to ignore `[tool.pytest.ini_options]` in `pyproject.toml` silently, risking drift if one file is updated without the other.
4. **Severity:** Low
5. **Root cause:** Leftover `pytest.ini` alongside modern `pyproject.toml`.
6. **Proposed solution:** Keep a single authoritative pytest configuration (consolidate options in `pyproject.toml` or ensure strict sync; verify `pytest` respects `testpaths = ["tests"]`, `pythonpath = ["."]`).
7. **Verification method:** Run `python3.10 -m pytest` without `pytest.ini` ambiguity and verify full test collection and execution.

---

## Addendum — Agentic Assistant Stabilization & Security Hardening

Subsequent hardening across `parto/intent/`, `parto/document/document.py`, `parto/workers/image_worker.py`, `parto/ui/panels/intent_chat.py`, `parto/ui/dialogs/ai_settings.py`, and `parto/resources/locales/` addressed the following architectural and security gaps:

- **Conversation Persistence (`parto/intent/persistence.py`)**: Implemented `ConversationRepository` / `JsonConversationRepository` (schema v2 with v0/v1 migration, `RLock`, session path confinement, `mkstemp` + `fsync` + `os.replace`, `.bak` recovery, secret scrubbing) and wired full restart recovery plus Rename/Delete controls into `IntentChatDock`; fixed `ConversationManager.finalize_turn` so user-renamed session titles are preserved.
- **DAG Planning & Partial Execution (`parto/intent/planner.py`, `validator.py`, `executor.py`, `verifier.py`)**: Upgraded to semantic DAG dependency edges, deterministic Kahn `topological_sort()`, cycle/dependency validation, non-transactional `PARTIAL` / `SKIPPED` branch propagation, and explicit `idempotency_key` deduplication.
- **Image Pipeline Hardening (`parto/intent/image_gen/providers.py`, `parto/document/document.py`)**: Added zero-Pillow `validate_image_bytes` (PNG CRC32/IHDR/IDAT/zlib decompression, JPEG SOF, WEBP, MIME/dimension bomb limits), pure-Python `encode_solid_rgba_png`, `GeminiImagenProvider` inpaint rejection, and safe `image_or_color` kwarg handling in `Document.add_layer`.
- **Worker & UI Lifecycle Watchdogs (`parto/workers/image_worker.py`, `intent_chat.py`, `ai_settings.py`)**: Added tracked worker sets, `task_key`/`_is_busy()` deduplication, `QTimer` timeout watchdogs, secret-redacted exception paths, and deterministic `closeEvent`/`shutdown` cleanup.
- **Provider & Audit Security (`parto/intent/providers/openai_compatible.py`, `parto/intent/security.py`)**: Enforced endpoint control-char/`user:pass@` rejection, bounded response/error reads (`2 MB` / `64 KB`), strict `tool_calls` bounds (`_MAX_TOOL_CALLS = 12`), and unified `redact_secrets()` scrubbing across `IntentAuditLogger`, provider errors, and persisted sessions.
