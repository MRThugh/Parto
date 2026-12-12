# Parto — Test & Release Verification Report

## Environment
- **Platform:** Linux (`QT_QPA_PLATFORM=offscreen`)
- **Python Runtime Verified:** Python `3.10.12` (`pyproject.toml` `requires-python = ">=3.10"`)
- **Framework Stack:** PySide6, Pillow, pillow-heif, NumPy, Babel, pytest `9.2.0`

## Automated Test Suite Results (`QT_QPA_PLATFORM=offscreen python3.10 -m pytest --tb=short -q`)

| Category | Count |
| :--- | :---: |
| **Passed** | **425** |
| **Failed** | **0** |
| **Skipped** | **0** |
| **Blocked by Environment** | **0** |

### Suite Breakdown
- **Unit Suites (`tests/unit/`)**: All passing — covers `parto.document`, `parto.layers`, `parto.brush`, `parto.history`, `parto.commands`, `parto.actions`, `parto.localization`, `parto.intent` (9 independent layer tests), `test_ai_provider.py`, and `test_version_consistency.py`.
- **Integration Suites (`tests/integration/`)**: All passing — covers application startup, Architecture 2.0 closure, document save/reload, layer & editing workflows, locale state preservation, and `test_intent_pipeline.py` (bilingual multi-step transactions, confirmation approve/cancel, undo/redo parity).
- **UI Suites (`tests/ui/`)**: All passing — covers `MainWindow`, dialogs, Brush Studio UI, contextual Brush menu, shortcuts, and `test_intent_chat_ui.py` (`F6` View toggle, EN/FA RTL switch, inline confirmations, `AISettingsDialog`).
- **Regression & Legacy Suites (`tests/regression/`, `tests/legacy/`)**: All passing — covers audit stabilization regressions (`test_stabilization_audit_fixes.py`), alpha/merge compositing, brush studio regression guarantees (`F9` prohibition preserved), and v0.3 legacy contracts.

## Packaging & Clean Installation Verification
- **Wheel Build:** `python3.10 -m pip wheel . --no-build-isolation --no-deps` -> Built `parto-0.3.1-py3-none-any.whl`.
- **Included Assets Verified Inside Wheel:**
  - All `parto/intent/` and `parto/intent/providers/` modules
  - All 20 `parto/resources/assets/spin_*.svg` assets
  - Both `parto/resources/locales/{en,fa}/locale.json` catalogs
  - Console/GUI entry point `parto = main:main` (`main.py`, `editor.py`, `icons.py`, `image.py`)
- **Isolated Clean Target Install Check:** Installed wheel with `--no-deps --ignore-installed` into clean directory `/tmp/parto_clean_site` and verified imports, `CapabilityRegistry` (`24` capabilities), and `LocalizationManager.get_available_locales()` (`['en', 'fa']`) outside repo root (`WHEEL_INTENT_OK 0.3.1 24 ['en', 'fa']`), then cleaned all temporary build/test artifacts.
