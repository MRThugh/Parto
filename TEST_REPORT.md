# Parto — Test, Benchmark & Verification Report

## Current Verification Environment (Hardening Pass)
- **Platform:** Linux container
- **Python Runtime Verified:** Python `3.11.2` (`pyproject.toml` `requires-python = ">=3.10"`)
- **Installed vs. Absent Packages in Container:**
  - Available: Python `3.11.2` standard library (`unittest`, `ast`, `compileall`, `zlib`, `json`, `urllib`, `tracemalloc`, etc.)
  - **Not Installed in Container:** `PySide6`, `Pillow` (`PIL`), `NumPy`, `keyring`, `pytest`
  - **Honest Scope Note:** Because `PySide6`, `Pillow`, `NumPy`, and `pytest` are absent from this container, Qt GUI runtime rendering, Pillow raster/compositing tests, and `pytest`-only suites (**53** test modules in `tests/`) could not execute at runtime here and were verified statically (`compileall` / `ast.parse`) where applicable. Pure-Python Intent, Persistence, Security, Workflow, and Localization Parity verification ran directly under Python `3.11.2`.

---

## Executed Pure-Python Automated Tests (`python3 -m unittest ... -v`)

| Suite File | Scope | Passed | Failed | Runtime |
| :--- | :--- | :---: | :---: | :---: |
| `tests/unit/test_conversation_persistence.py` | Schema v2 atomic save/load, v0/v1->v2 migration, `.bak` crash recovery, path traversal & secret scrubbing, thread safety, `ClarificationForm` restart continuity, session rename/delete | **6** | 0 | — |
| `tests/unit/test_intent_upgrade_unit.py` | Normalization/typo/ZWNJ, `OfflineKnowledgeBase`, `28` core capabilities, Universal Clarification Engine, DAG semantic deps / `PARTIAL` / `SKIPPED` / explicit `idempotency_key`, `validate_image_bytes` CRC/bomb checks, mocked image providers | **14** | 0 | — |
| `tests/unit/test_intent_security.py` | Prompt injection & spoofed `<tool_call>` blocking, credential isolation, `redact_secrets` scrubbing in audit & provider errors, path confinement, endpoint `user:pass@`/control-char rejection, upload privacy gate, corrupt reference image rejection | **7** | 0 | — |
| `tests/integration/test_intent_agentic_workflows.py` | Bilingual EN/FA/mixed NLU, atomic transaction rollback, zero-network offline guarantee, full restart persistence integration, `Document.add_layer` AST signature verification, create/edit/inpaint preview staging & privacy gate | **8** | 0 | — |
| **Total Pure-Python Verified (`unittest`)** | **4 Executed Test Modules** | **35** | **0** | **0.184s** |

---

## Static Compilation, UI Test Syntax & Localization Parity Verification

- **Bytecode Compilation (`python3 -m compileall -q parto tests`)**: Exit code `0` (zero syntax errors across all application and test modules).
- **UI Redesign Test Syntax (`ast.parse` on `tests/ui/test_intent_chat_redesigned_ui.py`)**: `UI_AST_OK` (updated APIs aligned with `_on_new_session`, `_display_outcome`, `AISettingsDialog(..., image_preferences=...)`, and `encode_solid_rgba_png`; runtime execution requires `PySide6`).
- **Localization Catalog & AST Verification (`parto.localization`)**:
  - `en/locale.json` & `fa/locale.json`: **449** translation entries (**458** recursively flattened leaf strings including `locale_info`).
  - `validate_catalog_parity`: `True` (missing in `fa`: `set()`, missing in `en`: `set()`).
  - `scan_codebase_translation_keys`: **419** statically referenced keys — `100%` covered in both `en` and `fa` (`0` missing).
  - `LanguageCatalogLoader.validate_placeholder_compatibility`: **0** mismatches.

---

## Measured Pure-Python Micro-Benchmarks (`time.perf_counter()` + `tracemalloc`, Python 3.11.2)

Measured across `N=100..500` iterations with warmups on a 3-clause bilingual pipeline (`create a new layer named Glow, rename it to RimLight, and set opacity to 65%`), `256×256` RGBA PNG (`857` bytes), and 10-message `ConversationSession` atomic disk I/O in a temporary directory:

| Operation | Iterations | Mean (ms) | p50 (ms) | p95 (ms) |
| :--- | :---: | :---: | :---: | :---: |
| `InputNormalizer.normalize` (EN) | 500 | 0.4235 | 0.3605 | 0.6040 |
| `InputNormalizer.normalize` (FA) | 500 | 0.5118 | 0.4501 | 0.6416 |
| `IntentRecognizer.recognize` (EN, 3 clauses) | 300 | 14.5571 | 14.0196 | 18.0719 |
| `IntentRecognizer.recognize` (FA, 3 clauses) | 300 | 11.0478 | 10.7779 | 13.6361 |
| `ActionPlanner.build_plan` (3-step DAG) | 500 | 0.6828 | 0.6472 | 0.7722 |
| `ActionPlanner.topological_sort` (3-step DAG) | 500 | 0.0395 | 0.0362 | 0.0503 |
| `PermissionValidator.validate_plan` | 500 | 0.1576 | 0.1524 | 0.1907 |
| `ExecutionAdapter.execute_plan` (3-step DAG E2E, in-memory doc) | 200 | 1.0462 | 1.0436 | 1.1291 |
| `validate_image_bytes` (`256×256` PNG, CRC32 + zlib) | 500 | 1.5318 | 1.4535 | 2.0052 |
| `JsonConversationRepository.save_conversation` (atomic disk write) | 100 | 2.4384 | 2.3485 | 3.0020 |
| `JsonConversationRepository.load_conversation` | 200 | 0.6529 | 0.6274 | 0.8166 |

- **`tracemalloc` over full benchmark run**: Current heap `86.78 KB`, peak heap `621.45 KB`.

---

## Historical Desktop Baseline (`v0.3.1` / Prior `pytest` Environment)

In environments with the full desktop stack installed (`PySide6`, `Pillow`, `pillow-heif`, `NumPy`, `Babel`, `pytest`), the prior `v0.3.1` + NLU baseline recorded `435` passing tests under `QT_QPA_PLATFORM=offscreen python3.10 -m pytest` and wheel packaging (`parto-0.3.1-py3-none-any.whl`). Full desktop re-verification of the updated GUI/Pillow tests (`tests/ui/test_intent_chat_redesigned_ui.py` and the `53` dependency-gated test modules) should be run in CI/desktop environments where those dependencies are present.
