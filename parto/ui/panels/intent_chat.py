# parto/ui/panels/intent_chat.py
"""
Parto Multi-Layer Intent System — Intent Chat Dock Panel
Bilingual (EN / FA / RTL-LTR) conversational command panel integrated with
MainWindow, DockAnimator, ConversationManager, Dual-Mode Providers, and
Architecture 2.0 Undo/Redo History.
Author: Ali Kamrani (MRThugh)
"""

from __future__ import annotations
import threading
from typing import Any, List, Optional

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (
    QDockWidget,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ...intent.conversation import ConversationManager, PreparedTurn
from ...intent.models import ExecutionOutcome, IntentStatus
from ...intent.providers import create_provider_from_preferences
from ...intent.security import AIPreferences, AIPreferencesStore, CredentialStore
from ...localization import get_localization_manager, t
from ...resources.icons import get_parto_icon
from ...themes.manager import get_theme_manager
from ..dialogs.ai_settings import AISettingsDialog


class _IntentPrepareThread(QThread):
    """Runs Layers 2-3 (+ optional external AI HTTP call) strictly off the Qt UI thread."""

    turn_prepared = Signal(object)

    def __init__(
        self,
        conversation: ConversationManager,
        raw_text: str,
        context_snapshot: Any,
        cancel_event: threading.Event,
        parent: Optional[QWidget] = None,
    ):
        super().__init__(parent)
        self._conversation = conversation
        self._raw_text = raw_text
        self._context = context_snapshot
        self._cancel_event = cancel_event

    def run(self) -> None:
        prepared = self._conversation.prepare_turn(
            raw_text=self._raw_text,
            context=self._context,
            cancel_event=self._cancel_event,
        )
        self.turn_prepared.emit(prepared)


class _IntentBubble(QFrame):
    """Message card displaying user prompt or assistant outcome with status badge & confirmation."""

    confirm_clicked = Signal()
    cancel_clicked = Signal()

    def __init__(
        self,
        role: str,
        text: str,
        status: Optional[IntentStatus] = None,
        steps_summary: str = "",
        awaiting_confirmation: bool = False,
        parent: Optional[QWidget] = None,
    ):
        super().__init__(parent)
        self._role = role
        self._status = status
        self.setFrameShape(QFrame.StyledPanel)

        pal = get_theme_manager().get_palette()
        bg = pal.get("panel_bg", "#1e293b") if role != "user" else pal.get("accent", "#0284c7")
        fg = pal.get("text", "#f8fafc") if role != "user" else "#ffffff"
        border = pal.get("border", "#334155")
        self.setStyleSheet(
            f"QFrame {{ background-color: {bg}; color: {fg}; border: 1px solid {border}; border-radius: 6px; padding: 4px; }}"
        )

        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 8, 10, 8)
        lay.setSpacing(6)

        if status is not None:
            self.badge = QLabel(self._status_label(status), self)
            badge_bg = self._status_color(status)
            self.badge.setStyleSheet(
                f"background-color: {badge_bg}; color: #ffffff; border: none; "
                "border-radius: 4px; padding: 2px 6px; font-size: 10px; font-weight: 600;"
            )
            self.badge.setMaximumWidth(220)
            lay.addWidget(self.badge, 0, Qt.AlignLeft)
        else:
            self.badge = None

        self.body = QLabel(text, self)
        self.body.setWordWrap(True)
        self.body.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.body.setStyleSheet("border: none; background: transparent; font-size: 12px;")
        lay.addWidget(self.body)

        self.plan_lbl: Optional[QLabel] = None
        if steps_summary:
            self.plan_lbl = QLabel(steps_summary, self)
            self.plan_lbl.setWordWrap(True)
            self.plan_lbl.setStyleSheet(
                "border: none; background: transparent; color: #94a3b8; font-size: 11px;"
            )
            lay.addWidget(self.plan_lbl)

        self.btn_confirm: Optional[QPushButton] = None
        self.btn_cancel: Optional[QPushButton] = None
        if awaiting_confirmation:
            row = QHBoxLayout()
            row.setSpacing(8)
            self.btn_confirm = QPushButton(t("panel.intent.confirm", default="Confirm"), self)
            self.btn_confirm.setCursor(Qt.PointingHandCursor)
            self.btn_confirm.setStyleSheet(
                "background-color: #16a34a; color: #ffffff; border: none; border-radius: 4px; padding: 5px 12px; font-weight: 600;"
            )
            self.btn_confirm.clicked.connect(self._handle_confirm)

            self.btn_cancel = QPushButton(t("panel.intent.cancel", default="Cancel"), self)
            self.btn_cancel.setCursor(Qt.PointingHandCursor)
            self.btn_cancel.setStyleSheet(
                "background-color: #475569; color: #ffffff; border: none; border-radius: 4px; padding: 5px 12px;"
            )
            self.btn_cancel.clicked.connect(self._handle_cancel)

            row.addWidget(self.btn_confirm)
            row.addWidget(self.btn_cancel)
            row.addStretch(1)
            lay.addLayout(row)

    def _handle_confirm(self) -> None:
        self._disable_confirmation_buttons()
        self.confirm_clicked.emit()

    def _handle_cancel(self) -> None:
        self._disable_confirmation_buttons()
        self.cancel_clicked.emit()

    def _disable_confirmation_buttons(self) -> None:
        if self.btn_confirm is not None:
            self.btn_confirm.setEnabled(False)
        if self.btn_cancel is not None:
            self.btn_cancel.setEnabled(False)

    @staticmethod
    def _status_label(status: IntentStatus) -> str:
        key_map = {
            IntentStatus.RECOGNIZED: "panel.intent.status_recognized",
            IntentStatus.NEEDS_CLARIFICATION: "panel.intent.status_clarification",
            IntentStatus.PROPOSED: "panel.intent.status_proposed",
            IntentStatus.AWAITING_CONFIRMATION: "panel.intent.status_confirmation",
            IntentStatus.EXECUTING: "panel.intent.status_executing",
            IntentStatus.COMPLETED: "panel.intent.status_completed",
            IntentStatus.FAILED: "panel.intent.status_failed",
            IntentStatus.CANCELLED: "panel.intent.status_cancelled",
        }
        return t(key_map[status], default=status.value.replace("_", " ").title())

    @staticmethod
    def _status_color(status: IntentStatus) -> str:
        return {
            IntentStatus.RECOGNIZED: "#0284c7",
            IntentStatus.NEEDS_CLARIFICATION: "#d97706",
            IntentStatus.PROPOSED: "#0284c7",
            IntentStatus.AWAITING_CONFIRMATION: "#ea580c",
            IntentStatus.EXECUTING: "#2563eb",
            IntentStatus.COMPLETED: "#16a34a",
            IntentStatus.FAILED: "#dc2626",
            IntentStatus.CANCELLED: "#64748b",
        }.get(status, "#475569")

    def retranslate_status(self) -> None:
        if self.badge is not None and self._status is not None:
            self.badge.setText(self._status_label(self._status))
        if self.btn_confirm is not None:
            self.btn_confirm.setText(t("panel.intent.confirm", default="Confirm"))
        if self.btn_cancel is not None:
            self.btn_cancel.setText(t("panel.intent.cancel", default="Cancel"))


class IntentChatDock(QDockWidget):
    """Dockable bilingual Intent Assistant panel integrated cleanly with MainWindow."""

    def __init__(
        self,
        document: Any,
        main_window: Optional[Any] = None,
        prefs_store: Optional[AIPreferencesStore] = None,
        credential_store: Optional[CredentialStore] = None,
        parent: Optional[QWidget] = None,
    ):
        super().__init__(t("panel.intent.title", default="Command Assistant"), parent or main_window)
        self.setObjectName("IntentChatDock")
        self.setAllowedAreas(Qt.LeftDockWidgetArea | Qt.RightDockWidgetArea)

        self.document = document
        self.main_window = main_window
        self.prefs_store = prefs_store or AIPreferencesStore()
        self.credential_store = credential_store or CredentialStore()
        self.preferences: AIPreferences = self.prefs_store.load()

        provider = create_provider_from_preferences(self.preferences, self.credential_store)
        self.conversation = ConversationManager(
            permissions=self.preferences.permissions,
            provider=provider,
        )

        self._worker: Optional[_IntentPrepareThread] = None
        self._cancel_event = threading.Event()
        self._bubbles: List[_IntentBubble] = []

        self._init_ui()
        self.retranslate_ui()
        get_theme_manager().theme_changed.connect(self._on_theme_changed)

    def _init_ui(self) -> None:
        container = QWidget(self)
        root = QVBoxLayout(container)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(8)

        # Header Bar: Mode indicator, Clear, Settings
        header = QHBoxLayout()
        header.setSpacing(6)
        self.lbl_mode = QLabel(self)
        self.lbl_mode.setStyleSheet("font-size: 11px; font-weight: 600; color: #38bdf8;")
        header.addWidget(self.lbl_mode, 1)

        self.btn_clear = QPushButton(self)
        self.btn_clear.setCursor(Qt.PointingHandCursor)
        self.btn_clear.clicked.connect(self.clear_conversation)
        header.addWidget(self.btn_clear)

        self.btn_settings = QPushButton(self)
        self.btn_settings.setCursor(Qt.PointingHandCursor)
        self.btn_settings.clicked.connect(self.open_settings_dialog)
        header.addWidget(self.btn_settings)

        root.addLayout(header)

        # Scrollable Message History
        self.scroll = QScrollArea(self)
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)

        self.feed_container = QWidget(self.scroll)
        self.feed_layout = QVBoxLayout(self.feed_container)
        self.feed_layout.setContentsMargins(4, 4, 4, 4)
        self.feed_layout.setSpacing(8)
        self.feed_layout.addStretch(1)
        self.scroll.setWidget(self.feed_container)
        root.addWidget(self.scroll, 1)

        # Processing / Cancellation Indicator Row
        self.busy_bar = QWidget(self)
        busy_lay = QHBoxLayout(self.busy_bar)
        busy_lay.setContentsMargins(2, 2, 2, 2)
        self.lbl_busy = QLabel(self)
        self.lbl_busy.setStyleSheet("font-size: 11px; color: #94a3b8;")
        self.btn_cancel_run = QPushButton(self)
        self.btn_cancel_run.clicked.connect(self.cancel_active_request)
        busy_lay.addWidget(self.lbl_busy, 1)
        busy_lay.addWidget(self.btn_cancel_run)
        self.busy_bar.hide()
        root.addWidget(self.busy_bar)

        # Input Composer
        input_row = QHBoxLayout()
        input_row.setSpacing(6)
        self.input_edit = QLineEdit(self)
        self.input_edit.returnPressed.connect(self.send_current_input)
        self.btn_send = QPushButton(self)
        self.btn_send.setCursor(Qt.PointingHandCursor)
        self.btn_send.clicked.connect(self.send_current_input)
        input_row.addWidget(self.input_edit, 1)
        input_row.addWidget(self.btn_send)
        root.addLayout(input_row)

        self.setWidget(container)
        self._refresh_icons()

    def _refresh_icons(self) -> None:
        ic = get_theme_manager().get_icon_color()
        self.btn_settings.setIcon(get_parto_icon("adjust", ic, 14))

    def _on_theme_changed(self, _: str) -> None:
        self._refresh_icons()

    def _get_canvas_and_brush(self) -> tuple[Any, Any]:
        mw = self.main_window
        canvas = getattr(mw, "canvas", None) if mw else None
        brush = getattr(mw, "tool_brush", None) if mw else None
        return canvas, brush

    def send_current_input(self) -> None:
        text = self.input_edit.text().strip()
        if not text:
            return
        if self._worker is not None and self._worker.isRunning():
            return

        self.input_edit.clear()
        self._append_bubble(role="user", text=text)

        canvas, brush = self._get_canvas_and_brush()
        ctx_snap = self.conversation.context_manager.build_context(self.document, canvas, brush)
        self._cancel_event = threading.Event()
        self._set_busy(True)

        self._worker = _IntentPrepareThread(
            conversation=self.conversation,
            raw_text=text,
            context_snapshot=ctx_snap,
            cancel_event=self._cancel_event,
            parent=self,
        )
        self._worker.turn_prepared.connect(self._on_turn_prepared)
        self._worker.start()

    def _on_turn_prepared(self, prepared: PreparedTurn) -> None:
        self._set_busy(False)
        canvas, brush = self._get_canvas_and_brush()
        outcome = self.conversation.finalize_turn(
            prepared=prepared,
            document=self.document,
            canvas=canvas,
            brush_tool=brush,
            auto_confirm=False,
            cancel_event=self._cancel_event,
        )
        self._display_outcome(outcome)

    def cancel_active_request(self) -> None:
        self._cancel_event.set()
        self.conversation.request_cancel()

    def confirm_pending_plan(self) -> None:
        canvas, brush = self._get_canvas_and_brush()
        outcome = self.conversation.confirm_pending(
            document=self.document,
            canvas=canvas,
            brush_tool=brush,
            cancel_event=threading.Event(),
        )
        self._display_outcome(outcome)

    def cancel_pending_plan(self) -> None:
        outcome = self.conversation.cancel_pending()
        self._display_outcome(outcome)

    def _display_outcome(self, outcome: ExecutionOutcome) -> None:
        locale = get_localization_manager().current_locale
        msg = outcome.localized_message(locale)
        summary = ""
        if outcome.plan and outcome.plan.steps:
            summary = outcome.plan.summary_fa if locale.startswith("fa") else outcome.plan.summary_en
        awaiting = outcome.status == IntentStatus.AWAITING_CONFIRMATION
        bubble = self._append_bubble(
            role="assistant",
            text=msg,
            status=outcome.status,
            steps_summary=summary if summary != msg else "",
            awaiting_confirmation=awaiting,
        )
        if awaiting:
            bubble.confirm_clicked.connect(self.confirm_pending_plan)
            bubble.cancel_clicked.connect(self.cancel_pending_plan)

    def _append_bubble(
        self,
        role: str,
        text: str,
        status: Optional[IntentStatus] = None,
        steps_summary: str = "",
        awaiting_confirmation: bool = False,
    ) -> _IntentBubble:
        bubble = _IntentBubble(
            role=role,
            text=text,
            status=status,
            steps_summary=steps_summary,
            awaiting_confirmation=awaiting_confirmation,
            parent=self.feed_container,
        )
        # Insert right above trailing stretch
        insert_idx = max(0, self.feed_layout.count() - 1)
        self.feed_layout.insertWidget(insert_idx, bubble)
        self._bubbles.append(bubble)

        bar = self.scroll.verticalScrollBar()
        if bar is not None:
            bar.setValue(bar.maximum())
        return bubble

    def _set_busy(self, busy: bool) -> None:
        self.busy_bar.setVisible(busy)
        self.input_edit.setEnabled(not busy)
        self.btn_send.setEnabled(not busy)

    def clear_conversation(self) -> None:
        self.conversation.clear_history()
        for b in self._bubbles:
            self.feed_layout.removeWidget(b)
            b.deleteLater()
        self._bubbles.clear()

    def open_settings_dialog(self) -> None:
        dlg = AISettingsDialog(
            preferences=self.preferences,
            credential_store=self.credential_store,
            parent=self,
        )
        if dlg.exec():
            new_prefs, entered_key, key_cleared = dlg.get_result()
            if key_cleared and not entered_key:
                self.credential_store.delete_api_key()
            elif entered_key:
                self.credential_store.set_api_key(entered_key)
            self.preferences = new_prefs
            self.prefs_store.save(new_prefs)
            self.conversation.set_permissions(new_prefs.permissions)
            self.conversation.set_provider(
                create_provider_from_preferences(new_prefs, self.credential_store)
            )
            self._update_mode_label()

    def _update_mode_label(self) -> None:
        if self.preferences.ai_enabled and self.preferences.mode == "ai":
            txt = t("panel.intent.mode_ai", model=self.preferences.model, default=f"AI Mode ({self.preferences.model})")
        else:
            txt = t("panel.intent.mode_native", default="Native Offline Mode")
        self.lbl_mode.setText(txt)

    def retranslate_ui(self) -> None:
        lm = get_localization_manager()
        self.setLayoutDirection(Qt.RightToLeft if lm.is_rtl else Qt.LeftToRight)
        self.setWindowTitle(t("panel.intent.title", default="Command Assistant"))
        self.btn_clear.setText(t("panel.intent.clear", default="Clear"))
        self.btn_settings.setText(t("panel.intent.settings", default="AI Settings"))
        self.btn_settings.setToolTip(t("panel.intent.settings_tip", default="Configure External AI Provider and Agent Permissions"))
        self.lbl_busy.setText(t("panel.intent.processing", default="Processing command..."))
        self.btn_cancel_run.setText(t("panel.intent.cancel", default="Cancel"))
        self.input_edit.setPlaceholderText(
            t("panel.intent.placeholder", default="Type an editing command in English or Persian...")
        )
        self.btn_send.setText(t("panel.intent.send", default="Send"))
        self._update_mode_label()
        for b in self._bubbles:
            b.retranslate_status()

    def shutdown(self) -> None:
        if self._worker is not None and self._worker.isRunning():
            self._cancel_event.set()
            self._worker.wait(500)
