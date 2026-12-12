# Parto Development Roadmap

## Completed Milestones (`v0.3.1` + `[Unreleased]` `v0.4.0` Foundations)
- **Architecture 2.0 & Modular Subsystems**: Decoupled `parto.document`, `parto.layers`, `parto.brush`, `parto.actions`, `parto.commands`, and `parto.history` with coalescing and transactions.
- **Full Codebase Audit & Stabilization (`AUDIT_REPORT.md`, `BUGFIX_LOG.md`)**: Fixed lifecycle/thread-safety defects, `HistoryManager` clean-revision collision, `Toast`/`DockAnimator` signal safety, eraser alpha handling, palette `"P"` transparency preservation, canvas selection commands, and read-only SVG cache safety.
- **Localization Core & RTL Parity (`parto/localization/`)**: Full runtime EN/FA + LTR/RTL switching with **449** translation entries (**458** leaf strings), **419** AST-covered keys, and 100% parity.
- **Multi-Layer Agentic Intent System (`parto/intent/`)**: Nine-layer decoupled EN/FA/mixed intent system with **28** core capabilities, schema-v2 atomic conversation persistence (`JsonConversationRepository`), semantic DAG planner with partial-failure skipping and explicit idempotency caching, structural binary image validation (`validate_image_bytes`), and strict Architecture 2.0 routing.
- **Optional External AI Provider, Image Gen & Intent Chat UI**: Dual-mode engine (`NativeIntentProvider` offline default + `OpenAICompatibleProvider`), decoupled image providers (`OpenAIImagesProvider`, `GeminiImagenProvider`, `Automatic1111LocalProvider`), isolated `CredentialStore`, secret redaction (`redact_secrets`), watchdog-guarded `QThread` workers, `AISettingsDialog`, and persistent `IntentChatDock` (`F6`) with session Rename/Delete controls.
- **Release & Verification Engineering**: Standardized single pytest configuration in `pyproject.toml`; pure-Python Intent/Persistence/Security suites verified (`35/35` passing under Python `3.11.2` `unittest`), with full GUI/Pillow runtime verification documented in `TEST_REPORT.md`.

## Upcoming Milestones (`v0.4.0` Release Track)
- Release tagging and binary desktop packaging (PyInstaller / AppImage / Windows installer scripts) once `v0.4.0` milestone sign-off occurs.
- Richer multi-modal intent workflows (mask-aware selection filters, preset selection via natural language, batch export plans).
- Expanded locale catalog contributions beyond `en` and `fa`.
