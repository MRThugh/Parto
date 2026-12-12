# parto/ui/panels/intent_chat.py
"""
Parto Multi-Layer Intent System — Intent Chat Dock Panel
Bilingual (EN / FA / RTL-LTR) conversational command panel integrated with
MainWindow, DockAnimator, ConversationManager, Dual-Mode Providers, ThemeManager,
and Architecture 2.0 Undo/Redo History.
Author: Ali Kamrani (MRThugh)
"""

from __future__ import annotations
import re
import threading
from typing import Any, Dict, List, Optional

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

_PERSIAN_CHAR_RE = re.compile(r"[\u0600-\u06FF]")


def _relative_luminance(hex_color: str) -> float:
    """Compute WCAG relative luminance [0.0..1.0] for a #RRGGBB hex color."""
    s = (hex_color or "").strip().lstrip("#")
    if len(s) != 6:
        return 0.1
    try:
        r = int(s[0:2], 16) / 255.0
        g = int(s[2:4], 16) / 255.0
        b = int(s[4:6], 16) / 255.0
    except ValueError:
        return 0.1

    def _lin(c: float) -> float:
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    return 0.2126 * _lin(r) + 0.7152 * _lin(g) + 0.0722 * _lin(b)


def contrast_ratio(hex_fg: str, hex_bg: str) -> float:
    """Return WCAG contrast ratio (>= 1.0) between foreground and background colors."""
    l1 = _relative_luminance(hex_fg)
    l2 = _relative_luminance(hex_bg)
    lighter, darker = max(l1, l2), min(l1, l2)
    return (lighter + 0.05) / (darker + 0.05)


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
    """Message card displaying user prompt or assistant explanation/result with full theme contrast."""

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
        self._text = text
        self._status = status
        self._steps_summary = steps_summary
        self.setFrameShape(QFrame.StyledPanel)
        self.setObjectName("IntentBubbleUser" if role == "user" else "IntentBubbleAssistant")

        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 8, 10, 8)
        lay.setSpacing(6)

        if status is not None:
            self.badge = QLabel(self._status_label(status), self)
            self.badge.setObjectName("IntentStatusBadge")
            self.badge.setMaximumWidth(240)
            lay.addWidget(self.badge, 0, Qt.AlignLeft)
        else:
            self.badge = None

        self.body = QLabel(text, self)
        self.body.setObjectName("IntentBubbleBody")
        self.body.setWordWrap(True)
        self.body.setTextInteractionFlags(Qt.TextSelectableByMouse)
        lay.addWidget(self.body)

        self.plan_lbl: Optional[QLabel] = None
        if steps_summary:
            self.plan_lbl = QLabel(steps_summary, self)
            self.plan_lbl.setObjectName("IntentBubbleSummary")
            self.plan_lbl.setWordWrap(True)
            self.plan_lbl.setTextInteractionFlags(Qt.TextSelectableByMouse)
            lay.addWidget(self.plan_lbl)

        self.btn_confirm: Optional[QPushButton] = None
        self.btn_cancel: Optional[QPushButton] = None
        if awaiting_confirmation:
            row = QHBoxLayout()
            row.setSpacing(8)
            self.btn_confirm = QPushButton(t("panel.intent.confirm", default="Confirm"), self)
            self.btn_confirm.setCursor(Qt.PointingHandCursor)
            self.btn_confirm.clicked.connect(self._handle_confirm)

            self.btn_cancel = QPushButton(t("panel.intent.cancel", default="Cancel"), self)
            self.btn_cancel.setCursor(Qt.PointingHandCursor)
            self.btn_cancel.clicked.connect(self._handle_cancel)

            row.addWidget(self.btn_confirm)
            row.addWidget(self.btn_cancel)
            row.addStretch(1)
            lay.addLayout(row)

        self._update_text_direction()
        self.apply_theme(get_theme_manager().get_palette())

    def _compute_colors(self, pal: Dict[str, str]) -> Dict[str, str]:
        """Resolve high-contrast theme-consistent background, foreground, and accent tokens."""
        surface = pal.get("surface", "#27272a")
        is_light = _relative_luminance(surface) > 0.45

        if self._role == "user":
            bg = pal.get("primary", "#0284c7")
            fg = pal.get("primary_text", "#ffffff")
            # Guarantee legible WCAG AA contrast (>= 4.5:1) across all 5 theme palettes
            if contrast_ratio(fg, bg) < 4.5:
                alt_fg = "#18181b" if _relative_luminance(bg) > 0.45 else "#ffffff"
                if contrast_ratio(alt_fg, bg) >= 4.5:
                    fg = alt_fg
                else:
                    pressed_bg = pal.get("primary_pressed", bg)
                    if contrast_ratio("#ffffff", pressed_bg) >= 4.5:
                        bg = pressed_bg
                        fg = "#ffffff"
                    else:
                        bg = pal.get("surface_raised", surface)
                        fg = pal.get("text", "#18181b" if is_light else "#f4f4f5")
            return {
                "bg": bg,
                "fg": fg,
                "summary_fg": fg,
                "border": pal.get("primary_hover", bg),
                "stripe": bg,
            }

        fg = pal.get("text", "#18181b" if is_light else "#f4f4f5")
        summary_fg = pal.get("text_secondary", "#52525b" if is_light else "#a1a1aa")
        border = pal.get("border", "#d4d4d8" if is_light else "#3f3f46")

        if self._status == IntentStatus.FAILED:
            bg = "#fef2f2" if is_light else "#2b191d"
            stripe = pal.get("danger", "#dc2626")
            border = "#fca5a5" if is_light else "#7f1d1d"
        elif self._status in (IntentStatus.AWAITING_CONFIRMATION, IntentStatus.NEEDS_CLARIFICATION):
            bg = "#fffbeb" if is_light else "#2b2315"
            stripe = "#d97706"
            border = "#fcd34d" if is_light else "#78350f"
        elif self._status == IntentStatus.COMPLETED:
            bg = "#f0fdf4" if is_light else surface
            stripe = "#16a34a"
            border = "#86efac" if is_light else border
        else:
            bg = surface
            stripe = pal.get("primary", "#0284c7")

        # Guarantee high text contrast on the resolved card background
        if contrast_ratio(fg, bg) < 4.5:
            fg = "#18181b" if _relative_luminance(bg) > 0.45 else "#f8fafc"
        if contrast_ratio(summary_fg, bg) < 3.5:
            summary_fg = "#3f3f46" if _relative_luminance(bg) > 0.45 else "#cbd5e1"

        return {
            "bg": bg,
            "fg": fg,
            "summary_fg": summary_fg,
            "border": border,
            "stripe": stripe,
        }

    def apply_theme(self, pal: Dict[str, str]) -> None:
        c = self._compute_colors(pal)
        self._resolved_colors = c
        obj = self.objectName()
        lm = get_localization_manager()
        is_rtl = lm.is_rtl or bool(_PERSIAN_CHAR_RE.search(self._text))
        stripe_rule = (
            f"border-right: 3px solid {c['stripe']};"
            if (is_rtl and self._role != "user")
            else (f"border-left: 3px solid {c['stripe']};" if self._role != "user" else "")
        )

        # Explicit child QLabel selectors override the global `QWidget { background-color; color }` rule!
        self.setStyleSheet(
            f"QFrame#{obj} {{ "
            f"background-color: {c['bg']}; color: {c['fg']}; "
            f"border: 1px solid {c['border']}; {stripe_rule} border-radius: 6px; padding: 4px; "
            f"}} "
            f"QFrame#{obj} QLabel#IntentBubbleBody {{ "
            f"background-color: transparent; color: {c['fg']}; border: none; font-size: 12px; "
            f"}} "
            f"QFrame#{obj} QLabel#IntentBubbleSummary {{ "
            f"background-color: transparent; color: {c['summary_fg']}; border: none; font-size: 11px; "
            f"}}"
        )

        if self.badge is not None and self._status is not None:
            badge_bg = self._status_color(self._status)
            self.badge.setStyleSheet(
                f"background-color: {badge_bg}; color: #ffffff; border: none; "
                "border-radius: 4px; padding: 2px 6px; font-size: 10px; font-weight: 600;"
            )

        if self.btn_confirm is not None:
            self.btn_confirm.setStyleSheet(
                "background-color: #16a34a; color: #ffffff; border: none; "
                "border-radius: 4px; padding: 5px 12px; font-weight: 600;"
            )
        if self.btn_cancel is not None:
            btn_bg = pal.get("surface_raised", "#475569")
            btn_fg = pal.get("text", "#ffffff")
            btn_bd = pal.get("border", "#64748b")
            self.btn_cancel.setStyleSheet(
                f"background-color: {btn_bg}; color: {btn_fg}; border: 1px solid {btn_bd}; "
                "border-radius: 4px; padding: 5px 12px;"
            )

    def _update_text_direction(self) -> None:
        lm = get_localization_manager()
        text_is_fa = bool(_PERSIAN_CHAR_RE.search(self._text))
        use_rtl = text_is_fa or lm.is_rtl
        direction = Qt.RightToLeft if use_rtl else Qt.LeftToRight
        align = (Qt.AlignRight if use_rtl else Qt.AlignLeft) | Qt.AlignVCenter
        self.setLayoutDirection(direction)
        self.body.setLayoutDirection(direction)
        self.body.setAlignment(align)
        if self.plan_lbl is not None:
            sum_rtl = bool(_PERSIAN_CHAR_RE.search(self._steps_summary)) or lm.is_rtl
            self.plan_lbl.setLayoutDirection(Qt.RightToLeft if sum_rtl else Qt.LeftToRight)
            self.plan_lbl.setAlignment((Qt.AlignRight if sum_rtl else Qt.AlignLeft) | Qt.AlignVCenter)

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
            IntentStatus.NEEDS_CLARIFICATION: "#b45309",
            IntentStatus.PROPOSED: "#0284c7",
            IntentStatus.AWAITING_CONFIRMATION: "#c2410c",
            IntentStatus.EXECUTING: "#1d4ed8",
            IntentStatus.COMPLETED: "#15803d",
            IntentStatus.FAILED: "#b91c1c",
            IntentStatus.CANCELLED: "#475569",
        }.get(status, "#475569")

    def retranslate_status(self) -> None:
        if self.badge is not None and self._status is not None:
            self.badge.setText(self._status_label(self._status))
        if self.btn_confirm is not None:
            self.btn_confirm.setText(t("panel.intent.confirm", default="Confirm"))
        if self.btn_cancel is not None:
            self.btn_cancel.setText(t("panel.intent.cancel", default="Cancel"))
        self._update_text_direction()
        self.apply_theme(get_theme_manager().get_palette())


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
        self._apply_theme()
        get_theme_manager().theme_changed.connect(self._on_theme_changed)

    def _init_ui(self) -> None:
        container = QWidget(self)
        container.setObjectName("IntentDockContainer")
        root = QVBoxLayout(container)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(8)

        # Header Bar: Mode indicator, Clear, Settings
        header = QHBoxLayout()
        header.setSpacing(6)
        self.lbl_mode = QLabel(self)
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
        self.scroll.setObjectName("IntentFeedScroll")
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)

        self.feed_container = QWidget(self.scroll)
        self.feed_container.setObjectName("IntentFeedContainer")
        self.feed_layout = QVBoxLayout(self.feed_container)
        self.feed_layout.setContentsMargins(6, 6, 6, 6)
        self.feed_layout.setSpacing(8)
        self.feed_layout.addStretch(1)
        self.scroll.setWidget(self.feed_container)
        root.addWidget(self.scroll, 1)

        # Processing / Cancellation Indicator Row
        self.busy_bar = QWidget(self)
        busy_lay = QHBoxLayout(self.busy_bar)
        busy_lay.setContentsMargins(2, 2, 2, 2)
        self.lbl_busy = QLabel(self)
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
        self.btn_send.setObjectName("PrimaryAction")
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

    def _apply_theme(self) -> None:
        pal = get_theme_manager().get_palette()
        sunken = pal.get("surface_sunken", pal.get("bg", "#18181b"))
        border = pal.get("border", "#3f3f46")
        primary = pal.get("primary", "#0284c7")
        text_sec = pal.get("text_secondary", "#a1a1aa")

        # Contrast-safe mode badge color (accent on dark themes, primary on light)
        mode_color = primary if _relative_luminance(sunken) > 0.45 else pal.get("accent", "#38bdf8")
        self.lbl_mode.setStyleSheet(f"font-size: 11px; font-weight: 600; color: {mode_color}; background: transparent;")
        self.lbl_busy.setStyleSheet(f"font-size: 11px; color: {text_sec}; background: transparent;")

        self.scroll.setStyleSheet(
            f"QScrollArea#IntentFeedScroll {{ "
            f"background-color: {sunken}; border: 1px solid {border}; border-radius: 6px; "
            f"}}"
        )
        self.feed_container.setStyleSheet(
            f"QWidget#IntentFeedContainer {{ background-color: {sunken}; border: none; }}"
        )
        for bubble in self._bubbles:
            bubble.apply_theme(pal)

    def _on_theme_changed(self, _: str) -> None:
        self._refresh_icons()
        self._apply_theme()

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
                if hasattr(self.credential_store, "delete_api_key_for_provider"):
                    self.credential_store.delete_api_key_for_provider(new_prefs.provider_type)
                else:
                    self.credential_store.delete_api_key()
            elif entered_key:
                if hasattr(self.credential_store, "set_api_key_for_provider"):
                    self.credential_store.set_api_key_for_provider(entered_key, new_prefs.provider_type)
                else:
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
