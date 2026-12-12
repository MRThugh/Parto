# Parto Development Roadmap

## Completed Milestones (`v0.3.1` + `[Unreleased]` `v0.4.0` Foundations)
- **Architecture 2.0 & Modular Subsystems**: Decoupled `parto.document`, `parto.layers`, `parto.brush`, `parto.actions`, `parto.commands`, and `parto.history` with coalescing and transactions.
- **Full Codebase Audit & Stabilization (`AUDIT_REPORT.md`, `BUGFIX_LOG.md`)**: Fixed lifecycle/thread-safety defects, `HistoryManager` clean-revision collision, `Toast`/`DockAnimator` signal safety, eraser alpha handling, palette `"P"` transparency preservation, canvas selection commands, and read-only SVG cache safety.
- **Localization Core & RTL Parity (`parto/localization/`)**: Full runtime EN/FA + LTR/RTL switching with 403/404 catalog parity and AST validation.
- **Multi-Layer Intent System (`parto/intent/`)**: Nine-layer decoupled EN/FA/mixed intent system with atomic rollback, anaphora resolution, clarification handling, and strict Architecture 2.0 routing.
- **Optional External AI Provider & Intent Chat UI**: Dual-mode engine (`NativeIntentProvider` offline default + `OpenAICompatibleProvider`), isolated `CredentialStore`, `AISettingsDialog`, and dockable `IntentChatDock` (`F6`).
- **Release & Packaging Engineering**: Standardized single pytest configuration in `pyproject.toml`, verified wheel asset inclusion (`.svg`, `locale.json`, entry points), and achieved **425/425 passing tests**.

## Upcoming Milestones (`v0.4.0` Release Track)
- Release tagging and binary desktop packaging (PyInstaller / AppImage / Windows installer scripts) once `v0.4.0` milestone sign-off occurs.
- Richer multi-modal intent workflows (mask-aware selection filters, preset selection via natural language, batch export plans).
- Expanded locale catalog contributions beyond `en` and `fa`.
