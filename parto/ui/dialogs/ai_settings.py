# parto/ui/dialogs/ai_settings.py
"""
Parto Multi-Layer Intent System — AI, Image Generation & Agent Settings Dialog
Configures:
  1. Intent Engine (Native Offline vs Optional External OpenAI-Compatible AI) & Permissions
  2. Image Generation & Edit Provider (decoupled from Intent LLM, separate API keys)
  3. Privacy & External Pixel Upload Consent Controls
Author: Ali Kamrani (MRThugh)
"""

from __future__ import annotations
import threading
from typing import Optional, Set

from PySide6.QtCore import QRect, Qt, QThread, QTimer, Signal, Slot
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from ...intent.image_gen import (
    create_image_provider_from_preferences,
    get_image_gen_preset,
    list_image_gen_presets,
)
from ...intent.models import AgentPermissions
from ...intent.providers import (
    NativeIntentProvider,
    OpenAICompatibleProvider,
    get_provider_preset,
    list_supported_providers,
)
from ...intent.security import AIPreferences, CredentialStore, ImageGenPreferences, redact_secrets
from ...localization import get_localization_manager, t
from ...themes.manager import get_theme_manager


class _ConnectionProbeThread(QThread):
    """Background worker testing Intent provider connectivity without blocking Qt UI."""

    probe_done = Signal(bool, str, str)

    def __init__(
        self,
        prefs: AIPreferences,
        credential_store: CredentialStore,
        pending_key_input: str,
        key_cleared: bool = False,
        parent: Optional[QWidget] = None,
    ):
        super().__init__(parent)
        self._prefs = prefs
        self._cred_store = credential_store
        self._pending_key_input = pending_key_input
        self._key_cleared = key_cleared
        self.cancel_event = threading.Event()

    def run(self) -> None:
        try:
            if self._prefs.mode == "ai":
                preset = get_provider_preset(self._prefs.provider_type)
                key_override = self._pending_key_input.strip() or None
                provider = OpenAICompatibleProvider(
                    endpoint_url=self._prefs.endpoint_url,
                    model=self._prefs.model,
                    credential_store=self._cred_store,
                    api_key_override=key_override,
                    timeout_seconds=self._prefs.timeout_seconds,
                    provider_type=self._prefs.provider_type,
                    requires_api_key=preset.requires_api_key,
                    allow_saved_key_fallback=not self._key_cleared,
                )
            else:
                provider = NativeIntentProvider()
            ok, msg_en, msg_fa = provider.test_connection(cancel_event=self.cancel_event)
            if not self.isInterruptionRequested():
                self.probe_done.emit(ok, msg_en, msg_fa)
        except Exception as exc:
            err = redact_secrets(str(exc), extra_secrets=[self._pending_key_input])
            if not self.isInterruptionRequested():
                self.probe_done.emit(False, f"Connection probe failed: {err}", f"آزمایش اتصال ناموفق بود: {err}")


class _ImageGenProbeThread(QThread):
    """Background worker validating Image Generation Provider config without blocking UI."""

    probe_done = Signal(bool, str, str)

    def __init__(
        self,
        img_prefs: ImageGenPreferences,
        credential_store: CredentialStore,
        pending_key_input: str,
        key_cleared: bool = False,
        parent: Optional[QWidget] = None,
    ):
        super().__init__(parent)
        self._img_prefs = img_prefs
        self._cred_store = credential_store
        self._pending_key_input = pending_key_input
        self._key_cleared = key_cleared
        self.cancel_event = threading.Event()

    def run(self) -> None:
        try:
            provider = create_image_provider_from_preferences(self._img_prefs, self._cred_store)
            if hasattr(provider, "_api_key_override"):
                if self._pending_key_input.strip():
                    provider._api_key_override = self._pending_key_input.strip()
                elif self._key_cleared:
                    provider._api_key_override = ""
            ok, msg_en, msg_fa = provider.test_connection(cancel_event=self.cancel_event)
            if not self.isInterruptionRequested():
                self.probe_done.emit(ok, msg_en, msg_fa)
        except Exception as exc:
            err = redact_secrets(str(exc), extra_secrets=[self._pending_key_input])
            if not self.isInterruptionRequested():
                self.probe_done.emit(False, f"Image connection probe failed: {err}", f"آزمایش اتصال سرویس تصویر ناموفق بود: {err}")


class AISettingsDialog(QDialog):
    """Modal configuration dialog for Intent mode, external AI, Image Gen provider, and permissions."""

    DEFAULT_WIDTH = 580
    DEFAULT_HEIGHT = 660
    MIN_WIDTH = 380
    MIN_HEIGHT = 340

    def __init__(
        self,
        preferences: AIPreferences,
        credential_store: CredentialStore,
        parent: Optional[QWidget] = None,
        image_preferences: Optional[ImageGenPreferences] = None,
    ):
        super().__init__(parent)
        self._prefs = AIPreferences.from_dict(preferences.to_dict())
        self._img_prefs = ImageGenPreferences.from_dict(
            image_preferences.to_dict() if image_preferences is not None else {}
        )
        self._cred_store = credential_store
        self._key_cleared = False
        self._key_visible = False
        self._img_key_cleared = False
        self._img_key_visible = False
        self._probe_thread: Optional[_ConnectionProbeThread] = None
        self._img_probe_thread: Optional[_ImageGenProbeThread] = None
        self._active_probes: Set[QThread] = set()
        self._probe_timer = QTimer(self)
        self._probe_timer.setSingleShot(True)
        self._probe_timer.timeout.connect(self._on_probe_timeout)
        self._img_probe_timer = QTimer(self)
        self._img_probe_timer.setSingleShot(True)
        self._img_probe_timer.timeout.connect(self._on_img_probe_timeout)
        self._loading = False
        self._initializing = True
        self._programmatic_resize = False
        self._user_resized = False
        self._initial_shown = False

        self.setModal(True)
        self.setSizeGripEnabled(True)
        self._init_ui()
        self._apply_responsive_geometry(force_resize=True)
        self._load_values()
        self.retranslate_ui()
        self._apply_theme_colors()

        self._theme_manager = get_theme_manager()
        self._theme_manager.theme_changed.connect(self._on_theme_changed)
        self.finished.connect(self._cleanup_signals)
        self._initializing = False

    @staticmethod
    def compute_responsive_bounds(avail: QRect) -> tuple[int, int, int, int]:
        """Compute (min_w, min_h, target_w, target_h) clamped to available screen geometry."""
        avail_w = max(240, int(avail.width()))
        avail_h = max(220, int(avail.height()))

        # Leave breathing room for window titlebar, frame borders, and screen edges
        max_w = max(240, min(avail_w - 32, int(avail_w * 0.92)))
        max_h = max(220, min(avail_h - 56, int(avail_h * 0.88)))

        min_w = min(AISettingsDialog.MIN_WIDTH, max_w)
        min_h = min(AISettingsDialog.MIN_HEIGHT, max_h)

        target_w = max(min_w, min(AISettingsDialog.DEFAULT_WIDTH, max_w))
        target_h = max(min_h, min(AISettingsDialog.DEFAULT_HEIGHT, max_h))
        return min_w, min_h, target_w, target_h

    def _available_screen_geometry(self) -> QRect:
        screen = None
        parent = self.parentWidget()
        if parent is not None and hasattr(parent, "screen"):
            screen = parent.screen()
        if screen is None and hasattr(self, "screen"):
            screen = self.screen()
        if screen is None:
            screen = QGuiApplication.primaryScreen()
        if screen is not None:
            return screen.availableGeometry()
        return QRect(0, 0, 1024, 768)

    def _apply_responsive_geometry(
        self,
        avail: Optional[QRect] = None,
        force_resize: bool = True,
    ) -> None:
        avail_rect = avail if avail is not None else self._available_screen_geometry()
        min_w, min_h, target_w, target_h = self.compute_responsive_bounds(avail_rect)
        self.setMinimumSize(min_w, min_h)
        self._programmatic_resize = True
        try:
            if force_resize:
                self.resize(target_w, target_h)
            else:
                max_w = max(min_w, int(avail_rect.width()) - 16)
                max_h = max(min_h, int(avail_rect.height()) - 32)
                cur_w = max(min_w, min(self.width(), max_w))
                cur_h = max(min_h, min(self.height(), max_h))
                if cur_w != self.width() or cur_h != self.height():
                    self.resize(cur_w, cur_h)
        finally:
            self._programmatic_resize = False

    def _clamp_to_available_screen(self, avail: Optional[QRect] = None) -> None:
        avail_rect = avail if avail is not None else self._available_screen_geometry()
        frame = self.frameGeometry()
        w = max(self.width(), frame.width())
        h = max(self.height(), frame.height())
        if w > avail_rect.width() or h > avail_rect.height():
            self._apply_responsive_geometry(avail_rect, force_resize=False)
            frame = self.frameGeometry()
            w = max(self.width(), frame.width())
            h = max(self.height(), frame.height())

        x = self.x()
        y = self.y()
        max_x = max(avail_rect.left(), avail_rect.right() - w + 1)
        max_y = max(avail_rect.top(), avail_rect.bottom() - h + 1)
        clamped_x = max(avail_rect.left(), min(x, max_x))
        clamped_y = max(avail_rect.top(), min(y, max_y))
        if clamped_x != x or clamped_y != y:
            self.move(clamped_x, clamped_y)

    def _wrap_in_scroll_area(self, content: QWidget, object_name: str) -> QScrollArea:
        scroll = QScrollArea(self)
        scroll.setObjectName(object_name)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        scroll.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        scroll.setFocusPolicy(Qt.NoFocus)
        content.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Preferred)
        scroll.setWidget(content)
        return scroll

    @staticmethod
    def _configure_combo(combo: QComboBox) -> None:
        combo.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        combo.setMinimumContentsLength(14)

    def _init_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(14, 14, 14, 14)
        root.setSpacing(10)

        fm = self.fontMetrics()
        ctrl_min_h = max(28, fm.height() + 10)
        self._ctrl_min_h = ctrl_min_h

        self.tabs = QTabWidget(self)
        self.tabs.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        tb = self.tabs.tabBar()
        tb.setExpanding(False)
        tb.setUsesScrollButtons(True)
        root.addWidget(self.tabs, 1)

        # === Tab 1: Intent Engine & Permissions (Scrollable) ===
        tab_intent = QWidget()
        tab_intent.setObjectName("AISettingsIntentPage")
        self.tab_intent = tab_intent
        ti_lay = QVBoxLayout(tab_intent)
        ti_lay.setContentsMargins(10, 10, 10, 10)
        ti_lay.setSpacing(10)

        self.provider_group = QGroupBox(tab_intent)
        self.provider_group.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        p_form = QFormLayout(self.provider_group)
        p_form.setFieldGrowthPolicy(QFormLayout.ExpandingFieldsGrow)
        p_form.setSpacing(8)

        self.cb_enable_ai = QCheckBox(tab_intent)
        self.cb_enable_ai.toggled.connect(self._update_field_states)
        p_form.addRow("", self.cb_enable_ai)

        self.lbl_mode = QLabel(tab_intent)
        self.combo_mode = QComboBox(tab_intent)
        self._configure_combo(self.combo_mode)
        self.combo_mode.setMinimumHeight(ctrl_min_h)
        self.combo_mode.addItem("", "native")
        self.combo_mode.addItem("", "ai")
        self.combo_mode.currentIndexChanged.connect(self._update_field_states)
        p_form.addRow(self.lbl_mode, self.combo_mode)

        self.lbl_provider = QLabel(tab_intent)
        self.combo_provider = QComboBox(tab_intent)
        self._configure_combo(self.combo_provider)
        self.combo_provider.setMinimumHeight(ctrl_min_h)
        for preset in list_supported_providers():
            self.combo_provider.addItem(preset.display_name_en, preset.provider_type)
        self.combo_provider.currentIndexChanged.connect(self._on_provider_changed)
        p_form.addRow(self.lbl_provider, self.combo_provider)

        self.lbl_endpoint = QLabel(tab_intent)
        self.edit_endpoint = QLineEdit(tab_intent)
        self.edit_endpoint.setLayoutDirection(Qt.LeftToRight)
        self.edit_endpoint.setMinimumHeight(ctrl_min_h)
        self.edit_endpoint.setPlaceholderText("https://api.openai.com/v1")
        p_form.addRow(self.lbl_endpoint, self.edit_endpoint)

        self.lbl_model = QLabel(tab_intent)
        self.edit_model = QLineEdit(tab_intent)
        self.edit_model.setLayoutDirection(Qt.LeftToRight)
        self.edit_model.setMinimumHeight(ctrl_min_h)
        self.edit_model.setPlaceholderText("gpt-4o-mini")
        p_form.addRow(self.lbl_model, self.edit_model)

        self.lbl_api_key = QLabel(tab_intent)
        key_row = QHBoxLayout()
        key_row.setSpacing(6)
        self.edit_api_key = QLineEdit(tab_intent)
        self.edit_api_key.setLayoutDirection(Qt.LeftToRight)
        self.edit_api_key.setMinimumHeight(ctrl_min_h)
        self.edit_api_key.setEchoMode(QLineEdit.Password)
        self.edit_api_key.textChanged.connect(self._on_api_key_typed)
        self.btn_toggle_key = QPushButton(tab_intent)
        self.btn_toggle_key.setMinimumHeight(ctrl_min_h)
        self.btn_toggle_key.clicked.connect(self._on_toggle_key_visibility)
        self.btn_clear_key = QPushButton(tab_intent)
        self.btn_clear_key.setMinimumHeight(ctrl_min_h)
        self.btn_clear_key.clicked.connect(self._on_clear_key)
        key_row.addWidget(self.edit_api_key, 1)
        key_row.addWidget(self.btn_toggle_key)
        key_row.addWidget(self.btn_clear_key)
        p_form.addRow(self.lbl_api_key, key_row)

        self.lbl_timeout = QLabel(tab_intent)
        self.spin_timeout = QDoubleSpinBox(tab_intent)
        self.spin_timeout.setLayoutDirection(Qt.LeftToRight)
        self.spin_timeout.setMinimumHeight(ctrl_min_h)
        self.spin_timeout.setRange(2.0, 120.0)
        self.spin_timeout.setSingleStep(1.0)
        self.spin_timeout.setDecimals(0)
        self.spin_timeout.setSuffix(" s")
        p_form.addRow(self.lbl_timeout, self.spin_timeout)

        test_row = QHBoxLayout()
        self.btn_test = QPushButton(tab_intent)
        self.btn_test.setMinimumHeight(ctrl_min_h)
        self.btn_test.clicked.connect(self._on_test_connection)
        self.lbl_test_status = QLabel(tab_intent)
        self.lbl_test_status.setWordWrap(True)
        self.lbl_test_status.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        test_row.addWidget(self.btn_test)
        test_row.addWidget(self.lbl_test_status, 1)
        p_form.addRow("", test_row)

        ti_lay.addWidget(self.provider_group)

        self.perms_group = QGroupBox(tab_intent)
        self.perms_group.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        perms_lay = QVBoxLayout(self.perms_group)
        perms_lay.setSpacing(5)

        self.cb_perm_layers = QCheckBox(tab_intent)
        self.cb_perm_transforms = QCheckBox(tab_intent)
        self.cb_perm_filters = QCheckBox(tab_intent)
        self.cb_perm_adjust = QCheckBox(tab_intent)
        self.cb_perm_brush = QCheckBox(tab_intent)
        self.cb_perm_destructive = QCheckBox(tab_intent)
        self.cb_perm_confirm = QCheckBox(tab_intent)
        self.cb_perm_image_gen = QCheckBox(tab_intent)
        self.cb_perm_image_upload = QCheckBox(tab_intent)
        self.cb_perm_upload_consent = QCheckBox(tab_intent)

        for cb in (
            self.cb_perm_layers,
            self.cb_perm_transforms,
            self.cb_perm_filters,
            self.cb_perm_adjust,
            self.cb_perm_brush,
            self.cb_perm_destructive,
            self.cb_perm_confirm,
            self.cb_perm_image_gen,
            self.cb_perm_image_upload,
            self.cb_perm_upload_consent,
        ):
            perms_lay.addWidget(cb)

        ti_lay.addWidget(self.perms_group)
        ti_lay.addStretch(1)
        self.intent_scroll = self._wrap_in_scroll_area(tab_intent, "AISettingsIntentScroll")
        self.tabs.addTab(self.intent_scroll, "")

        # === Tab 2: Image Generation & Edit Provider (Scrollable) ===
        tab_img = QWidget()
        tab_img.setObjectName("AISettingsImageGenPage")
        self.tab_img = tab_img
        ig_lay = QVBoxLayout(tab_img)
        ig_lay.setContentsMargins(10, 10, 10, 10)
        ig_lay.setSpacing(10)

        self.img_group = QGroupBox(tab_img)
        self.img_group.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        ig_form = QFormLayout(self.img_group)
        ig_form.setFieldGrowthPolicy(QFormLayout.ExpandingFieldsGrow)
        ig_form.setSpacing(8)

        self.cb_enable_img_gen = QCheckBox(tab_img)
        self.cb_enable_img_gen.toggled.connect(self._update_img_field_states)
        ig_form.addRow("", self.cb_enable_img_gen)

        self.lbl_img_provider = QLabel(tab_img)
        self.combo_img_provider = QComboBox(tab_img)
        self._configure_combo(self.combo_img_provider)
        self.combo_img_provider.setMinimumHeight(ctrl_min_h)
        for preset in list_image_gen_presets():
            self.combo_img_provider.addItem(preset.display_name_en, preset.provider_type)
        self.combo_img_provider.currentIndexChanged.connect(self._on_img_provider_changed)
        ig_form.addRow(self.lbl_img_provider, self.combo_img_provider)

        self.lbl_img_endpoint = QLabel(tab_img)
        self.edit_img_endpoint = QLineEdit(tab_img)
        self.edit_img_endpoint.setLayoutDirection(Qt.LeftToRight)
        self.edit_img_endpoint.setMinimumHeight(ctrl_min_h)
        ig_form.addRow(self.lbl_img_endpoint, self.edit_img_endpoint)

        self.lbl_img_model = QLabel(tab_img)
        self.edit_img_model = QLineEdit(tab_img)
        self.edit_img_model.setLayoutDirection(Qt.LeftToRight)
        self.edit_img_model.setMinimumHeight(ctrl_min_h)
        ig_form.addRow(self.lbl_img_model, self.edit_img_model)

        self.lbl_img_api_key = QLabel(tab_img)
        ig_key_row = QHBoxLayout()
        ig_key_row.setSpacing(6)
        self.edit_img_api_key = QLineEdit(tab_img)
        self.edit_img_api_key.setLayoutDirection(Qt.LeftToRight)
        self.edit_img_api_key.setMinimumHeight(ctrl_min_h)
        self.edit_img_api_key.setEchoMode(QLineEdit.Password)
        self.edit_img_api_key.textChanged.connect(self._on_img_key_typed)
        self.btn_toggle_img_key = QPushButton(tab_img)
        self.btn_toggle_img_key.setMinimumHeight(ctrl_min_h)
        self.btn_toggle_img_key.clicked.connect(self._on_toggle_img_key_visibility)
        self.btn_clear_img_key = QPushButton(tab_img)
        self.btn_clear_img_key.setMinimumHeight(ctrl_min_h)
        self.btn_clear_img_key.clicked.connect(self._on_clear_img_key)
        ig_key_row.addWidget(self.edit_img_api_key, 1)
        ig_key_row.addWidget(self.btn_toggle_img_key)
        ig_key_row.addWidget(self.btn_clear_img_key)
        ig_form.addRow(self.lbl_img_api_key, ig_key_row)

        self.lbl_img_aspect = QLabel(tab_img)
        self.combo_img_aspect = QComboBox(tab_img)
        self._configure_combo(self.combo_img_aspect)
        self.combo_img_aspect.setMinimumHeight(ctrl_min_h)
        for ar in ("1:1", "16:9", "9:16", "4:3", "3:2", "2:3"):
            self.combo_img_aspect.addItem(ar, ar)
        ig_form.addRow(self.lbl_img_aspect, self.combo_img_aspect)

        self.lbl_img_style = QLabel(tab_img)
        self.combo_img_style = QComboBox(tab_img)
        self._configure_combo(self.combo_img_style)
        self.combo_img_style.setMinimumHeight(ctrl_min_h)
        for st in ("natural", "cinematic", "photorealistic", "illustration", "anime", "oil_painting", "cyberpunk", "scifi", "minimalist", "3d_render"):
            self.combo_img_style.addItem(st, st)
        ig_form.addRow(self.lbl_img_style, self.combo_img_style)

        self.lbl_img_timeout = QLabel(tab_img)
        self.spin_img_timeout = QDoubleSpinBox(tab_img)
        self.spin_img_timeout.setLayoutDirection(Qt.LeftToRight)
        self.spin_img_timeout.setMinimumHeight(ctrl_min_h)
        self.spin_img_timeout.setRange(5.0, 300.0)
        self.spin_img_timeout.setSingleStep(5.0)
        self.spin_img_timeout.setDecimals(0)
        self.spin_img_timeout.setSuffix(" s")
        ig_form.addRow(self.lbl_img_timeout, self.spin_img_timeout)

        ig_test_row = QHBoxLayout()
        self.btn_test_img = QPushButton(tab_img)
        self.btn_test_img.setMinimumHeight(ctrl_min_h)
        self.btn_test_img.clicked.connect(self._on_test_img_connection)
        self.lbl_img_test_status = QLabel(tab_img)
        self.lbl_img_test_status.setWordWrap(True)
        self.lbl_img_test_status.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        ig_test_row.addWidget(self.btn_test_img)
        ig_test_row.addWidget(self.lbl_img_test_status, 1)
        ig_form.addRow("", ig_test_row)

        ig_lay.addWidget(self.img_group)
        self.lbl_img_note = QLabel(tab_img)
        self.lbl_img_note.setWordWrap(True)
        self.lbl_img_note.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        ig_lay.addWidget(self.lbl_img_note)
        ig_lay.addStretch(1)
        self.img_scroll = self._wrap_in_scroll_area(tab_img, "AISettingsImageGenScroll")
        self.tabs.addTab(self.img_scroll, "")

        # === Persistent Bottom Action Bar (Always Outside Scroll Area) ===
        self.footer_separator = QFrame(self)
        self.footer_separator.setFrameShape(QFrame.HLine)
        self.footer_separator.setFrameShadow(QFrame.Plain)
        self.footer_separator.setFixedHeight(1)
        root.addWidget(self.footer_separator)

        self.footer_bar = QWidget(self)
        self.footer_bar.setObjectName("AISettingsFooterBar")
        self.footer_bar.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Minimum)
        footer_lay = QVBoxLayout(self.footer_bar)
        footer_lay.setContentsMargins(0, 2, 0, 0)
        footer_lay.setSpacing(8)

        self.lbl_privacy = QLabel(self.footer_bar)
        self.lbl_privacy.setWordWrap(True)
        self.lbl_privacy.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        footer_lay.addWidget(self.lbl_privacy)

        btn_row = QHBoxLayout()
        btn_row.setContentsMargins(0, 0, 0, 0)
        btn_row.setSpacing(8)
        btn_row.addStretch(1)
        self.btn_cancel = QPushButton(self.footer_bar)
        self.btn_cancel.setMinimumHeight(ctrl_min_h)
        self.btn_cancel.clicked.connect(self.reject)
        self.btn_save = QPushButton(self.footer_bar)
        self.btn_save.setObjectName("PrimaryAction")
        self.btn_save.setMinimumHeight(ctrl_min_h)
        self.btn_save.setDefault(True)
        self.btn_save.clicked.connect(self._on_save_clicked)
        btn_row.addWidget(self.btn_cancel)
        btn_row.addWidget(self.btn_save)
        footer_lay.addLayout(btn_row)

        root.addWidget(self.footer_bar, 0)

    def _apply_theme_colors(self) -> None:
        pal = get_theme_manager().get_palette()
        sec = pal.get("text_secondary", "#a1a1aa")
        border = pal.get("border", "#3f3f46")
        self.lbl_privacy.setStyleSheet(f"color: {sec}; font-size: 11px;")
        self.lbl_img_note.setStyleSheet(f"color: {sec}; font-size: 11px;")
        self.footer_separator.setStyleSheet(f"background-color: {border}; border: none; max-height: 1px; min-height: 1px;")

    @Slot(str)
    def _on_theme_changed(self, _theme_key: str) -> None:
        self._apply_theme_colors()

    def _cleanup_signals(self, *_) -> None:
        if getattr(self, "_signals_cleaned", False):
            return
        self._signals_cleaned = True
        try:
            if hasattr(self, "_theme_manager"):
                self._theme_manager.theme_changed.disconnect(self._on_theme_changed)
        except (RuntimeError, TypeError):
            pass

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if not self._initial_shown:
            self._initial_shown = True
            self._apply_responsive_geometry(force_resize=not self._user_resized)
            self._clamp_to_available_screen()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if not self._initializing and not self._programmatic_resize:
            self._user_resized = True

    def _load_values(self) -> None:
        self._loading = True
        try:
            self.cb_enable_ai.setChecked(self._prefs.ai_enabled)
            self.combo_mode.setCurrentIndex(max(0, self.combo_mode.findData(self._prefs.mode)))
            self.combo_provider.setCurrentIndex(max(0, self.combo_provider.findData(self._prefs.provider_type)))
            self.edit_endpoint.setText(self._prefs.endpoint_url)
            self.edit_model.setText(self._prefs.model)
            self.spin_timeout.setValue(self._prefs.timeout_seconds)

            perms = self._prefs.permissions
            self.cb_perm_layers.setChecked(perms.allow_layer_ops)
            self.cb_perm_transforms.setChecked(perms.allow_transforms)
            self.cb_perm_filters.setChecked(perms.allow_filters)
            self.cb_perm_adjust.setChecked(perms.allow_adjustments)
            self.cb_perm_brush.setChecked(perms.allow_brush_ops)
            self.cb_perm_destructive.setChecked(perms.allow_destructive)
            self.cb_perm_confirm.setChecked(perms.require_confirmation_for_destructive)
            self.cb_perm_image_gen.setChecked(perms.allow_image_generation)
            self.cb_perm_image_upload.setChecked(perms.allow_external_image_upload)
            self.cb_perm_upload_consent.setChecked(perms.require_pixel_upload_confirmation)

            self.cb_enable_img_gen.setChecked(self._img_prefs.enabled)
            self.combo_img_provider.setCurrentIndex(max(0, self.combo_img_provider.findData(self._img_prefs.provider_type)))
            self.edit_img_endpoint.setText(self._img_prefs.endpoint_url)
            self.edit_img_model.setText(self._img_prefs.model)
            self.combo_img_aspect.setCurrentIndex(max(0, self.combo_img_aspect.findData(self._img_prefs.default_aspect_ratio)))
            self.combo_img_style.setCurrentIndex(max(0, self.combo_img_style.findData(self._img_prefs.default_style)))
            self.spin_img_timeout.setValue(self._img_prefs.timeout_seconds)
        finally:
            self._loading = False

        self._refresh_key_placeholder()
        self._refresh_img_key_placeholder()
        self._update_field_states()
        self._update_img_field_states()

    def _current_provider_type(self) -> str:
        return str(self.combo_provider.currentData() or "openai_compatible")

    def _current_img_provider_type(self) -> str:
        return str(self.combo_img_provider.currentData() or "openai_images")

    def _on_provider_changed(self) -> None:
        if self._loading:
            return
        pt = self._current_provider_type()
        preset = get_provider_preset(pt)
        known_defaults_ep = {p.default_endpoint for p in list_supported_providers()} | {
            "https://api.openai.com/v1/chat/completions",
            "",
        }
        known_defaults_model = {p.default_model for p in list_supported_providers()} | {""}
        if self.edit_endpoint.text().strip() in known_defaults_ep:
            self.edit_endpoint.setText(preset.default_endpoint)
        if self.edit_model.text().strip() in known_defaults_model:
            self.edit_model.setText(preset.default_model)
        self.edit_endpoint.setPlaceholderText(preset.default_endpoint)
        self.edit_model.setPlaceholderText(preset.default_model)
        self._key_cleared = False
        self._refresh_key_placeholder()

    def _on_img_provider_changed(self) -> None:
        if self._loading:
            return
        pt = self._current_img_provider_type()
        preset = get_image_gen_preset(pt)
        known_eps = {p.default_endpoint for p in list_image_gen_presets()} | {""}
        known_models = {p.default_model for p in list_image_gen_presets()} | {""}
        if self.edit_img_endpoint.text().strip() in known_eps:
            self.edit_img_endpoint.setText(preset.default_endpoint)
        if self.edit_img_model.text().strip() in known_models:
            self.edit_img_model.setText(preset.default_model)
        self.edit_img_endpoint.setPlaceholderText(preset.default_endpoint)
        self.edit_img_model.setPlaceholderText(preset.default_model)
        self._img_key_cleared = False
        self._refresh_img_key_placeholder()
        self._update_img_field_states()

    def _on_api_key_typed(self, text: str) -> None:
        if text.strip():
            self._key_cleared = False

    def _on_img_key_typed(self, text: str) -> None:
        if text.strip():
            self._img_key_cleared = False

    def _on_toggle_key_visibility(self) -> None:
        self._key_visible = not self._key_visible
        self.edit_api_key.setEchoMode(QLineEdit.Normal if self._key_visible else QLineEdit.Password)
        self._update_toggle_key_label()

    def _on_toggle_img_key_visibility(self) -> None:
        self._img_key_visible = not self._img_key_visible
        self.edit_img_api_key.setEchoMode(QLineEdit.Normal if self._img_key_visible else QLineEdit.Password)
        self._update_toggle_key_label()

    def _update_toggle_key_label(self) -> None:
        self.btn_toggle_key.setText(
            t("dialog.ai_settings.hide_key", default="Hide") if self._key_visible else t("dialog.ai_settings.show_key", default="Show")
        )
        self.btn_toggle_img_key.setText(
            t("dialog.ai_settings.hide_key", default="Hide") if self._img_key_visible else t("dialog.ai_settings.show_key", default="Show")
        )

    def _refresh_key_placeholder(self) -> None:
        pt = self._current_provider_type()
        if hasattr(self._cred_store, "get_masked_api_key_for_provider"):
            masked = self._cred_store.get_masked_api_key_for_provider(pt)
        else:
            masked = self._cred_store.get_masked_api_key()
        if masked and not self._key_cleared:
            self.edit_api_key.setPlaceholderText(masked)
        else:
            self.edit_api_key.setPlaceholderText(
                t("dialog.ai_settings.api_key_placeholder", default="Enter API key (stored securely)")
            )

    def _refresh_img_key_placeholder(self) -> None:
        pt = self._current_img_provider_type()
        masked = self._cred_store.get_masked_image_api_key(pt) if hasattr(self._cred_store, "get_masked_image_api_key") else ""
        if masked and not self._img_key_cleared:
            self.edit_img_api_key.setPlaceholderText(masked)
        else:
            self.edit_img_api_key.setPlaceholderText(
                t("dialog.ai_settings.api_key_placeholder", default="Enter API key (stored securely)")
            )

    def _update_field_states(self) -> None:
        ai_checked = self.cb_enable_ai.isChecked()
        is_ai = ai_checked and self.combo_mode.currentData() == "ai"
        self.combo_mode.setEnabled(ai_checked)
        self.combo_provider.setEnabled(is_ai)
        self.edit_endpoint.setEnabled(is_ai)
        self.edit_model.setEnabled(is_ai)
        self.edit_api_key.setEnabled(is_ai)
        self.btn_toggle_key.setEnabled(is_ai)
        self.btn_clear_key.setEnabled(is_ai)
        self.spin_timeout.setEnabled(is_ai)

    def _update_img_field_states(self) -> None:
        en = self.cb_enable_img_gen.isChecked()
        pt = self._current_img_provider_type()
        active = en and pt != "none"
        preset = get_image_gen_preset(pt)
        self.combo_img_provider.setEnabled(en)
        self.edit_img_endpoint.setEnabled(active)
        self.edit_img_model.setEnabled(active)
        self.edit_img_api_key.setEnabled(active and preset.requires_api_key)
        self.btn_toggle_img_key.setEnabled(active and preset.requires_api_key)
        self.btn_clear_img_key.setEnabled(active and preset.requires_api_key)
        self.combo_img_aspect.setEnabled(active)
        self.combo_img_style.setEnabled(active)
        self.spin_img_timeout.setEnabled(active)

    def _on_clear_key(self) -> None:
        self._key_cleared = True
        self.edit_api_key.clear()
        self._refresh_key_placeholder()

    def _on_clear_img_key(self) -> None:
        self._img_key_cleared = True
        self.edit_img_api_key.clear()
        self._refresh_img_key_placeholder()

    def _collect_preferences(self) -> AIPreferences:
        ai_enabled = self.cb_enable_ai.isChecked()
        mode = str(self.combo_mode.currentData() or "native") if ai_enabled else "native"
        pt = self._current_provider_type()
        perms = AgentPermissions(
            allow_layer_ops=self.cb_perm_layers.isChecked(),
            allow_transforms=self.cb_perm_transforms.isChecked(),
            allow_filters=self.cb_perm_filters.isChecked(),
            allow_adjustments=self.cb_perm_adjust.isChecked(),
            allow_brush_ops=self.cb_perm_brush.isChecked(),
            allow_destructive=self.cb_perm_destructive.isChecked(),
            require_confirmation_for_destructive=self.cb_perm_confirm.isChecked(),
            allow_document_reset=True,
            allow_image_generation=self.cb_perm_image_gen.isChecked(),
            allow_external_image_upload=self.cb_perm_image_upload.isChecked(),
            require_pixel_upload_confirmation=self.cb_perm_upload_consent.isChecked(),
        )
        return AIPreferences(
            ai_enabled=ai_enabled,
            mode=mode,
            provider_type=pt,
            endpoint_url=self.edit_endpoint.text().strip(),
            model=self.edit_model.text().strip(),
            timeout_seconds=float(self.spin_timeout.value()),
            permissions=perms,
        )

    def _collect_image_preferences(self) -> ImageGenPreferences:
        return ImageGenPreferences(
            enabled=self.cb_enable_img_gen.isChecked(),
            provider_type=self._current_img_provider_type(),
            endpoint_url=self.edit_img_endpoint.text().strip(),
            model=self.edit_img_model.text().strip(),
            default_aspect_ratio=str(self.combo_img_aspect.currentData() or "1:1"),
            default_style=str(self.combo_img_style.currentData() or "natural"),
            timeout_seconds=float(self.spin_img_timeout.value()),
            require_upload_consent=self.cb_perm_upload_consent.isChecked(),
        )

    def _validate_before_save(self, prefs: AIPreferences) -> Optional[str]:
        if not (prefs.ai_enabled and prefs.mode == "ai"):
            return None
        is_fa = get_localization_manager().current_locale.startswith("fa")

        _, err_en, err_fa = OpenAICompatibleProvider.validate_endpoint(prefs.endpoint_url)
        if err_en:
            return err_fa if is_fa else err_en

        if not prefs.model:
            return t("dialog.ai_settings.err_missing_model", default="Enter a model identifier before saving External AI mode.")

        preset = get_provider_preset(prefs.provider_type)
        if preset.requires_api_key:
            entered = self.edit_api_key.text().strip()
            has_existing = False
            if not self._key_cleared:
                if hasattr(self._cred_store, "get_api_key_for_provider"):
                    has_existing = bool(self._cred_store.get_api_key_for_provider(prefs.provider_type))
                else:
                    has_existing = self._cred_store.has_api_key()
            if not entered and not has_existing:
                return t("dialog.ai_settings.err_missing_key", default="Enter an API key for the selected provider before saving.")
        return None

    def _on_save_clicked(self) -> None:
        prefs = self._collect_preferences()
        err = self._validate_before_save(prefs)
        if err:
            pal = get_theme_manager().get_palette()
            danger = pal.get("danger", "#ef4444")
            self.lbl_test_status.setStyleSheet(f"color: {danger};")
            self.lbl_test_status.setText(err)
            self.tabs.setCurrentIndex(0)
            if hasattr(self, "intent_scroll"):
                self.intent_scroll.ensureWidgetVisible(self.lbl_test_status)
            return
        self.accept()

    def get_result(self) -> tuple[AIPreferences, Optional[str], bool]:
        """Return (new_preferences, new_api_key_or_none, key_cleared)."""
        entered = self.edit_api_key.text().strip() or None
        return self._collect_preferences(), entered, self._key_cleared

    def get_image_gen_result(self) -> tuple[ImageGenPreferences, Optional[str], bool]:
        """Return (new_image_prefs, new_image_api_key_or_none, key_cleared)."""
        entered = self.edit_img_api_key.text().strip() or None
        return self._collect_image_preferences(), entered, self._img_key_cleared

    def _on_test_connection(self) -> None:
        if self._probe_thread is not None and self._probe_thread.isRunning():
            return
        self.btn_test.setEnabled(False)
        pal = get_theme_manager().get_palette()
        self.lbl_test_status.setStyleSheet(f"color: {pal.get('text_secondary', '#a1a1aa')};")
        self.lbl_test_status.setText(t("dialog.ai_settings.testing", default="Testing connection..."))

        prefs = self._collect_preferences()
        if self.cb_enable_ai.isChecked() and self.combo_mode.currentData() == "ai":
            prefs.mode = "ai"
        thread = _ConnectionProbeThread(
            prefs=prefs,
            credential_store=self._cred_store,
            pending_key_input=self.edit_api_key.text(),
            key_cleared=self._key_cleared,
            parent=self,
        )
        self._probe_thread = thread
        self._active_probes.add(thread)
        thread.probe_done.connect(self._on_probe_done)
        thread.finished.connect(self._on_probe_thread_finished)
        self._probe_timer.start(int(max(5.0, float(prefs.timeout_seconds) + 5.0) * 1000))
        thread.start()

    def _on_probe_timeout(self) -> None:
        if self._probe_thread is not None and self._probe_thread.isRunning():
            self._probe_thread.cancel_event.set()
            self._probe_thread.requestInterruption()
        self._on_probe_done(False, "Connection probe timed out.", "زمان آزمایش اتصال به پایان رسید.")

    def _on_probe_done(self, ok: bool, msg_en: str, msg_fa: str) -> None:
        self._probe_timer.stop()
        self.btn_test.setEnabled(True)
        is_fa = get_localization_manager().current_locale.startswith("fa")
        msg = msg_fa if is_fa else msg_en
        pal = get_theme_manager().get_palette()
        color = "#16a34a" if ok else pal.get("danger", "#ef4444")
        self.lbl_test_status.setStyleSheet(f"color: {color}; font-weight: 500;")
        self.lbl_test_status.setText(msg)

    def _on_test_img_connection(self) -> None:
        if self._img_probe_thread is not None and self._img_probe_thread.isRunning():
            return
        self.btn_test_img.setEnabled(False)
        pal = get_theme_manager().get_palette()
        self.lbl_img_test_status.setStyleSheet(f"color: {pal.get('text_secondary', '#a1a1aa')};")
        self.lbl_img_test_status.setText(t("dialog.ai_settings.testing", default="Testing connection..."))

        img_prefs = self._collect_image_preferences()
        thread = _ImageGenProbeThread(
            img_prefs=img_prefs,
            credential_store=self._cred_store,
            pending_key_input=self.edit_img_api_key.text(),
            key_cleared=self._img_key_cleared,
            parent=self,
        )
        self._img_probe_thread = thread
        self._active_probes.add(thread)
        thread.probe_done.connect(self._on_img_probe_done)
        thread.finished.connect(self._on_probe_thread_finished)
        self._img_probe_timer.start(int(max(5.0, float(img_prefs.timeout_seconds) + 5.0) * 1000))
        thread.start()

    def _on_img_probe_timeout(self) -> None:
        if self._img_probe_thread is not None and self._img_probe_thread.isRunning():
            self._img_probe_thread.cancel_event.set()
            self._img_probe_thread.requestInterruption()
        self._on_img_probe_done(False, "Image connection probe timed out.", "زمان آزمایش اتصال سرویس تصویر به پایان رسید.")

    def _on_img_probe_done(self, ok: bool, msg_en: str, msg_fa: str) -> None:
        self._img_probe_timer.stop()
        self.btn_test_img.setEnabled(True)
        is_fa = get_localization_manager().current_locale.startswith("fa")
        msg = msg_fa if is_fa else msg_en
        pal = get_theme_manager().get_palette()
        color = "#16a34a" if ok else pal.get("danger", "#ef4444")
        self.lbl_img_test_status.setStyleSheet(f"color: {color}; font-weight: 500;")
        self.lbl_img_test_status.setText(msg)

    @Slot()
    def _on_probe_thread_finished(self) -> None:
        thread = self.sender()
        if isinstance(thread, QThread):
            thread.wait(50)
            self._active_probes.discard(thread)
            if self._probe_thread is thread:
                self._probe_thread = None
            if self._img_probe_thread is thread:
                self._img_probe_thread = None
            thread.deleteLater()

    def retranslate_ui(self) -> None:
        lm = get_localization_manager()
        self.setLayoutDirection(Qt.RightToLeft if lm.is_rtl else Qt.LeftToRight)
        self.setWindowTitle(t("dialog.ai_settings.title", default="Intent & AI Settings"))
        self.tabs.setTabText(0, t("dialog.ai_settings.tab_intent", default="Intent & Permissions"))
        self.tabs.setTabText(1, t("dialog.ai_settings.tab_image_gen", default="Image Generation"))

        self.provider_group.setTitle(t("dialog.ai_settings.provider_group", default="Intent Engine & Provider"))
        self.cb_enable_ai.setText(t("dialog.ai_settings.enable_ai", default="Enable External AI Provider"))
        self.lbl_mode.setText(t("dialog.ai_settings.mode", default="Processing Mode:"))
        self.combo_mode.setItemText(0, t("dialog.ai_settings.mode_native", default="Native Offline (No API Key)"))
        self.combo_mode.setItemText(1, t("dialog.ai_settings.mode_ai", default="External AI (OpenAI-Compatible)"))
        self.lbl_provider.setText(t("dialog.ai_settings.provider", default="Provider:"))
        for idx, preset in enumerate(list_supported_providers()):
            if idx < self.combo_provider.count():
                self.combo_provider.setItemText(idx, preset.display_name_fa if lm.is_rtl else preset.display_name_en)

        self.lbl_endpoint.setText(t("dialog.ai_settings.endpoint", default="Endpoint URL:"))
        self.lbl_model.setText(t("dialog.ai_settings.model", default="Model:"))
        self.lbl_api_key.setText(t("dialog.ai_settings.api_key", default="API Key:"))
        self._update_toggle_key_label()
        self.btn_clear_key.setText(t("dialog.ai_settings.clear_key", default="Clear"))
        self.lbl_timeout.setText(t("dialog.ai_settings.timeout", default="Timeout:"))
        self.btn_test.setText(t("dialog.ai_settings.test_connection", default="Test Connection"))

        self.perms_group.setTitle(t("dialog.ai_settings.permissions_group", default="Agent Capabilities & Safety"))
        self.cb_perm_layers.setText(t("dialog.ai_settings.perm_layers", default="Allow layer operations"))
        self.cb_perm_transforms.setText(t("dialog.ai_settings.perm_transforms", default="Allow resize, rotate, flip & crop"))
        self.cb_perm_filters.setText(t("dialog.ai_settings.perm_filters", default="Allow image filters & background removal"))
        self.cb_perm_adjust.setText(t("dialog.ai_settings.perm_adjustments", default="Allow color & light adjustments"))
        self.cb_perm_brush.setText(t("dialog.ai_settings.perm_brush", default="Allow brush configuration"))
        self.cb_perm_destructive.setText(t("dialog.ai_settings.perm_destructive", default="Allow destructive actions (delete/merge/crop)"))
        self.cb_perm_confirm.setText(t("dialog.ai_settings.perm_confirm_destructive", default="Require explicit confirmation before destructive actions"))
        self.cb_perm_image_gen.setText(t("dialog.ai_settings.perm_image_gen", default="Allow image generation & AI edit previews"))
        self.cb_perm_image_upload.setText(t("dialog.ai_settings.perm_image_upload", default="Allow uploading document snapshots to external image providers"))
        self.cb_perm_upload_consent.setText(t("dialog.ai_settings.perm_upload_consent", default="Ask explicit confirmation before uploading canvas pixels externally"))

        # Image Generation tab translations
        self.img_group.setTitle(t("dialog.ai_settings.img_provider_group", default="Image Generation & Edit Service"))
        self.cb_enable_img_gen.setText(t("dialog.ai_settings.enable_img_gen", default="Enable Image Generation / Edit Provider"))
        self.lbl_img_provider.setText(t("dialog.ai_settings.provider", default="Provider:"))
        for idx, preset in enumerate(list_image_gen_presets()):
            if idx < self.combo_img_provider.count():
                self.combo_img_provider.setItemText(idx, preset.display_name_fa if lm.is_rtl else preset.display_name_en)
        self.lbl_img_endpoint.setText(t("dialog.ai_settings.endpoint", default="Endpoint URL:"))
        self.lbl_img_model.setText(t("dialog.ai_settings.model", default="Model:"))
        self.lbl_img_api_key.setText(t("dialog.ai_settings.api_key", default="API Key:"))
        self.btn_clear_img_key.setText(t("dialog.ai_settings.clear_key", default="Clear"))
        self.lbl_img_aspect.setText(t("dialog.ai_settings.default_aspect", default="Default Aspect Ratio:"))
        self.lbl_img_style.setText(t("dialog.ai_settings.default_style", default="Default Style:"))
        self.lbl_img_timeout.setText(t("dialog.ai_settings.timeout", default="Timeout:"))
        self.btn_test_img.setText(t("dialog.ai_settings.test_connection", default="Test Connection"))
        self.lbl_img_note.setText(
            t(
                "dialog.ai_settings.img_isolation_note",
                default="Image Generation credentials are stored separately from Intent Assistant keys. Generated results always appear as a non-destructive preview first.",
            )
        )

        self.lbl_privacy.setText(
            t(
                "dialog.ai_settings.privacy_note",
                default="Privacy: Only layer names and dimensions are shared when External AI is active. Image pixels and API keys stay local.",
            )
        )
        self.btn_cancel.setText(t("dialog.common.cancel", default="Cancel"))
        self.btn_save.setText(t("dialog.common.save", default="Save"))
        self._refresh_key_placeholder()
        self._refresh_img_key_placeholder()

    def closeEvent(self, event) -> None:
        self._cleanup_signals()
        self._probe_timer.stop()
        self._img_probe_timer.stop()
        for thread in list(self._active_probes):
            if hasattr(thread, "cancel_event"):
                thread.cancel_event.set()
            thread.requestInterruption()
            if thread.isRunning():
                thread.quit()
            thread.wait(800)
            self._active_probes.discard(thread)
            thread.deleteLater()
        self._probe_thread = None
        self._img_probe_thread = None
        super().closeEvent(event)
