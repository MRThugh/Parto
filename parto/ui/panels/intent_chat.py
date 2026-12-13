# parto/ui/panels/intent_chat.py
"""
Parto Multi-Layer Intent System — Redesigned Agentic Creative Assistant Panel
Bilingual (EN / FA / RTL-LTR) workspace assistant integrated with MainWindow,
Multi-Session ConversationManager, Auto/Create/Edit/Control Domain Modes,
Universal Clarification Dynamic Forms, Non-Destructive Image Preview Cards
(Compare Original / Import as Layer / New Document / Regenerate / Reject),
Message Edit/Retry, Multi-line Composer + Attachments, ThemeManager (5 themes),
and Architecture 2.0 Undo/Redo History.
Author: Ali Kamrani (MRThugh)
"""

from __future__ import annotations
import io
import os
import re
import threading
from typing import Any, Callable, Dict, List, Optional, Set

from PySide6.QtCore import QEvent, QSize, Qt, QThread, QTimer, Signal, Slot
from PySide6.QtGui import QColor, QImage, QKeyEvent, QPixmap
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QColorDialog,
    QComboBox,
    QDockWidget,
    QDoubleSpinBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QSizePolicy,
    QSlider,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ...intent.conversation import ConversationManager, PreparedTurn
from ...intent.image_gen import create_image_provider_from_preferences, validate_image_bytes
from ...intent.models import (
    AssistantDomainMode,
    ClarificationForm,
    ExecutionOutcome,
    FieldWidgetType,
    FormFieldSpec,
    FormSubmission,
    ImagePreviewArtifact,
    IntentStatus,
    ParameterProvenance,
)
from ...intent.persistence import ConversationRepository, JsonConversationRepository
from ...intent.providers import create_provider_from_preferences
from ...intent.security import (
    AIPreferences,
    AIPreferencesStore,
    CredentialStore,
    ImageGenPreferences,
    ImageGenPreferencesStore,
    is_safe_reference_file,
    redact_secrets,
)
from ...localization import get_localization_manager, t
from ...resources.icons import get_parto_icon
from ...themes.manager import get_theme_manager
from ..animations import animate_expand_collapse, fade_in_widget, smooth_scroll_to_bottom
from ..dialogs.ai_settings import AISettingsDialog

_PERSIAN_CHAR_RE = re.compile(r"[\u0600-\u06FF]")


def _bidi_ltr(text: str) -> str:
    """Isolate technical/ASCII substrings cleanly inside RTL Persian runs."""
    return f"\u2066{text}\u2069" if text else ""


def format_compact_model_name(model_id: str) -> str:
    """Shorten verbose registry paths like accounts/.../models/llama-v3p1 into crisp model names."""
    raw = (model_id or "").strip()
    if not raw:
        return ""
    if "/models/" in raw:
        raw = raw.split("/models/", 1)[1]
    elif raw.startswith("models/"):
        raw = raw[len("models/"):]
    return raw


def _short_provider_tag(provider_type: str, ai_active: bool, is_fa: bool) -> str:
    if not ai_active:
        return "بومی" if is_fa else "Native"
    mapping = {
        "openai": "OpenAI",
        "openai_compatible": "AI",
        "openrouter": "OpenRouter",
        "groq": "Groq",
        "ollama": "Ollama",
        "gemini": "Gemini",
        "lmstudio": "LM Studio",
        "together": "Together",
        "fireworks": "Fireworks",
        "anthropic": "Claude",
        "custom": "Custom",
    }
    key = (provider_type or "openai_compatible").strip().lower()
    return mapping.get(key, key.replace("_", " ").title())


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


class _MultilinePromptEdit(QPlainTextEdit):
    """Multi-line prompt composer supporting Shift+Enter newline & Enter send with QLineEdit API compatibility."""

    returnPressed = Signal()
    focusChanged = Signal(bool)

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        fm = self.fontMetrics()
        self.setMinimumHeight(max(54, fm.lineSpacing() * 2 + 16))
        self.setMaximumHeight(92)
        self.setTabChangesFocus(True)

    def text(self) -> str:
        return self.toPlainText()

    def setText(self, text: str) -> None:
        self.setPlainText(text)

    def focusInEvent(self, event) -> None:
        super().focusInEvent(event)
        self.focusChanged.emit(True)

    def focusOutEvent(self, event) -> None:
        super().focusOutEvent(event)
        self.focusChanged.emit(False)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() in (Qt.Key_Return, Qt.Key_Enter) and not (event.modifiers() & Qt.ShiftModifier):
            event.accept()
            self.returnPressed.emit()
            return
        super().keyPressEvent(event)


class ModelIdentityChip(QFrame):
    """
    Compact, click-to-configure model identity badge replacing verbose raw status labels.
    Supports graceful middle-elision, responsive secondary-badge hiding at narrow widths,
    keyboard activation, and rich un-truncated tooltips in both EN and FA.
    """

    clicked = Signal()

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setObjectName("IntentModelChip")
        self.setFocusPolicy(Qt.StrongFocus)
        self.setCursor(Qt.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setMinimumWidth(0)

        fm = self.fontMetrics()
        self.setMinimumHeight(max(26, fm.height() + 10))

        self._ai_active: bool = False
        self._has_warning: bool = False
        self._provider_tag: str = "Native"
        self._compact_model: str = "Offline"
        self._full_model_fallback: str = "Native Offline"
        self._img_enabled: bool = False
        self._img_tag: str = ""

        lay = QHBoxLayout(self)
        lay.setContentsMargins(7, 2, 7, 2)
        lay.setSpacing(5)

        self.status_dot = QLabel(self)
        self.status_dot.setObjectName("IntentModelDot")
        self.status_dot.setFixedSize(7, 7)
        lay.addWidget(self.status_dot, 0, Qt.AlignVCenter)

        self.lbl_provider = QLabel(self)
        self.lbl_provider.setObjectName("IntentProviderBadge")
        self.lbl_provider.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        lay.addWidget(self.lbl_provider, 0, Qt.AlignVCenter)

        self.lbl_mode = QLabel(self)
        self.lbl_mode.setObjectName("IntentModelName")
        self.lbl_mode.setMinimumWidth(0)
        self.lbl_mode.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        lay.addWidget(self.lbl_mode, 1, Qt.AlignVCenter)

        self.lbl_img_badge = QLabel(self)
        self.lbl_img_badge.setObjectName("IntentImgBadge")
        self.lbl_img_badge.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self.lbl_img_badge.hide()
        lay.addWidget(self.lbl_img_badge, 0, Qt.AlignVCenter)

    def set_identity(
        self,
        ai_active: bool,
        provider_type: str,
        model: str,
        img_enabled: bool,
        img_provider: str,
        img_model: str,
        is_fa: bool,
    ) -> None:
        self._ai_active = ai_active
        self._has_warning = bool(ai_active and not (model or "").strip())
        self._provider_tag = _short_provider_tag(provider_type, ai_active, is_fa)

        if ai_active:
            compact_m = format_compact_model_name(model or "")
            self._compact_model = compact_m or ("بدون مدل" if is_fa else "Unconfigured")
            self._full_model_fallback = t(
                "panel.intent.mode_ai",
                model=model or self._compact_model,
                default=f"AI Mode ({model or self._compact_model})",
            )
            self.lbl_mode.setLayoutDirection(Qt.LeftToRight)
        else:
            self._compact_model = "آفلاین" if is_fa else "Offline"
            self._full_model_fallback = t("panel.intent.mode_native", default="Native Offline Mode")
            self.lbl_mode.setLayoutDirection(Qt.RightToLeft if is_fa else Qt.LeftToRight)

        self._img_enabled = bool(img_enabled and img_provider and img_provider != "none")
        self._img_tag = "+تصویر" if is_fa else "+Img"

        self.lbl_provider.setText(self._provider_tag)
        self.lbl_img_badge.setText(self._img_tag)

        # Build clean multiline tooltip without inventing new catalog keys
        tip_lines = [self._full_model_fallback]
        if ai_active:
            prov_label = t("dialog.ai_settings.provider", default="Provider:").rstrip(":：")
            model_label = t("dialog.ai_settings.model", default="Model:").rstrip(":：")
            tip_lines.append(f"{prov_label}: {self._provider_tag}")
            if model:
                tip_lines.append(f"{model_label}: {_bidi_ltr(model)}")
        if self._img_enabled:
            img_info = _bidi_ltr(f"{img_provider}" + (f" ({format_compact_model_name(img_model)})" if img_model else ""))
            img_title = t("dialog.ai_settings.tab_image_gen", default="Image Generation")
            tip_lines.append(f"{img_title}: {img_info}")
        tip_lines.append(t("panel.intent.settings_tip", default="Configure External AI Provider and Agent Permissions"))
        full_tip = "\n".join(tip_lines)
        self.setToolTip(full_tip)
        self.lbl_mode.setToolTip(full_tip)
        self.lbl_provider.setToolTip(full_tip)
        self.lbl_img_badge.setToolTip(full_tip)

        self._sync_responsive_display()
        self.apply_theme(get_theme_manager().get_palette())

    def _sync_responsive_display(self) -> None:
        w = self.width() if self.width() > 0 else 180
        show_provider = w >= 108
        show_img = self._img_enabled and w >= 158
        self.lbl_provider.setVisible(show_provider)
        self.lbl_img_badge.setVisible(show_img)

        used = 22  # margins + dot + spacing
        if show_provider:
            used += self.lbl_provider.sizeHint().width() + 6
        if show_img:
            used += self.lbl_img_badge.sizeHint().width() + 6
        avail = max(36, w - used)

        source_text = self._compact_model if show_provider else self._full_model_fallback
        elided = self.lbl_mode.fontMetrics().elidedText(source_text, Qt.ElideMiddle, avail)
        if self._ai_active and elided:
            self.lbl_mode.setText(_bidi_ltr(elided))
        else:
            self.lbl_mode.setText(elided)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._sync_responsive_display()

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.LeftButton and self.rect().contains(event.pos()):
            self.clicked.emit()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space):
            self.clicked.emit()
            event.accept()
            return
        super().keyPressEvent(event)

    def apply_theme(self, pal: Dict[str, str]) -> None:
        surface = pal.get("surface", "#27272a")
        raised = pal.get("surface_raised", surface)
        border = pal.get("border_subtle", pal.get("border", "#3f3f46"))
        primary = pal.get("primary", "#0284c7")
        accent = pal.get("accent", primary)
        text = pal.get("text", "#f4f4f5")
        text_sec = pal.get("text_secondary", "#a1a1aa")
        success = pal.get("success", "#16a34a")
        warning = pal.get("warning", "#d97706")

        if self._has_warning:
            dot_color = warning
        elif self._ai_active:
            dot_color = success
        else:
            dot_color = accent

        is_light = _relative_luminance(raised) > 0.45
        chip_fg = text if contrast_ratio(text, raised) >= 4.5 else ("#18181b" if is_light else "#f8fafc")
        badge_bg = pal.get("surface_sunken", pal.get("bg", "#18181b"))
        badge_fg = primary if is_light else accent
        if contrast_ratio(badge_fg, badge_bg) < 3.5:
            badge_fg = text

        self.setStyleSheet(
            f"QFrame#IntentModelChip {{ "
            f"background-color: {raised}; border: 1px solid {border}; border-radius: 6px; "
            f"}} "
            f"QFrame#IntentModelChip:hover, QFrame#IntentModelChip:focus {{ "
            f"border-color: {primary}; background-color: {surface}; "
            f"}} "
            f"QLabel#IntentModelDot {{ "
            f"background-color: {dot_color}; border: none; border-radius: 3px; "
            f"}} "
            f"QLabel#IntentProviderBadge {{ "
            f"background-color: {badge_bg}; color: {badge_fg}; border: none; "
            f"border-radius: 4px; padding: 1px 5px; font-size: 10px; font-weight: 700; "
            f"}} "
            f"QLabel#IntentModelName {{ "
            f"background-color: transparent; color: {chip_fg}; border: none; "
            f"font-size: 11px; font-weight: 600; "
            f"}} "
            f"QLabel#IntentImgBadge {{ "
            f"background-color: {badge_bg}; color: {text_sec}; border: none; "
            f"border-radius: 4px; padding: 1px 4px; font-size: 10px; font-weight: 600; "
            f"}}"
        )


class _IntentPrepareThread(QThread):
    """Runs Layers 2-3 (+ optional external AI HTTP call) strictly off the Qt UI thread."""

    turn_prepared = Signal(int, object)
    failed = Signal(int, str)

    def __init__(
        self,
        run_id: int,
        conversation: ConversationManager,
        raw_text: str,
        context_snapshot: Any,
        cancel_event: threading.Event,
        parent: Optional[QWidget] = None,
    ):
        super().__init__(parent)
        self._run_id = run_id
        self._conversation = conversation
        self._raw_text = raw_text
        self._context = context_snapshot
        self._cancel_event = cancel_event

    def run(self) -> None:
        try:
            prepared = self._conversation.prepare_turn(
                raw_text=self._raw_text,
                context=self._context,
                cancel_event=self._cancel_event,
            )
            if not self.isInterruptionRequested():
                self.turn_prepared.emit(self._run_id, prepared)
        except Exception as exc:
            if not self.isInterruptionRequested():
                self.failed.emit(self._run_id, redact_secrets(str(exc)))


class _AsyncCallableThread(QThread):
    """Runs blocking image generation/edit calls off the Qt UI thread."""

    completed = Signal(int, object)
    failed = Signal(int, str)

    def __init__(self, run_id: int, fn: Callable[[], ExecutionOutcome], parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._run_id = run_id
        self._fn = fn

    def run(self) -> None:
        try:
            outcome = self._fn()
            if not self.isInterruptionRequested():
                self.completed.emit(self._run_id, outcome)
        except Exception as exc:
            if not self.isInterruptionRequested():
                self.failed.emit(self._run_id, redact_secrets(str(exc)))


class _ClarificationFormWidget(QFrame):
    """Inline schema-driven form rendered dynamically from ClarificationForm."""

    submitted = Signal(object)  # FormSubmission
    cancelled = Signal(str)     # form_id

    def __init__(self, form: ClarificationForm, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._form = form
        self._getters: Dict[str, Callable[[], Any]] = {}
        self._prov_labels: List[QLabel] = []
        self.setFrameShape(QFrame.StyledPanel)
        self.setObjectName("IntentClarificationCard")

        lm = get_localization_manager()
        is_fa = lm.is_rtl
        self.setLayoutDirection(Qt.RightToLeft if is_fa else Qt.LeftToRight)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 10, 10, 10)
        lay.setSpacing(8)

        title = form.title_fa if is_fa and form.title_fa else form.title_en
        self.lbl_title = QLabel(title, self)
        self.lbl_title.setWordWrap(True)
        self.lbl_title.setStyleSheet("font-weight: 700; font-size: 12px; background: transparent;")
        lay.addWidget(self.lbl_title)

        desc = form.description_fa if is_fa and form.description_fa else form.description_en
        if desc:
            self.lbl_desc = QLabel(desc, self)
            self.lbl_desc.setWordWrap(True)
            self.lbl_desc.setStyleSheet("font-size: 11px; background: transparent;")
            lay.addWidget(self.lbl_desc)

        for field_spec in form.fields:
            self._build_field_row(lay, field_spec, is_fa)

        self.lbl_error = QLabel(self)
        self.lbl_error.setWordWrap(True)
        self.lbl_error.hide()
        lay.addWidget(self.lbl_error)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(6)
        btn_min_h = max(26, self.fontMetrics().height() + 10)
        self.btn_submit = QPushButton(t("panel.intent.form_apply", default="Apply & Continue"), self)
        self.btn_submit.setObjectName("PrimaryAction")
        self.btn_submit.setMinimumHeight(btn_min_h)
        self.btn_submit.setCursor(Qt.PointingHandCursor)
        self.btn_submit.clicked.connect(self._on_submit)

        self.btn_cancel = QPushButton(t("panel.intent.cancel", default="Cancel"), self)
        self.btn_cancel.setMinimumHeight(btn_min_h)
        self.btn_cancel.setCursor(Qt.PointingHandCursor)
        self.btn_cancel.clicked.connect(self._on_cancel)

        btn_row.addWidget(self.btn_submit)
        btn_row.addWidget(self.btn_cancel)
        btn_row.addStretch(1)
        lay.addLayout(btn_row)

        self.apply_theme(get_theme_manager().get_palette())

    def _build_field_row(self, parent_lay: QVBoxLayout, spec: FormFieldSpec, is_fa: bool) -> None:
        header = QHBoxLayout()
        label_txt = spec.label_fa if is_fa and spec.label_fa else spec.label_en
        if spec.required:
            label_txt += " *"
        lbl = QLabel(label_txt, self)
        lbl.setWordWrap(True)
        lbl.setMinimumWidth(0)
        lbl.setStyleSheet("font-size: 11px; font-weight: 600; background: transparent;")
        header.addWidget(lbl, 1)
        if spec.provenance != ParameterProvenance.DEFAULT:
            prov_key = f"panel.intent.prov_{spec.provenance.value}"
            prov_lbl = QLabel(t(prov_key, default=spec.provenance.value.title()), self)
            prov_lbl.setStyleSheet("font-size: 10px; background: transparent;")
            self._prov_labels.append(prov_lbl)
            header.addWidget(prov_lbl)
        parent_lay.addLayout(header)

        wt = spec.widget_type
        ctrl_min_h = max(26, self.fontMetrics().height() + 10)
        if wt in (FieldWidgetType.DROPDOWN, FieldWidgetType.ASPECT_RATIO, FieldWidgetType.RESOLUTION):
            combo = QComboBox(self)
            combo.setMinimumHeight(ctrl_min_h)
            for opt in spec.options:
                combo.addItem(opt.label_fa if is_fa else opt.label_en, opt.value)
            if spec.value is not None:
                idx = combo.findData(spec.value)
                if idx >= 0:
                    combo.setCurrentIndex(idx)
            parent_lay.addWidget(combo)
            self._getters[spec.name] = combo.currentData

        elif wt == FieldWidgetType.RADIO:
            group = QButtonGroup(self)
            box = QWidget(self)
            r_lay = QVBoxLayout(box)
            r_lay.setContentsMargins(2, 0, 2, 0)
            r_lay.setSpacing(4)
            buttons: List[tuple[QRadioButton, Any]] = []
            for idx, opt in enumerate(spec.options):
                rb = QRadioButton(opt.label_fa if is_fa else opt.label_en, box)
                if (spec.value is not None and opt.value == spec.value) or (spec.value is None and idx == 0):
                    rb.setChecked(True)
                group.addButton(rb)
                r_lay.addWidget(rb)
                buttons.append((rb, opt.value))
            parent_lay.addWidget(box)

            def _get_radio(btns=buttons) -> Any:
                for rb, val in btns:
                    if rb.isChecked():
                        return val
                return None

            self._getters[spec.name] = _get_radio

        elif wt in (FieldWidgetType.CHECKBOX, FieldWidgetType.TOGGLE):
            cb = QCheckBox(spec.label_fa if is_fa else spec.label_en, self)
            cb.setChecked(bool(spec.value))
            parent_lay.addWidget(cb)
            self._getters[spec.name] = cb.isChecked

        elif wt == FieldWidgetType.SLIDER:
            row = QHBoxLayout()
            is_float = isinstance(spec.default_value, float) or (spec.step is not None and spec.step < 1.0)
            scale = 100 if is_float else 1
            mn = int(round((spec.min_value if spec.min_value is not None else 0) * scale))
            mx = int(round((spec.max_value if spec.max_value is not None else 100) * scale))
            cur = int(round(float(spec.value if spec.value is not None else (spec.default_value or mn)) * scale))

            slider = QSlider(Qt.Horizontal, self)
            slider.setRange(mn, mx)
            slider.setValue(max(mn, min(mx, cur)))
            val_lbl = QLabel(self)
            val_lbl.setLayoutDirection(Qt.LeftToRight)
            val_lbl.setMinimumWidth(48)

            def _fmt(v: int, s=scale, u=spec.unit, fl=is_float) -> str:
                return f"{v / s:.2f}{u}" if fl else f"{v}{u}"

            val_lbl.setText(_fmt(slider.value()))
            slider.valueChanged.connect(lambda v, lbl_ref=val_lbl: lbl_ref.setText(_fmt(v)))
            row.addWidget(slider, 1)
            row.addWidget(val_lbl)
            parent_lay.addLayout(row)
            self._getters[spec.name] = (lambda sl=slider, s=scale, fl=is_float: (sl.value() / s if fl else sl.value()))

        elif wt == FieldWidgetType.NUMBER:
            is_float = isinstance(spec.default_value, float)
            if is_float:
                spin = QDoubleSpinBox(self)
                spin.setRange(spec.min_value or 0.0, spec.max_value or 10000.0)
                if spec.value is not None:
                    spin.setValue(float(spec.value))
            else:
                spin = QSpinBox(self)
                spin.setRange(int(spec.min_value or 0), int(spec.max_value or 16384))
                if spec.value is not None:
                    spin.setValue(int(float(spec.value)))
            spin.setLayoutDirection(Qt.LeftToRight)
            spin.setMinimumHeight(ctrl_min_h)
            if spec.unit:
                spin.setSuffix(f" {spec.unit}")
            parent_lay.addWidget(spin)
            self._getters[spec.name] = spin.value

        elif wt == FieldWidgetType.COLOR:
            row = QHBoxLayout()
            edit = QLineEdit(str(spec.value or "#0066FF"), self)
            edit.setLayoutDirection(Qt.LeftToRight)
            edit.setMinimumHeight(ctrl_min_h)
            btn_pick = QPushButton(t("panel.intent.pick_color", default="Pick..."), self)
            btn_pick.setMinimumHeight(ctrl_min_h)

            def _pick(ed=edit) -> None:
                c = QColorDialog.getColor(QColor(ed.text() or "#0066FF"), self)
                if c.isValid():
                    ed.setText(c.name().upper())

            btn_pick.clicked.connect(_pick)
            row.addWidget(edit, 1)
            row.addWidget(btn_pick)
            parent_lay.addLayout(row)
            self._getters[spec.name] = edit.text

        elif wt == FieldWidgetType.FILE:
            row = QHBoxLayout()
            edit = QLineEdit(str(spec.value or ""), self)
            edit.setMinimumHeight(ctrl_min_h)
            btn_browse = QPushButton(t("panel.intent.browse", default="Browse..."), self)
            btn_browse.setMinimumHeight(ctrl_min_h)

            def _browse(ed=edit) -> None:
                path, _ = QFileDialog.getOpenFileName(self, t("dialog.open.title", default="Open Image"), "", "Images (*.png *.jpg *.jpeg *.webp)")
                if path:
                    ed.setText(path)

            btn_browse.clicked.connect(_browse)
            row.addWidget(edit, 1)
            row.addWidget(btn_browse)
            parent_lay.addLayout(row)
            self._getters[spec.name] = edit.text

        else:
            edit = QLineEdit(str(spec.value or ""), self)
            edit.setMinimumHeight(ctrl_min_h)
            edit.setPlaceholderText(spec.placeholder_fa if is_fa and spec.placeholder_fa else spec.placeholder_en)
            parent_lay.addWidget(edit)
            self._getters[spec.name] = edit.text

    def show_error(self, msg: str) -> None:
        pal = get_theme_manager().get_palette()
        self.lbl_error.setStyleSheet(f"color: {pal.get('danger', '#ef4444')}; font-size: 11px; background: transparent;")
        self.lbl_error.setText(msg)
        self.lbl_error.show()

    def apply_theme(self, pal: Dict[str, str]) -> None:
        bg = pal.get("surface_raised", pal.get("surface", "#27272a"))
        fg = pal.get("text", "#f4f4f5")
        bd = pal.get("accent", pal.get("primary", "#0284c7"))
        text_sec = pal.get("text_secondary", pal.get("text_muted", "#a1a1aa"))
        if contrast_ratio(fg, bg) < 4.5:
            fg = "#18181b" if _relative_luminance(bg) > 0.45 else "#f8fafc"
        self.setStyleSheet(
            f"QFrame#IntentClarificationCard {{ background-color: {bg}; color: {fg}; border: 1px solid {bd}; border-radius: 6px; }}"
        )
        for prov_lbl in self._prov_labels:
            prov_lbl.setStyleSheet(f"font-size: 10px; color: {text_sec}; background: transparent;")

    def _on_submit(self) -> None:
        self.lbl_error.hide()
        values = {name: getter() for name, getter in self._getters.items()}
        self.submitted.emit(FormSubmission(form_id=self._form.form_id, capability_id=self._form.capability_id, values=values))

    def _on_cancel(self) -> None:
        self.btn_submit.setEnabled(False)
        self.btn_cancel.setEnabled(False)
        self.cancelled.emit(self._form.form_id)


class _ImagePreviewWidget(QFrame):
    """Non-destructive generated/edited image preview card with Compare & Import actions."""

    import_requested = Signal(str, str)    # preview_id, target_mode ("new_layer" | "new_document")
    regenerate_requested = Signal(str)   # preview_id
    reject_requested = Signal(str)       # preview_id

    def __init__(
        self,
        artifact: ImagePreviewArtifact,
        original_png: Optional[bytes] = None,
        parent: Optional[QWidget] = None,
    ):
        super().__init__(parent)
        self._artifact = artifact
        self._original_png = original_png
        self._showing_original = False
        self._current_bytes: bytes = artifact.image_bytes
        self.setFrameShape(QFrame.StyledPanel)
        self.setObjectName("IntentPreviewCard")

        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 10, 10, 10)
        lay.setSpacing(8)

        meta = f"{_bidi_ltr(f'{artifact.width}×{artifact.height}')} • {_bidi_ltr(artifact.mode.upper())}"
        self.lbl_meta = QLabel(meta, self)
        self.lbl_meta.setStyleSheet("font-size: 11px; font-weight: 600; background: transparent;")
        lay.addWidget(self.lbl_meta)

        self.lbl_image = QLabel(self)
        self.lbl_image.setAlignment(Qt.AlignCenter)
        self.lbl_image.setMinimumHeight(132)
        self.lbl_image.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self._set_pixmap_from_bytes(artifact.image_bytes)
        lay.addWidget(self.lbl_image)

        btn_min_h = max(26, self.fontMetrics().height() + 10)
        if original_png:
            self.btn_compare = QPushButton(t("panel.intent.preview_compare", default="Compare Original"), self)
            self.btn_compare.setCheckable(True)
            self.btn_compare.setMinimumHeight(btn_min_h)
            self.btn_compare.setIconSize(QSize(13, 13))
            self.btn_compare.toggled.connect(self._toggle_compare)
            lay.addWidget(self.btn_compare)
        else:
            self.btn_compare = None

        row1 = QHBoxLayout()
        row1.setSpacing(6)
        self.btn_as_layer = QPushButton(t("panel.intent.preview_import_layer", default="Import as Layer"), self)
        self.btn_as_layer.setObjectName("PrimaryAction")
        self.btn_as_layer.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.btn_as_layer.setMinimumWidth(0)
        self.btn_as_layer.setMinimumHeight(btn_min_h)
        self.btn_as_layer.setIconSize(QSize(13, 13))
        self.btn_as_layer.setCursor(Qt.PointingHandCursor)
        self.btn_as_layer.clicked.connect(lambda: self._emit_import("new_layer"))

        self.btn_as_doc = QPushButton(t("panel.intent.preview_import_doc", default="New Document"), self)
        self.btn_as_doc.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.btn_as_doc.setMinimumWidth(0)
        self.btn_as_doc.setMinimumHeight(btn_min_h)
        self.btn_as_doc.setIconSize(QSize(13, 13))
        self.btn_as_doc.setCursor(Qt.PointingHandCursor)
        self.btn_as_doc.clicked.connect(lambda: self._emit_import("new_document"))
        row1.addWidget(self.btn_as_layer)
        row1.addWidget(self.btn_as_doc)
        lay.addLayout(row1)

        row2 = QHBoxLayout()
        row2.setSpacing(6)
        self.btn_regen = QPushButton(t("panel.intent.preview_regenerate", default="Regenerate"), self)
        self.btn_regen.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.btn_regen.setMinimumWidth(0)
        self.btn_regen.setMinimumHeight(btn_min_h)
        self.btn_regen.setIconSize(QSize(13, 13))
        self.btn_regen.clicked.connect(lambda: self.regenerate_requested.emit(self._artifact.preview_id))
        self.btn_reject = QPushButton(t("panel.intent.preview_reject", default="Discard"), self)
        self.btn_reject.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.btn_reject.setMinimumWidth(0)
        self.btn_reject.setMinimumHeight(btn_min_h)
        self.btn_reject.setIconSize(QSize(13, 13))
        self.btn_reject.clicked.connect(self._on_reject)
        row2.addWidget(self.btn_regen)
        row2.addWidget(self.btn_reject)
        lay.addLayout(row2)

        self.apply_theme(get_theme_manager().get_palette())

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if self._current_bytes:
            self._set_pixmap_from_bytes(self._current_bytes)

    def _set_pixmap_from_bytes(self, raw: bytes) -> None:
        self._current_bytes = raw
        img = QImage.fromData(raw)
        if img.isNull():
            self.lbl_image.setText("[Preview Image]")
            return
        avail_w = max(160, min(260, self.width() - 24)) if self.width() > 40 else 220
        pix = QPixmap.fromImage(img).scaled(avail_w, 200, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        self.lbl_image.setPixmap(pix)

    def _toggle_compare(self, checked: bool) -> None:
        self._showing_original = checked
        if checked and self._original_png:
            self._set_pixmap_from_bytes(self._original_png)
        else:
            self._set_pixmap_from_bytes(self._artifact.image_bytes)

    def _emit_import(self, target_mode: str) -> None:
        self._lock_buttons()
        self.import_requested.emit(self._artifact.preview_id, target_mode)

    def _on_reject(self) -> None:
        self._lock_buttons()
        self.reject_requested.emit(self._artifact.preview_id)

    def _lock_buttons(self) -> None:
        for b in (self.btn_as_layer, self.btn_as_doc, self.btn_regen, self.btn_reject):
            b.setEnabled(False)

    def apply_theme(self, pal: Dict[str, str]) -> None:
        bg = pal.get("surface", "#27272a")
        fg = pal.get("text", "#f4f4f5")
        bd = pal.get("border", "#3f3f46")
        primary_fg = pal.get("primary_text", "#ffffff")
        danger = pal.get("danger", "#ef4444")
        if contrast_ratio(fg, bg) < 4.5:
            fg = "#18181b" if _relative_luminance(bg) > 0.45 else "#f8fafc"
        self.setStyleSheet(
            f"QFrame#IntentPreviewCard {{ background-color: {bg}; color: {fg}; border: 1px solid {bd}; border-radius: 6px; }}"
        )
        self.btn_as_layer.setIcon(get_parto_icon("layer-add", primary_fg, 13))
        self.btn_as_doc.setIcon(get_parto_icon("new", fg, 13))
        self.btn_regen.setIcon(get_parto_icon("reset", fg, 13))
        self.btn_reject.setIcon(get_parto_icon("layer-delete", danger, 13))
        if self.btn_compare is not None:
            self.btn_compare.setIcon(get_parto_icon("compare", fg, 13))


class _IntentBubble(QFrame):
    """Message card displaying user prompt or assistant explanation/result with full theme contrast."""

    confirm_clicked = Signal()
    cancel_clicked = Signal()
    edit_clicked = Signal(int, str)
    retry_clicked = Signal(str)

    def __init__(
        self,
        role: str,
        text: str,
        status: Optional[IntentStatus] = None,
        steps_summary: str = "",
        awaiting_confirmation: bool = False,
        message_index: int = -1,
        retry_prompt: Optional[str] = None,
        parent: Optional[QWidget] = None,
    ):
        super().__init__(parent)
        self._role = role
        self._text = text
        self._status = status
        self._steps_summary = steps_summary
        self._message_index = message_index
        self._retry_prompt = retry_prompt
        self.setFrameShape(QFrame.StyledPanel)
        self.setObjectName("IntentBubbleUser" if role == "user" else "IntentBubbleAssistant")

        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 8, 10, 8)
        lay.setSpacing(6)

        if status is not None:
            self.badge = QLabel(self._status_label(status), self)
            self.badge.setObjectName("IntentStatusBadge")
            self.badge.setMaximumWidth(260)
            self.badge.setMinimumHeight(max(20, self.badge.fontMetrics().height() + 4))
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
        btn_min_h = max(26, self.fontMetrics().height() + 10)
        if awaiting_confirmation:
            row = QHBoxLayout()
            row.setSpacing(8)
            self.btn_confirm = QPushButton(t("panel.intent.confirm", default="Confirm"), self)
            self.btn_confirm.setMinimumHeight(btn_min_h)
            self.btn_confirm.setCursor(Qt.PointingHandCursor)
            self.btn_confirm.clicked.connect(self._handle_confirm)

            self.btn_cancel = QPushButton(t("panel.intent.cancel", default="Cancel"), self)
            self.btn_cancel.setMinimumHeight(btn_min_h)
            self.btn_cancel.setCursor(Qt.PointingHandCursor)
            self.btn_cancel.clicked.connect(self._handle_cancel)

            row.addWidget(self.btn_confirm)
            row.addWidget(self.btn_cancel)
            row.addStretch(1)
            lay.addLayout(row)

        # Lightweight Edit / Retry controls without cluttering conversation
        self.btn_edit: Optional[QPushButton] = None
        self.btn_retry: Optional[QPushButton] = None
        if role == "user" and message_index >= 0:
            action_row = QHBoxLayout()
            action_row.addStretch(1)
            self.btn_edit = QPushButton(t("panel.intent.edit_msg", default="Edit"), self)
            self.btn_edit.setFlat(True)
            self.btn_edit.setMinimumHeight(20)
            self.btn_edit.setStyleSheet("font-size: 10px; padding: 2px 8px;")
            self.btn_edit.clicked.connect(lambda: self.edit_clicked.emit(self._message_index, self._text))
            action_row.addWidget(self.btn_edit)
            lay.addLayout(action_row)
        elif status == IntentStatus.FAILED and retry_prompt:
            action_row = QHBoxLayout()
            self.btn_retry = QPushButton(t("panel.intent.retry_msg", default="Retry"), self)
            self.btn_retry.setMinimumHeight(btn_min_h)
            self.btn_retry.setCursor(Qt.PointingHandCursor)
            self.btn_retry.clicked.connect(lambda: self.retry_clicked.emit(self._retry_prompt or ""))
            action_row.addWidget(self.btn_retry)
            action_row.addStretch(1)
            lay.addLayout(action_row)

        self._update_text_direction()
        self.apply_theme(get_theme_manager().get_palette())

    def _compute_colors(self, pal: Dict[str, str]) -> Dict[str, str]:
        """Resolve high-contrast theme-consistent background, foreground, and accent tokens."""
        surface = pal.get("surface", "#27272a")
        is_light = _relative_luminance(surface) > 0.45

        if self._role == "user":
            bg = pal.get("primary", "#0284c7")
            fg = pal.get("primary_text", "#ffffff")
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
        elif self._status in (IntentStatus.AWAITING_CONFIRMATION, IntentStatus.NEEDS_CLARIFICATION, IntentStatus.AWAITING_PREVIEW_DECISION):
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
                "border-radius: 4px; padding: 3px 8px; font-size: 10px; font-weight: 600;"
            )

        if self.btn_confirm is not None:
            succ = pal.get("success", "#16a34a")
            succ_hover = pal.get("success_hover", "#15803d")
            self.btn_confirm.setIcon(get_parto_icon("check", "#ffffff", 13))
            self.btn_confirm.setIconSize(QSize(13, 13))
            self.btn_confirm.setStyleSheet(
                f"QPushButton {{ background-color: {succ}; color: #ffffff; border: none; "
                f"border-radius: 4px; padding: 5px 12px; font-weight: 600; }} "
                f"QPushButton:hover {{ background-color: {succ_hover}; }}"
            )
        if self.btn_cancel is not None:
            btn_bg = pal.get("surface_raised", "#475569")
            btn_fg = pal.get("text", "#ffffff")
            btn_bd = pal.get("border", "#64748b")
            self.btn_cancel.setIcon(get_parto_icon("close", btn_fg, 13))
            self.btn_cancel.setIconSize(QSize(13, 13))
            self.btn_cancel.setStyleSheet(
                f"background-color: {btn_bg}; color: {btn_fg}; border: 1px solid {btn_bd}; "
                "border-radius: 4px; padding: 5px 12px;"
            )
        if self.btn_edit is not None:
            self.btn_edit.setIcon(get_parto_icon("rename", c["fg"], 11))
            self.btn_edit.setIconSize(QSize(11, 11))
            self.btn_edit.setStyleSheet(
                f"color: {c['fg']}; background: transparent; border: none; padding: 2px 8px; font-size: 10px;"
            )
        if self.btn_retry is not None:
            self.btn_retry.setIcon(get_parto_icon("reset", c["fg"], 12))
            self.btn_retry.setIconSize(QSize(12, 12))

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
            IntentStatus.AWAITING_PREVIEW_DECISION: "panel.intent.status_preview",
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
            IntentStatus.AWAITING_PREVIEW_DECISION: "#7c3aed",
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
        if self.btn_edit is not None:
            self.btn_edit.setText(t("panel.intent.edit_msg", default="Edit"))
        if self.btn_retry is not None:
            self.btn_retry.setText(t("panel.intent.retry_msg", default="Retry"))
        self._update_text_direction()
        self.apply_theme(get_theme_manager().get_palette())


class IntentChatDock(QDockWidget):
    """Dockable bilingual Agentic Creative Assistant panel integrated cleanly with MainWindow."""

    def __init__(
        self,
        document: Any,
        main_window: Optional[Any] = None,
        prefs_store: Optional[AIPreferencesStore] = None,
        credential_store: Optional[CredentialStore] = None,
        parent: Optional[QWidget] = None,
        img_prefs_store: Optional[ImageGenPreferencesStore] = None,
        repository: Optional[ConversationRepository] = None,
    ):
        super().__init__(t("panel.intent.title", default="Command Assistant"), parent or main_window)
        self.setObjectName("IntentChatDock")
        self.setAllowedAreas(Qt.LeftDockWidgetArea | Qt.RightDockWidgetArea)

        self.document = document
        self.main_window = main_window
        self.prefs_store = prefs_store or AIPreferencesStore()
        self.img_prefs_store = img_prefs_store or ImageGenPreferencesStore(base_dir=self.prefs_store.base_dir)
        self.credential_store = credential_store or CredentialStore()
        self.repository: ConversationRepository = repository or JsonConversationRepository(
            os.path.join(self.prefs_store.base_dir, "conversations")
        )
        self.preferences: AIPreferences = self.prefs_store.load()
        self.image_preferences: ImageGenPreferences = self.img_prefs_store.load()

        provider = create_provider_from_preferences(self.preferences, self.credential_store)
        img_provider = create_image_provider_from_preferences(self.image_preferences, self.credential_store)
        self.conversation = ConversationManager(
            permissions=self.preferences.permissions,
            provider=provider,
            image_provider=img_provider,
            repository=self.repository,
            auto_load=True,
        )

        self._worker: Optional[_IntentPrepareThread] = None
        self._async_exec_thread: Optional[_AsyncCallableThread] = None
        self._active_threads: Set[QThread] = set()
        self._run_seq: int = 0
        self._timed_out_run_ids: Set[int] = set()
        self._request_timer = QTimer(self)
        self._request_timer.setSingleShot(True)
        self._request_timer.timeout.connect(self._on_request_timeout)
        self._cancel_event = threading.Event()
        self._bubbles: List[_IntentBubble] = []
        self._extra_cards: List[QWidget] = []
        self._active_form_widget: Optional[_ClarificationFormWidget] = None
        self._attachment_path: Optional[str] = None
        self._editing_message_index: Optional[int] = None
        self._last_user_prompt: str = ""

        self._init_ui()
        self._sync_domain_combo_from_session()
        self._rebuild_feed_from_session()
        self.retranslate_ui()
        self._apply_theme()
        get_theme_manager().theme_changed.connect(self._on_theme_changed)

    def _init_ui(self) -> None:
        container = QWidget(self)
        container.setObjectName("IntentDockContainer")
        root = QVBoxLayout(container)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(6)

        ctrl_min_h = max(26, self.fontMetrics().height() + 10)

        # Header Row 1: Session selector + ghost session utilities + crisp Settings button
        header = QHBoxLayout()
        header.setSpacing(4)

        self.combo_session = QComboBox(self)
        self.combo_session.setMinimumWidth(80)
        self.combo_session.setMinimumHeight(ctrl_min_h)
        self.combo_session.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.combo_session.currentIndexChanged.connect(self._on_session_changed)
        header.addWidget(self.combo_session, 1)

        def _make_header_icon_btn(slot, obj_name: str = "IntentGhostIconBtn") -> QPushButton:
            btn = QPushButton(self)
            btn.setObjectName(obj_name)
            btn.setFixedSize(26, 26)
            btn.setIconSize(QSize(14, 14))
            btn.setCursor(Qt.PointingHandCursor)
            btn.clicked.connect(slot)
            return btn

        self.btn_new_session = _make_header_icon_btn(self._on_new_session)
        header.addWidget(self.btn_new_session)

        self.btn_rename_session = _make_header_icon_btn(self._on_rename_session)
        header.addWidget(self.btn_rename_session)

        self.btn_delete_session = _make_header_icon_btn(self._on_delete_session)
        header.addWidget(self.btn_delete_session)

        self.btn_settings = _make_header_icon_btn(self.open_settings_dialog, obj_name="IntentHeaderIconBtn")
        header.addWidget(self.btn_settings)

        root.addLayout(header)

        # Header Row 2: Domain Mode selector + Interactive ModelIdentityChip + History / Clear / Help utilities
        sub_header = QHBoxLayout()
        sub_header.setSpacing(4)

        self.combo_domain = QComboBox(self)
        self.combo_domain.setMinimumWidth(68)
        self.combo_domain.setMinimumHeight(ctrl_min_h)
        self.combo_domain.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.combo_domain.setMinimumContentsLength(4)
        self.combo_domain.addItem("", AssistantDomainMode.AUTO.value)
        self.combo_domain.addItem("", AssistantDomainMode.CREATE.value)
        self.combo_domain.addItem("", AssistantDomainMode.EDIT.value)
        self.combo_domain.addItem("", AssistantDomainMode.CONTROL.value)
        self.combo_domain.currentIndexChanged.connect(self._on_domain_changed)
        sub_header.addWidget(self.combo_domain)

        self.model_chip = ModelIdentityChip(self)
        self.model_chip.clicked.connect(self.open_settings_dialog)
        # Keep lbl_mode alias pointing to the inner label so existing tests/selectors remain intact
        self.lbl_mode = self.model_chip.lbl_mode
        sub_header.addWidget(self.model_chip, 1)

        self.btn_undo = _make_header_icon_btn(self._on_quick_undo)
        sub_header.addWidget(self.btn_undo)

        self.btn_redo = _make_header_icon_btn(self._on_quick_redo)
        sub_header.addWidget(self.btn_redo)

        self.btn_clear = _make_header_icon_btn(self.clear_conversation)
        sub_header.addWidget(self.btn_clear)

        self.btn_help = _make_header_icon_btn(self._on_show_capabilities)
        sub_header.addWidget(self.btn_help)

        root.addLayout(sub_header)

        # Hairline header separator
        self.header_divider = QFrame(self)
        self.header_divider.setObjectName("IntentHeaderDivider")
        self.header_divider.setFrameShape(QFrame.HLine)
        self.header_divider.setFixedHeight(1)
        root.addWidget(self.header_divider)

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

        # Processing / Progress / Cancellation Bar
        self.busy_bar = QWidget(self)
        busy_lay = QVBoxLayout(self.busy_bar)
        busy_lay.setContentsMargins(2, 2, 2, 2)
        busy_lay.setSpacing(3)
        busy_top = QHBoxLayout()
        self.lbl_busy = QLabel(self)
        self.lbl_busy.setMinimumWidth(0)
        self.btn_cancel_run = QPushButton(self)
        self.btn_cancel_run.setMinimumHeight(max(24, self.fontMetrics().height() + 8))
        self.btn_cancel_run.setIconSize(QSize(12, 12))
        self.btn_cancel_run.clicked.connect(self.cancel_active_request)
        busy_top.addWidget(self.lbl_busy, 1)
        busy_top.addWidget(self.btn_cancel_run)
        busy_lay.addLayout(busy_top)
        self.progress_bar = QProgressBar(self)
        self.progress_bar.setRange(0, 0)
        self.progress_bar.setFixedHeight(5)
        self.progress_bar.setTextVisible(False)
        busy_lay.addWidget(self.progress_bar)
        self.busy_bar.hide()
        root.addWidget(self.busy_bar)

        # Optional Attachment Banner
        self.attach_bar = QFrame(self)
        self.attach_bar.setObjectName("IntentAttachBanner")
        att_lay = QHBoxLayout(self.attach_bar)
        att_lay.setContentsMargins(8, 3, 4, 3)
        att_lay.setSpacing(6)
        self.lbl_attachment = QLabel(self)
        self.lbl_attachment.setMinimumWidth(0)
        self.btn_clear_attach = QPushButton(self)
        self.btn_clear_attach.setObjectName("IntentGhostIconBtn")
        self.btn_clear_attach.setFixedSize(22, 22)
        self.btn_clear_attach.setIconSize(QSize(12, 12))
        self.btn_clear_attach.setCursor(Qt.PointingHandCursor)
        self.btn_clear_attach.clicked.connect(self._clear_attachment)
        att_lay.addWidget(self.lbl_attachment, 1)
        att_lay.addWidget(self.btn_clear_attach)
        self.attach_bar.hide()
        root.addWidget(self.attach_bar)

        # Unified Multi-line Composer Card (editor + footer inside one coherent frame)
        self.composer_frame = QFrame(self)
        self.composer_frame.setObjectName("IntentComposerFrame")
        self.composer_frame.setProperty("focused", False)
        comp_lay = QVBoxLayout(self.composer_frame)
        comp_lay.setContentsMargins(6, 6, 6, 6)
        comp_lay.setSpacing(4)

        self.input_edit = _MultilinePromptEdit(self.composer_frame)
        self.input_edit.setObjectName("IntentComposerInput")
        self.input_edit.returnPressed.connect(self.send_current_input)
        self.input_edit.focusChanged.connect(self._on_composer_focus_changed)
        comp_lay.addWidget(self.input_edit)

        composer_footer = QHBoxLayout()
        composer_footer.setContentsMargins(2, 0, 2, 0)
        composer_footer.setSpacing(6)
        self.btn_attach = QPushButton(self.composer_frame)
        self.btn_attach.setObjectName("IntentAttachBtn")
        self.btn_attach.setMinimumHeight(ctrl_min_h)
        self.btn_attach.setIconSize(QSize(14, 14))
        self.btn_attach.setCursor(Qt.PointingHandCursor)
        self.btn_attach.clicked.connect(self._on_pick_attachment)
        composer_footer.addWidget(self.btn_attach)

        composer_footer.addStretch(1)

        self.btn_send = QPushButton(self.composer_frame)
        self.btn_send.setObjectName("PrimaryAction")
        self.btn_send.setMinimumHeight(ctrl_min_h)
        self.btn_send.setIconSize(QSize(14, 14))
        self.btn_send.setCursor(Qt.PointingHandCursor)
        self.btn_send.clicked.connect(self.send_current_input)
        composer_footer.addWidget(self.btn_send)
        comp_lay.addLayout(composer_footer)

        root.addWidget(self.composer_frame)

        self.setWidget(container)
        self._refresh_sessions_combo()
        self._refresh_icons()

    def _on_composer_focus_changed(self, has_focus: bool) -> None:
        if hasattr(self, "composer_frame"):
            self.composer_frame.setProperty("focused", has_focus)
            style = self.composer_frame.style()
            if style is not None:
                style.unpolish(self.composer_frame)
                style.polish(self.composer_frame)
            self.composer_frame.update()

    def _refresh_icons(self) -> None:
        pal = get_theme_manager().get_palette()
        ic = get_theme_manager().get_icon_color()
        primary_fg = pal.get("primary_text", "#ffffff")
        danger = pal.get("danger", "#ef4444")

        self.btn_new_session.setIcon(get_parto_icon("add", ic, 14))
        self.btn_rename_session.setIcon(get_parto_icon("rename", ic, 14))
        self.btn_delete_session.setIcon(get_parto_icon("layer-delete", danger, 14))
        self.btn_settings.setIcon(get_parto_icon("settings", ic, 14))
        self.btn_undo.setIcon(get_parto_icon("undo", ic, 14))
        self.btn_redo.setIcon(get_parto_icon("redo", ic, 14))
        self.btn_clear.setIcon(get_parto_icon("clear", ic, 14))
        self.btn_help.setIcon(get_parto_icon("help", ic, 14))
        self.btn_clear_attach.setIcon(get_parto_icon("close", ic, 12))
        self.btn_attach.setIcon(get_parto_icon("attach", ic, 14))
        self.btn_send.setIcon(get_parto_icon("send", primary_fg, 14))
        self.btn_cancel_run.setIcon(get_parto_icon("close", ic, 12))

    def _is_busy(self) -> bool:
        return any(th.isRunning() for th in list(self._active_threads))

    def _update_session_buttons_state(self) -> None:
        busy = self._is_busy()
        session_count = len(self.conversation.list_sessions())
        self.combo_session.setEnabled(not busy)
        self.btn_new_session.setEnabled(not busy)
        self.btn_rename_session.setEnabled(not busy)
        self.btn_delete_session.setEnabled((not busy) and session_count > 1)
        self.btn_clear.setEnabled(not busy)
        self.combo_domain.setEnabled(not busy)

    def _sync_domain_combo_from_session(self) -> None:
        dom_idx = self.combo_domain.findData(self.conversation.domain_mode.value)
        if dom_idx >= 0:
            self.combo_domain.blockSignals(True)
            self.combo_domain.setCurrentIndex(dom_idx)
            self.combo_domain.blockSignals(False)

    def _refresh_sessions_combo(self) -> None:
        self.combo_session.blockSignals(True)
        try:
            self.combo_session.clear()
            active_id = self.conversation.active_session.session_id
            active_idx = 0
            for idx, sess in enumerate(self.conversation.list_sessions()):
                self.combo_session.addItem(sess.title, sess.session_id)
                if sess.session_id == active_id:
                    active_idx = idx
            self.combo_session.setCurrentIndex(active_idx)
        finally:
            self.combo_session.blockSignals(False)
        self._update_session_buttons_state()

    def _on_new_session(self) -> None:
        if self._is_busy():
            return
        self.conversation.create_session()
        self._refresh_sessions_combo()
        self._sync_domain_combo_from_session()
        self._rebuild_feed_from_session()

    def _on_rename_session(self) -> None:
        if self._is_busy():
            return
        sess = self.conversation.active_session
        new_title, ok = QInputDialog.getText(
            self,
            t("panel.intent.rename_session", default="Rename Chat"),
            t("panel.intent.rename_session_prompt", default="Enter a new name for this conversation:"),
            QLineEdit.Normal,
            sess.title,
        )
        if ok and new_title.strip():
            if self.conversation.rename_session(sess.session_id, new_title.strip()):
                self._refresh_sessions_combo()

    def _on_delete_session(self) -> None:
        if self._is_busy():
            return
        sessions = self.conversation.list_sessions()
        if len(sessions) <= 1:
            return
        sess = self.conversation.active_session
        ans = QMessageBox.question(
            self,
            t("panel.intent.delete_session", default="Delete Chat"),
            t("panel.intent.delete_session_confirm", title=sess.title, default=f"Delete conversation '{sess.title}'?"),
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if ans == QMessageBox.Yes:
            if self.conversation.delete_session(sess.session_id):
                self._refresh_sessions_combo()
                self._sync_domain_combo_from_session()
                self._rebuild_feed_from_session()

    def _on_session_changed(self, idx: int) -> None:
        if self._is_busy():
            self._refresh_sessions_combo()
            return
        sid = self.combo_session.itemData(idx)
        if sid and sid != self.conversation.active_session.session_id:
            if self.conversation.switch_session(str(sid)):
                self._sync_domain_combo_from_session()
                self._rebuild_feed_from_session()
                self._update_session_buttons_state()

    def _on_domain_changed(self) -> None:
        val = str(self.combo_domain.currentData() or "auto")
        self.conversation.set_domain_mode(val)

    def _on_quick_undo(self) -> None:
        if self.document is not None and hasattr(self.document, "undo"):
            self.document.undo()

    def _on_quick_redo(self) -> None:
        if self.document is not None and hasattr(self.document, "redo"):
            self.document.redo()

    def _on_show_capabilities(self) -> None:
        self.input_edit.setText("what can you do" if not get_localization_manager().is_rtl else "راهنما")
        self.send_current_input()

    def _on_pick_attachment(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            t("dialog.open.title", default="Open Image"),
            "",
            "Images (*.png *.jpg *.jpeg *.webp)",
        )
        if path:
            self._attachment_path = path
            self.lbl_attachment.setText(os.path.basename(path))
            animate_expand_collapse(self.attach_bar, True, duration_ms=130)

    def _clear_attachment(self) -> None:
        self._attachment_path = None
        self.lbl_attachment.clear()
        animate_expand_collapse(self.attach_bar, False, duration_ms=120)

    def _apply_theme(self) -> None:
        pal = get_theme_manager().get_palette()
        sunken = pal.get("surface_sunken", pal.get("bg", "#18181b"))
        surface = pal.get("surface", "#27272a")
        raised = pal.get("surface_raised", surface)
        border = pal.get("border", "#3f3f46")
        border_subtle = pal.get("border_subtle", border)
        primary = pal.get("primary", "#0284c7")
        text = pal.get("text", "#f4f4f5")
        text_sec = pal.get("text_secondary", "#a1a1aa")

        mode_color = primary if _relative_luminance(sunken) > 0.45 else pal.get("accent", "#38bdf8")
        self.lbl_busy.setStyleSheet(f"font-size: 11px; color: {text_sec}; background: transparent;")
        self.lbl_attachment.setStyleSheet(f"font-size: 11px; font-weight: 600; color: {mode_color}; background: transparent;")
        self.header_divider.setStyleSheet(
            f"QFrame#IntentHeaderDivider {{ background-color: {border_subtle}; border: none; max-height: 1px; }}"
        )

        container = self.widget()
        if container is not None:
            container.setStyleSheet(
                f"QPushButton#IntentHeaderIconBtn {{ "
                f"background-color: {raised}; border: 1px solid {border_subtle}; border-radius: 5px; padding: 0px; "
                f"}} "
                f"QPushButton#IntentHeaderIconBtn:hover {{ "
                f"border-color: {primary}; background-color: {surface}; "
                f"}} "
                f"QPushButton#IntentHeaderIconBtn:disabled {{ "
                f"background-color: transparent; border-color: {border_subtle}; "
                f"}} "
                f"QPushButton#IntentGhostIconBtn {{ "
                f"background-color: transparent; border: 1px solid transparent; border-radius: 5px; padding: 0px; "
                f"}} "
                f"QPushButton#IntentGhostIconBtn:hover {{ "
                f"background-color: {raised}; border-color: {border_subtle}; "
                f"}} "
                f"QPushButton#IntentGhostIconBtn:pressed {{ "
                f"background-color: {surface}; "
                f"}} "
                f"QPushButton#IntentGhostIconBtn:disabled {{ "
                f"background-color: transparent; border-color: transparent; "
                f"}} "
                f"QPushButton#IntentAttachBtn {{ "
                f"background-color: transparent; border: 1px solid transparent; border-radius: 5px; padding: 3px 8px; "
                f"}} "
                f"QPushButton#IntentAttachBtn:hover {{ "
                f"background-color: {surface}; border-color: {border_subtle}; "
                f"}} "
                f"QFrame#IntentAttachBanner {{ "
                f"background-color: {raised}; border: 1px solid {border_subtle}; border-radius: 6px; "
                f"}} "
                f"QFrame#IntentComposerFrame {{ "
                f"background-color: {raised}; border: 1px solid {border}; border-radius: 8px; "
                f"}} "
                f"QFrame#IntentComposerFrame[focused='true'] {{ "
                f"border-color: {primary}; "
                f"}} "
                f"QPlainTextEdit#IntentComposerInput {{ "
                f"background-color: transparent; color: {text}; border: none; padding: 2px 4px; "
                f"}}"
            )

        self.model_chip.apply_theme(pal)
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
        for card in self._extra_cards:
            if hasattr(card, "apply_theme"):
                card.apply_theme(pal)

    def _on_theme_changed(self, _: str) -> None:
        self._refresh_icons()
        self._apply_theme()

    def _get_canvas_and_brush(self) -> tuple[Any, Any]:
        mw = self.main_window
        canvas = getattr(mw, "canvas", None) if mw else None
        brush = getattr(mw, "tool_brush", None) if mw else None
        return canvas, brush

    def _request_timeout_ms(self) -> int:
        base_sec = max(float(self.preferences.timeout_seconds), float(self.image_preferences.timeout_seconds), 15.0)
        return int((base_sec + 10.0) * 1000)

    def _start_prepare_worker(self, text: str, ctx_snap: Any) -> None:
        self._run_seq += 1
        run_id = self._run_seq
        worker = _IntentPrepareThread(
            run_id=run_id,
            conversation=self.conversation,
            raw_text=text,
            context_snapshot=ctx_snap,
            cancel_event=self._cancel_event,
            parent=self,
        )
        self._worker = worker
        self._active_threads.add(worker)
        worker.turn_prepared.connect(self._on_turn_prepared)
        worker.failed.connect(self._on_worker_error)
        worker.finished.connect(self._on_worker_thread_finished)
        self._request_timer.start(self._request_timeout_ms())
        worker.start()

    def _start_async_exec_worker(self, fn: Callable[[], ExecutionOutcome]) -> None:
        self._run_seq += 1
        run_id = self._run_seq
        thread = _AsyncCallableThread(run_id=run_id, fn=fn, parent=self)
        self._async_exec_thread = thread
        self._active_threads.add(thread)
        thread.completed.connect(self._on_async_exec_done)
        thread.failed.connect(self._on_worker_error)
        thread.finished.connect(self._on_worker_thread_finished)
        self._request_timer.start(self._request_timeout_ms())
        thread.start()

    @Slot()
    def _on_worker_thread_finished(self) -> None:
        thread = self.sender()
        if isinstance(thread, QThread):
            thread.wait(50)
            self._active_threads.discard(thread)
            if self._worker is thread:
                self._worker = None
            if self._async_exec_thread is thread:
                self._async_exec_thread = None
            thread.deleteLater()
            if not self._is_busy():
                self._set_busy(False)
            self._update_session_buttons_state()

    def _on_request_timeout(self) -> None:
        self._timed_out_run_ids.add(self._run_seq)
        self.cancel_active_request()
        for th in list(self._active_threads):
            th.requestInterruption()
        self._set_busy(False)
        self.lbl_busy.setText(t("panel.intent.processing", default="Processing command..."))
        msg = t("panel.intent.timeout_cancelled", default="Request timed out and was cancelled safely.")
        self._append_bubble(role="assistant", text=msg, status=IntentStatus.CANCELLED)

    def _on_worker_error(self, run_id: int, error_text: str) -> None:
        self._request_timer.stop()
        if run_id in self._timed_out_run_ids:
            return
        self._set_busy(False)
        self.lbl_busy.setText(t("panel.intent.processing", default="Processing command..."))
        safe_err = redact_secrets(error_text or "Unexpected error")
        self._append_bubble(
            role="assistant",
            text=safe_err,
            status=IntentStatus.FAILED,
            retry_prompt=self._last_user_prompt or None,
        )
        self._refresh_sessions_combo()

    def send_current_input(self) -> None:
        text = self.input_edit.text().strip()
        if not text:
            return
        if self._is_busy():
            return

        edit_idx = self._editing_message_index
        self._editing_message_index = None
        if edit_idx is not None and 0 <= edit_idx < len(self.conversation.messages):
            del self.conversation.messages[edit_idx:]
            self.conversation.pending_plan = None
            self.conversation.active_form = None
            self.conversation.context_manager.pending_clarification = None
            self.conversation._sync_to_active_session()
            self._rebuild_feed_from_session()

        self._last_user_prompt = text
        self.input_edit.clear()
        msg_idx = len(self.conversation.messages)
        self._append_bubble(role="user", text=text, message_index=msg_idx)

        canvas, brush = self._get_canvas_and_brush()
        ctx_snap = self.conversation.context_manager.build_context(self.document, canvas, brush)
        self._cancel_event = threading.Event()
        self._set_busy(True)
        self._start_prepare_worker(text, ctx_snap)

    def _on_turn_prepared(self, run_id: int, prepared: PreparedTurn) -> None:
        self._request_timer.stop()
        if run_id in self._timed_out_run_ids:
            return
        canvas, brush = self._get_canvas_and_brush()
        att = self._attachment_path
        self._clear_attachment()

        # Check if plan involves off-thread image generation HTTP request
        will_gen = any(i.capability_id in ("cap.image.generate", "cap.image.edit", "cap.image.inpaint") and not i.needs_clarification for i in prepared.intents)
        if will_gen:
            self.lbl_busy.setText(t("panel.intent.generating_image", default="Generating image preview..."))

            def _run_gen() -> ExecutionOutcome:
                return self.conversation.finalize_turn(
                    prepared=prepared,
                    document=self.document,
                    canvas=canvas,
                    brush_tool=brush,
                    auto_confirm=False,
                    cancel_event=self._cancel_event,
                    attachment_path=att,
                )

            self._start_async_exec_worker(_run_gen)
            return

        self._set_busy(False)
        outcome = self.conversation.finalize_turn(
            prepared=prepared,
            document=self.document,
            canvas=canvas,
            brush_tool=brush,
            auto_confirm=False,
            cancel_event=self._cancel_event,
            attachment_path=att,
        )
        self._display_outcome(outcome)
        self._refresh_sessions_combo()

    def _on_async_exec_done(self, run_id: int, outcome: ExecutionOutcome) -> None:
        self._request_timer.stop()
        if run_id in self._timed_out_run_ids:
            return
        self._set_busy(False)
        self.lbl_busy.setText(t("panel.intent.processing", default="Processing command..."))
        self._display_outcome(outcome)
        self._refresh_sessions_combo()

    def cancel_active_request(self) -> None:
        self._request_timer.stop()
        self._cancel_event.set()
        self.conversation.request_cancel()

    def confirm_pending_plan(self) -> None:
        if self._is_busy():
            return
        canvas, brush = self._get_canvas_and_brush()
        outcome = self.conversation.confirm_pending(
            document=self.document,
            canvas=canvas,
            brush_tool=brush,
            cancel_event=threading.Event(),
        )
        self._display_outcome(outcome)
        self._refresh_sessions_combo()

    def cancel_pending_plan(self) -> None:
        if self._is_busy():
            return
        outcome = self.conversation.cancel_pending()
        self._display_outcome(outcome)
        self._refresh_sessions_combo()

    def _on_form_submitted(self, submission: FormSubmission) -> None:
        if self._is_busy():
            return
        canvas, brush = self._get_canvas_and_brush()
        lang = self.conversation.normalizer.detect_language(self._last_user_prompt)
        outcome = self.conversation.submit_clarification_form(
            submission=submission,
            document=self.document,
            canvas=canvas,
            brush_tool=brush,
            language=lang,
        )
        if outcome.status == IntentStatus.NEEDS_CLARIFICATION and outcome.clarification_form is not None and self._active_form_widget is not None:
            self._active_form_widget.show_error(outcome.localized_message(get_localization_manager().current_locale))
            return
        self._active_form_widget = None
        self._display_outcome(outcome)
        self._refresh_sessions_combo()

    def _on_form_cancelled(self, _form_id: str) -> None:
        if self._is_busy():
            return
        self._active_form_widget = None
        outcome = self.conversation.cancel_clarification_form()
        self._display_outcome(outcome)
        self._refresh_sessions_combo()

    def _on_preview_import(self, preview_id: str, target_mode: str) -> None:
        if self._is_busy():
            return
        outcome = self.conversation.accept_image_preview(preview_id, self.document, target_mode=target_mode)
        self._display_outcome(outcome)
        self._refresh_sessions_combo()

    def _on_preview_regenerate(self, preview_id: str) -> None:
        if self._is_busy():
            return
        canvas, _ = self._get_canvas_and_brush()
        self._cancel_event = threading.Event()
        self._set_busy(True)
        self.lbl_busy.setText(t("panel.intent.generating_image", default="Regenerating image preview..."))

        def _regen() -> ExecutionOutcome:
            return self.conversation.regenerate_image_preview(preview_id, self.document, canvas=canvas)

        self._start_async_exec_worker(_regen)

    def _on_preview_reject(self, preview_id: str) -> None:
        if self._is_busy():
            return
        outcome = self.conversation.reject_image_preview(preview_id)
        self._display_outcome(outcome)
        self._refresh_sessions_combo()

    def _on_edit_message_requested(self, msg_index: int, original_text: str) -> None:
        if self._is_busy():
            return
        self._editing_message_index = msg_index
        self.input_edit.setText(original_text)
        self.input_edit.setFocus()

    def _on_retry_prompt(self, prompt_text: str) -> None:
        if self._is_busy():
            return
        if prompt_text:
            self.input_edit.setText(prompt_text)
            self.send_current_input()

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
            retry_prompt=self._last_user_prompt if outcome.status == IntentStatus.FAILED else None,
        )
        if awaiting:
            bubble.confirm_clicked.connect(self.confirm_pending_plan)
            bubble.cancel_clicked.connect(self.cancel_pending_plan)

        if outcome.status == IntentStatus.NEEDS_CLARIFICATION and outcome.clarification_form is not None:
            form_w = _ClarificationFormWidget(outcome.clarification_form, parent=self.feed_container)
            form_w.submitted.connect(self._on_form_submitted)
            form_w.cancelled.connect(self._on_form_cancelled)
            self._insert_feed_card(form_w)
            self._active_form_widget = form_w

        if outcome.preview_artifact is not None:
            orig_png = None
            if outcome.preview_artifact.mode in ("edit", "inpaint") and self.document is not None:
                orig_png, _, _ = self.conversation.image_workflow._export_document_png(self.document)
            prev_w = _ImagePreviewWidget(outcome.preview_artifact, original_png=orig_png, parent=self.feed_container)
            prev_w.import_requested.connect(self._on_preview_import)
            prev_w.regenerate_requested.connect(self._on_preview_regenerate)
            prev_w.reject_requested.connect(self._on_preview_reject)
            self._insert_feed_card(prev_w)

    def _insert_feed_card(self, widget: QWidget, animate: bool = True) -> None:
        insert_idx = max(0, self.feed_layout.count() - 1)
        self.feed_layout.insertWidget(insert_idx, widget)
        self._extra_cards.append(widget)
        if animate:
            fade_in_widget(widget, duration_ms=150)
            smooth_scroll_to_bottom(self.scroll, duration_ms=150)
        else:
            bar = self.scroll.verticalScrollBar()
            if bar is not None:
                bar.setValue(bar.maximum())

    def _append_bubble(
        self,
        role: str,
        text: str,
        status: Optional[IntentStatus] = None,
        steps_summary: str = "",
        awaiting_confirmation: bool = False,
        message_index: int = -1,
        retry_prompt: Optional[str] = None,
        animate: bool = True,
    ) -> _IntentBubble:
        bubble = _IntentBubble(
            role=role,
            text=text,
            status=status,
            steps_summary=steps_summary,
            awaiting_confirmation=awaiting_confirmation,
            message_index=message_index,
            retry_prompt=retry_prompt,
            parent=self.feed_container,
        )
        if role == "user":
            bubble.edit_clicked.connect(self._on_edit_message_requested)
        if retry_prompt:
            bubble.retry_clicked.connect(self._on_retry_prompt)

        insert_idx = max(0, self.feed_layout.count() - 1)
        self.feed_layout.insertWidget(insert_idx, bubble)
        self._bubbles.append(bubble)

        if animate:
            fade_in_widget(bubble, duration_ms=150)
            smooth_scroll_to_bottom(self.scroll, duration_ms=150)
        else:
            bar = self.scroll.verticalScrollBar()
            if bar is not None:
                bar.setValue(bar.maximum())
        return bubble

    def _rebuild_feed_from_session(self) -> None:
        self._clear_feed_widgets()
        locale = get_localization_manager().current_locale
        msgs = self.conversation.messages
        last_user = ""
        for idx, msg in enumerate(msgs):
            if msg.role == "user":
                last_user = msg.text
            summary = ""
            if msg.plan and msg.plan.steps:
                summary = msg.plan.summary_fa if locale.startswith("fa") else msg.plan.summary_en
            is_last_pending_confirm = (
                idx == len(msgs) - 1
                and msg.role == "assistant"
                and msg.status == IntentStatus.AWAITING_CONFIRMATION
                and self.conversation.pending_plan is not None
            )
            bubble = self._append_bubble(
                role=msg.role,
                text=msg.text,
                status=msg.status,
                steps_summary=summary if summary != msg.text else "",
                awaiting_confirmation=is_last_pending_confirm,
                message_index=idx if msg.role == "user" else -1,
                animate=False,
            )
            if is_last_pending_confirm:
                bubble.confirm_clicked.connect(self.confirm_pending_plan)
                bubble.cancel_clicked.connect(self.cancel_pending_plan)
        self._last_user_prompt = last_user

        # Restore active clarification form if persisted
        if self.conversation.active_form is not None:
            form_w = _ClarificationFormWidget(self.conversation.active_form, parent=self.feed_container)
            form_w.submitted.connect(self._on_form_submitted)
            form_w.cancelled.connect(self._on_form_cancelled)
            self._insert_feed_card(form_w, animate=False)
            self._active_form_widget = form_w

        # Restore active image preview card if bytes or safe temp file exist
        sess_preview = self.conversation.active_session.active_preview
        if sess_preview is not None:
            if not sess_preview.image_bytes and sess_preview.temp_path:
                ok_ref, _ = is_safe_reference_file(sess_preview.temp_path)
                if ok_ref:
                    try:
                        with open(sess_preview.temp_path, "rb") as f:
                            raw = f.read()
                        validate_image_bytes(raw)
                        sess_preview.image_bytes = raw
                    except Exception:
                        pass
            if sess_preview.image_bytes:
                self.conversation.image_workflow.register_preview(sess_preview)
                orig_png = None
                if sess_preview.mode in ("edit", "inpaint") and self.document is not None:
                    orig_png, _, _ = self.conversation.image_workflow._export_document_png(self.document)
                prev_w = _ImagePreviewWidget(sess_preview, original_png=orig_png, parent=self.feed_container)
                prev_w.import_requested.connect(self._on_preview_import)
                prev_w.regenerate_requested.connect(self._on_preview_regenerate)
                prev_w.reject_requested.connect(self._on_preview_reject)
                self._insert_feed_card(prev_w, animate=False)

    def _clear_feed_widgets(self) -> None:
        for b in self._bubbles:
            self.feed_layout.removeWidget(b)
            b.deleteLater()
        self._bubbles.clear()
        for c in self._extra_cards:
            self.feed_layout.removeWidget(c)
            c.deleteLater()
        self._extra_cards.clear()
        self._active_form_widget = None

    def _set_busy(self, busy: bool) -> None:
        animate_expand_collapse(self.busy_bar, busy, duration_ms=120)
        self.input_edit.setEnabled(not busy)
        self.btn_send.setEnabled(not busy)
        self.btn_attach.setEnabled(not busy)
        self._update_session_buttons_state()

    def clear_conversation(self) -> None:
        if self._is_busy():
            return
        self.conversation.clear_history()
        self._clear_feed_widgets()
        self._refresh_sessions_combo()

    def open_settings_dialog(self) -> None:
        dlg = AISettingsDialog(
            preferences=self.preferences,
            credential_store=self.credential_store,
            parent=self,
            image_preferences=self.image_preferences,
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

            # Save Image Generation Provider preferences separately
            new_img_prefs, img_key, img_cleared = dlg.get_image_gen_result()
            if img_cleared and not img_key:
                self.credential_store.delete_image_api_key(new_img_prefs.provider_type)
            elif img_key:
                self.credential_store.set_image_api_key(img_key, new_img_prefs.provider_type)
            self.image_preferences = new_img_prefs
            self.img_prefs_store.save(new_img_prefs)
            self.conversation.set_image_provider(
                create_image_provider_from_preferences(new_img_prefs, self.credential_store)
            )

            self._update_mode_label()

    def _update_mode_label(self) -> None:
        is_fa = get_localization_manager().is_rtl
        ai_active = bool(self.preferences.ai_enabled and self.preferences.mode == "ai")
        self.model_chip.set_identity(
            ai_active=ai_active,
            provider_type=self.preferences.provider_type,
            model=self.preferences.model,
            img_enabled=self.image_preferences.enabled,
            img_provider=self.image_preferences.provider_type,
            img_model=self.image_preferences.model,
            is_fa=is_fa,
        )

    def retranslate_ui(self) -> None:
        lm = get_localization_manager()
        self.setLayoutDirection(Qt.RightToLeft if lm.is_rtl else Qt.LeftToRight)
        self.setWindowTitle(t("panel.intent.title", default="Command Assistant"))
        self.btn_new_session.setToolTip(t("panel.intent.new_session", default="New Conversation"))
        self.btn_rename_session.setToolTip(t("panel.intent.rename_session", default="Rename Chat"))
        self.btn_delete_session.setToolTip(t("panel.intent.delete_session", default="Delete Chat"))
        self.btn_undo.setToolTip(t("panel.intent.undo_short", default="Undo"))
        self.btn_redo.setToolTip(t("panel.intent.redo_short", default="Redo"))
        self.btn_clear.setToolTip(t("panel.intent.clear", default="Clear"))
        self.btn_settings.setToolTip(t("panel.intent.settings_tip", default="Configure External AI Provider and Agent Permissions"))
        self.btn_help.setToolTip(t("panel.intent.help_btn", default="Capabilities"))
        self.btn_clear_attach.setToolTip(t("panel.intent.cancel", default="Cancel"))

        self.combo_domain.setItemText(0, t("panel.intent.domain_auto", default="Auto"))
        self.combo_domain.setItemText(1, t("panel.intent.domain_create", default="Create"))
        self.combo_domain.setItemText(2, t("panel.intent.domain_edit", default="Edit"))
        self.combo_domain.setItemText(3, t("panel.intent.domain_control", default="Control"))

        self.lbl_busy.setText(t("panel.intent.processing", default="Processing command..."))
        self.btn_cancel_run.setText(t("panel.intent.cancel", default="Cancel"))
        self.btn_attach.setText(t("panel.intent.attach", default="Attach"))
        self.input_edit.setPlaceholderText(
            t("panel.intent.placeholder", default="Type an editing command in English or Persian...")
        )
        self.btn_send.setText(t("panel.intent.send", default="Send"))
        self._update_mode_label()
        for b in self._bubbles:
            b.retranslate_status()

    def closeEvent(self, event) -> None:
        self.shutdown()
        super().closeEvent(event)

    def shutdown(self) -> None:
        self._request_timer.stop()
        self._cancel_event.set()
        self.conversation.request_cancel()
        self.conversation.image_workflow.cleanup_temp_files()
        for thread in list(self._active_threads):
            thread.requestInterruption()
            if thread.isRunning():
                thread.quit()
            thread.wait(800)
            self._active_threads.discard(thread)
            thread.deleteLater()
        self._worker = None
        self._async_exec_thread = None
