# PARTO — Phase 2 Stabilization & Bugfix Log

**Project:** Parto (`پرتو`) Desktop Image Editor  
**Version:** `0.3.1`  
**Verification Command:** `QT_QPA_PLATFORM=offscreen python3.10 -m pytest` (407 passed, 0 failed, 0 skipped)

---

## Priority 1 — Critical Crashes

### BUG-001 (`AUD-001`) — Runtime locale switching `NameError` & untracked open dialogs
- **File:** `parto/ui/main_window.py`
- **Fix:** Imported `logging`, defined module-level `logger = logging.getLogger(__name__)`, and tracked `_current_resize_dialog`, `_current_filter_dialog`, and `_current_command_palette` inside `try...finally` blocks in `action_resize_image`, `action_show_filter_gallery`, and `action_show_command_palette` (plus graceful worker shutdown on `closeEvent`).
- **Regression Test:** `tests/regression/test_stabilization_audit_fixes.py::test_aud001_main_window_locale_change_logger_and_dialog_tracking`

---

## Priority 2 — History Integrity & Threading

### BUG-002 (`AUD-002`) — False-positive `HistoryManager.is_clean` across undo/branching
- **File:** `parto/history/manager.py`
- **Fix:** Added a monotonically increasing `_next_revision` counter separate from `_current_revision`, ensuring pushing a command after `undo()` assigns a fresh revision ID and never collides with a clean save point on an undone branch.
- **Regression Test:** `tests/regression/test_stabilization_audit_fixes.py::test_aud002_history_is_clean_no_collision_after_undo_and_push`

### BUG-003 (`AUD-003`) — `QThread.finished` signal shadowing & worker lifecycle race
- **File:** `parto/workers/image_worker.py`
- **Fix:** Replaced shadowed `ImageWorkerThread.finished = Signal(object)` with `result_ready = Signal(object)` so Qt's native `QThread.finished()` lifecycle signal remains intact. Updated `AsyncOperationRunner` to track `_active_workers`, avoid UI-blocking `wait(500)` on `run_task`, clean up workers via `@Slot() _on_worker_finished` using `self.sender()`, and added `shutdown()` for clean application exit.
- **Regression Test:** `tests/regression/test_stabilization_audit_fixes.py::test_aud003_async_worker_no_signal_shadowing_and_clean_callbacks`

---

## Priority 3 — Core Editing, Brush & Layer Operations

### BUG-004 (`AUD-004`) — Zero-distance brush double-stamping, segment vertex overlap & double compositing
- **Files:** `parto/brush/engine/renderer.py`, `parto/brush/engine/brush_engine.py`, `parto/brush/controller/stroke_controller.py`, `parto/brush/tools/brush_tool.py`
- **Fix:** Handled `dist < 1e-6` as a single dab stamp; added `include_start: bool = True` to `render_segment` and passed `include_start=False` during `StrokeController.continue_stroke` so continuous stroke joints are never double-stamped; eliminated redundant `canvas.update_composite_pixmap()` immediately following `doc.invalidate_composite()`.
- **Regression Test:** `tests/regression/test_stabilization_audit_fixes.py::test_aud004_brush_single_dot_no_double_stamp_and_continuous_no_vertex_overlap`

### BUG-005 (`AUD-007`) — Eraser brush inert when foreground color alpha is zero
- **File:** `parto/brush/engine/dab.py`
- **Fix:** Computed eraser dab alpha from `255.0 * opacity * flow` instead of `settings.color[3] * opacity * flow` when `is_eraser=True`.
- **Regression Test:** `tests/regression/test_stabilization_audit_fixes.py::test_aud007_eraser_works_when_foreground_alpha_is_zero`

### BUG-006 (`AUD-005`) — Broken Canvas selection actions & shortcut inconsistency
- **Files:** `parto/editor/canvas.py`, `parto/actions/builtins/layers.py`
- **Fix:** Implemented `selection_state`, `selection_changed`, `set_selection`, `select_all()`, `deselect()`, and `invert_selection()` on `Canvas` backed by `SelectAllCommand`, `DeselectCommand`, and `InvertSelectionCommand` via `HistoryManager`; aligned `layer.move_up` / `layer.move_down` shortcuts in `builtins/layers.py` to `Ctrl+Up` / `Ctrl+Down`.
- **Regression Test:** `tests/regression/test_stabilization_audit_fixes.py::test_aud005_canvas_selection_actions_and_undo_redo`

### BUG-007 (`AUD-010`) — Palette-indexed (`P`) transparency loss in matrix/point filters
- **File:** `parto/image/filters.py`
- **Fix:** Added `_expand_palette_if_needed()` helper and applied it to `filter_grayscale`, `filter_sepia`, and `filter_invert` so `"P"` images carrying `"transparency"` preserve alpha channels as `"RGBA"`.
- **Regression Test:** `tests/regression/test_stabilization_audit_fixes.py::test_aud010_filters_preserve_palette_transparency`

### BUG-008 (`AUD-011`) — Command preconditions, lazy transform snapshots & invalid crop dirty state
- **Files:** `parto/commands/layers.py`, `parto/commands/transform.py`, `parto/document/controller/document_controller.py`
- **Fix:** Added `can_execute()` guards to `DuplicateLayerCommand`, `MergeDownCommand`, `RenameLayerCommand`, `RotateCommand`, `FlipCommand`, `ResizeCommand`, and `CropCommand`; called `_invalidate(self.target)` in `RenameLayerCommand`; deferred `_before_snap` capture from `__init__` to `execute()` so multi-step plans/transactions snapshot dynamic intermediate state accurately; returned `bool` from `apply_crop_domain` and avoided marking `is_modified = True` on invalid/empty crops.
- **Regression Test:** `tests/regression/test_stabilization_audit_fixes.py::test_aud011_command_preconditions_lazy_snapshots_and_invalid_crop`

---

## Priority 4 — UI Reliability & Visual Polish

### BUG-009 (`AUD-008`) — Interrupted Toast fade-out hiding newly displayed message
- **File:** `parto/ui/widgets/toast.py`
- **Fix:** Connected `anim.finished` once in `__init__` to `_on_anim_finished` gated by an explicit `_is_fading_out` boolean flag, preventing stale fade-out completion callbacks from hiding a subsequent `show_message()` and avoiding Qt disconnect warnings.
- **Regression Test:** `tests/regression/test_stabilization_audit_fixes.py::test_aud008_toast_interrupting_fade_out_remains_visible`

### BUG-010 (`AUD-009`) — Layer opacity float truncation & unnecessary widget tree rebuilds
- **File:** `parto/ui/panels/layers_panel.py`
- **Fix:** Replaced `int(opacity * 100)` with `int(round(opacity * 100))` and updated `LayerItemWidget` rows in-place inside `LayersDock.refresh_layers()` whenever layer count and layer IDs match.
- **Regression Test:** `tests/regression/test_stabilization_audit_fixes.py::test_aud009_layers_panel_rounding_and_inplace_row_updates`

### BUG-011 (`AUD-012`) — `DockAnimator` C++ widget deletion race during active animations
- **File:** `parto/ui/dock_animator.py`
- **Fix:** Guarded step/completion callbacks with `shiboken6.isValid` and connected `dock.destroyed` / `main_window.destroyed` to immediately stop running animations.
- **Regression Test:** `tests/regression/test_stabilization_audit_fixes.py::test_aud012_dock_animator_deleted_widget_safety`

### BUG-012 (`AUD-013`) — `CommandPalette` ignoring `Action.is_enabled()` when passed action lists
- **File:** `parto/ui/dialogs/command_palette.py`
- **Fix:** Evaluated `item.is_enabled(ctx)` when building palette entries from explicit `Action` lists.
- **Regression Test:** `tests/regression/test_stabilization_audit_fixes.py::test_aud013_command_palette_filters_disabled_actions`

---

## Priority 5 — Packaging & Resource Inclusion

### BUG-013 (`AUD-006`, `AUD-015`) — Packaging metadata, missing theme SVG assets, read-only cache fallback & pytest config unification
- **Files:** `pyproject.toml`, `pytest.ini` (removed), `parto/themes/palettes.py`, `parto/resources/assets/spin_*_{graphite,nord}.svg`
- **Fix:** Configured `setuptools` package discovery (`parto*`), `py-modules`, and `package-data` for locale catalogs and SVG assets; pre-generated missing `graphite` and `nord` spinbox arrow SVGs; added writable temp-directory fallback in `get_spinbox_arrow_icons()`; consolidated pytest config into `pyproject.toml`.
- **Regression Test:** `tests/regression/test_stabilization_audit_fixes.py::test_aud006_spinbox_svg_assets_pregenerated_and_readonly_fallback`

---

## Phase 3 — External AI Repair, Intent UI Readability & NLU Upgrade

### BUG-014 — External AI Endpoint Normalization, Model Validation & HTTP Error Body Loss on Retry
- **Files:** `parto/intent/providers/openai_compatible.py`, `parto/intent/providers/__init__.py`, `parto/intent/security.py`, `parto/ui/dialogs/ai_settings.py`
- **Root Cause:**
  1. `OpenAICompatibleProvider` only verified `path.endswith("/chat/completions")` via substring check without normalizing Base URLs (e.g. `https://api.openai.com/v1` or `http://localhost:11434/`), failed to reject incompatible paths (`/completions`, `/embeddings`), and silently filled empty models via `AIPreferences.from_dict()` defaults.
  2. In `test_connection()`, calling `_extract_provider_error_details(first_exc)` consumed the one-shot `HTTPError` stream before `_classify_http_error(exc)` read it again, causing JSON `model_not_found` bodies on HTTP 404 to fall back to generic endpoint errors.
  3. `CredentialStore` shared one default key across all providers, and `_ConnectionProbeThread` ignored `key_cleared=True` by falling back to the previously saved key.
- **Fix:** Implemented Base URL normalization and endpoint validation (`validate_endpoint`), preserved empty `endpoint_url`/`model` strings in `AIPreferences.from_dict`, cached `_parto_err_details` on `HTTPError` so response bodies are never lost across retry/classification, added per-provider credential accounts in `CredentialStore`, added provider preset selector + Show/Hide key toggle + pre-save validation in `AISettingsDialog`, and propagated `allow_saved_key_fallback=not self._key_cleared`.
- **Regression Tests:** `tests/unit/test_ai_provider.py`, `tests/ui/test_intent_chat_ui.py::test_ai_settings_dialog_provider_switch_show_key_and_validation`

### BUG-015 — Unreadable Dark Card Background & Low-Contrast Text in `IntentChatDock`
- **File:** `parto/ui/panels/intent_chat.py`
- **Root Cause:** `_IntentBubble` referenced a nonexistent palette token `pal.get("panel_bg", "#1e293b")` (always dark slate even in Light theme where `text` is `#18181b`), child `QLabel`s inherited global `QWidget { background-color; color }` rules from `palettes.py`, `_on_theme_changed()` did not refresh existing bubbles, and Light/Graphite `primary` accent bubbles (`#0284c7` / `#3b82f6` with `#ffffff`) fell below WCAG AA `4.5:1` contrast (`4.10:1` in Light).
- **Fix:** Replaced `panel_bg` with theme-aware `_compute_colors(pal)` using real palette keys (`surface`, `primary`, `primary_pressed`, `surface_raised`, `text`, `text_secondary`, `border`, `danger`), guaranteed WCAG `>= 4.5:1` text contrast across all 5 themes (`light`, `dark`, `graphite`, `midnight`, `nord`), scoped child `QLabel` QSS selectors to `#IntentBubbleUser`/`#IntentBubbleAssistant`, wired live bubble/scroll-feed theme updates in `_on_theme_changed()`, and synchronized Persian RTL / English LTR alignment.
- **Regression Test:** `tests/ui/test_intent_chat_ui.py::test_intent_chat_bubble_contrast_light_dark_states_and_rtl_multiline`

### BUG-016 — Native NLU Extraction, Substring Collision & Multi-Turn Clarification Merging
- **Files:** `parto/intent/normalization.py`, `parto/intent/recognizer.py`, `parto/intent/context.py`, `parto/intent/conversation.py`, `parto/intent/registry.py`, `parto/intent/executor.py`
- **Root Cause:**
  1. `cap.layer.rename` extracted target pronouns/nouns (`"this layer"`) as literal new names on `"Let's rename this layer"`.
  2. `ContextManager.merge_clarification_reply` treated full-sentence rename answers (e.g. `"اسمشو بذار پس‌زمینه"`) as literal layer names instead of extracting the name phrase.
  3. Substring matching `"it" in txt` inside `delete_targets` matched `"with"` alongside `"drop"` inside `"Add text with a drop shadow and export as PDF"`, misclassifying an unsupported-feature prompt as `cap.layer.delete`.
- **Fix:** Added `PersianLinguisticNormalizer`, `EnglishLinguisticNormalizer`, and `MixedLanguageProcessor`; rejected target-reference strings from rename extraction; parsed full-sentence rename clarification replies; switched short English delete targets (`it`, `this`, `that`) to token-exact matching while excluding `"drop shadow"`; gated `layer_index` injection strictly to `_LAYER_TARGETABLE_CAPS`; and added medium-confidence (`0.55..0.79`) confirmation plus unsupported-vs-vague separation.
- **Regression Tests:** `tests/integration/test_intent_nlu_upgrade.py` (all 5 tests)

