# parto/ui/dialogs/ai_settings.py
"""
Parto Multi-Layer Intent System — AI & Agent Settings Dialog
Configures Native vs Optional External AI mode, provider preset selection,
Base URL / endpoint, model identifier, masked API key stored in isolated
CredentialStore, timeout, agent permission toggles, and live non-blocking
connection verification.
Author: Ali Kamrani (MRThugh)
"""

from __future__ import annotations
import threading
from typing import Optional

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ...intent.models import AgentPermissions
from ...intent.providers import (
    NativeIntentProvider,
    OpenAICompatibleProvider,
    get_provider_preset,
    list_supported_providers,
)
from ...intent.security import AIPreferences, CredentialStore
from ...localization import get_localization_manager, t
from ...themes.manager import get_theme_manager


class _ConnectionProbeThread(QThread):
    """Background worker testing provider connectivity without blocking Qt UI."""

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
        self.probe_done.emit(ok, msg_en, msg_fa)


class AISettingsDialog(QDialog):
    """Modal configuration dialog for Intent mode, external AI provider, and agent permissions."""

    def __init__(
        self,
        preferences: AIPreferences,
        credential_store: CredentialStore,
        parent: Optional[QWidget] = None,
    ):
        super().__init__(parent)
        self._prefs = AIPreferences.from_dict(preferences.to_dict())
        self._cred_store = credential_store
        self._key_cleared = False
        self._key_visible = False
        self._probe_thread: Optional[_ConnectionProbeThread] = None
        self._loading = False

        self.setModal(True)
        self.setMinimumSize(500, 560)
        self.resize(540, 600)
        self._init_ui()
        self._load_values()
        self.retranslate_ui()
        self._apply_theme_colors()

    def _init_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(18, 18, 18, 18)
        root.setSpacing(12)

        # --- Provider Section ---
        self.provider_group = QGroupBox(self)
        p_form = QFormLayout(self.provider_group)
        p_form.setSpacing(10)

        self.cb_enable_ai = QCheckBox(self)
        self.cb_enable_ai.toggled.connect(self._update_field_states)
        p_form.addRow("", self.cb_enable_ai)

        self.lbl_mode = QLabel(self)
        self.combo_mode = QComboBox(self)
        self.combo_mode.addItem("", "native")
        self.combo_mode.addItem("", "ai")
        self.combo_mode.currentIndexChanged.connect(self._update_field_states)
        p_form.addRow(self.lbl_mode, self.combo_mode)

        self.lbl_provider = QLabel(self)
        self.combo_provider = QComboBox(self)
        for preset in list_supported_providers():
            self.combo_provider.addItem(preset.display_name_en, preset.provider_type)
        self.combo_provider.currentIndexChanged.connect(self._on_provider_changed)
        p_form.addRow(self.lbl_provider, self.combo_provider)

        self.lbl_endpoint = QLabel(self)
        self.edit_endpoint = QLineEdit(self)
        self.edit_endpoint.setPlaceholderText("https://api.openai.com/v1")
        p_form.addRow(self.lbl_endpoint, self.edit_endpoint)

        self.lbl_model = QLabel(self)
        self.edit_model = QLineEdit(self)
        self.edit_model.setPlaceholderText("gpt-4o-mini")
        p_form.addRow(self.lbl_model, self.edit_model)

        self.lbl_api_key = QLabel(self)
        key_row = QHBoxLayout()
        key_row.setSpacing(6)
        self.edit_api_key = QLineEdit(self)
        self.edit_api_key.setEchoMode(QLineEdit.Password)
        self.edit_api_key.textChanged.connect(self._on_api_key_typed)
        self.btn_toggle_key = QPushButton(self)
        self.btn_toggle_key.clicked.connect(self._on_toggle_key_visibility)
        self.btn_clear_key = QPushButton(self)
        self.btn_clear_key.clicked.connect(self._on_clear_key)
        key_row.addWidget(self.edit_api_key, 1)
        key_row.addWidget(self.btn_toggle_key)
        key_row.addWidget(self.btn_clear_key)
        p_form.addRow(self.lbl_api_key, key_row)

        self.lbl_timeout = QLabel(self)
        self.spin_timeout = QDoubleSpinBox(self)
        self.spin_timeout.setRange(2.0, 120.0)
        self.spin_timeout.setSingleStep(1.0)
        self.spin_timeout.setDecimals(0)
        self.spin_timeout.setSuffix(" s")
        p_form.addRow(self.lbl_timeout, self.spin_timeout)

        test_row = QHBoxLayout()
        self.btn_test = QPushButton(self)
        self.btn_test.clicked.connect(self._on_test_connection)
        self.lbl_test_status = QLabel(self)
        self.lbl_test_status.setWordWrap(True)
        test_row.addWidget(self.btn_test)
        test_row.addWidget(self.lbl_test_status, 1)
        p_form.addRow("", test_row)

        root.addWidget(self.provider_group)

        # --- Agent Permissions Section ---
        self.perms_group = QGroupBox(self)
        perms_lay = QVBoxLayout(self.perms_group)
        perms_lay.setSpacing(6)

        self.cb_perm_layers = QCheckBox(self)
        self.cb_perm_transforms = QCheckBox(self)
        self.cb_perm_filters = QCheckBox(self)
        self.cb_perm_adjust = QCheckBox(self)
        self.cb_perm_brush = QCheckBox(self)
        self.cb_perm_destructive = QCheckBox(self)
        self.cb_perm_confirm = QCheckBox(self)

        for cb in (
            self.cb_perm_layers,
            self.cb_perm_transforms,
            self.cb_perm_filters,
            self.cb_perm_adjust,
            self.cb_perm_brush,
            self.cb_perm_destructive,
            self.cb_perm_confirm,
        ):
            perms_lay.addWidget(cb)

        root.addWidget(self.perms_group)

        self.lbl_privacy = QLabel(self)
        self.lbl_privacy.setWordWrap(True)
        root.addWidget(self.lbl_privacy)

        # Buttons
        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        self.btn_cancel = QPushButton(self)
        self.btn_cancel.clicked.connect(self.reject)
        self.btn_save = QPushButton(self)
        self.btn_save.setObjectName("PrimaryAction")
        self.btn_save.setDefault(True)
        self.btn_save.clicked.connect(self._on_save_clicked)
        btn_row.addWidget(self.btn_cancel)
        btn_row.addWidget(self.btn_save)
        root.addLayout(btn_row)

    def _apply_theme_colors(self) -> None:
        pal = get_theme_manager().get_palette()
        sec = pal.get("text_secondary", "#a1a1aa")
        self.lbl_privacy.setStyleSheet(f"color: {sec}; font-size: 11px;")

    def _load_values(self) -> None:
        self._loading = True
        try:
            self.cb_enable_ai.setChecked(self._prefs.ai_enabled)
            mode_idx = self.combo_mode.findData(self._prefs.mode)
            self.combo_mode.setCurrentIndex(max(0, mode_idx))

            prov_idx = self.combo_provider.findData(self._prefs.provider_type)
            self.combo_provider.setCurrentIndex(max(0, prov_idx))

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
        finally:
            self._loading = False

        self._refresh_key_placeholder()
        self._update_field_states()

    def _current_provider_type(self) -> str:
        return str(self.combo_provider.currentData() or "openai_compatible")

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

    def _on_api_key_typed(self, text: str) -> None:
        if text.strip():
            self._key_cleared = False

    def _on_toggle_key_visibility(self) -> None:
        self._key_visible = not self._key_visible
        self.edit_api_key.setEchoMode(QLineEdit.Normal if self._key_visible else QLineEdit.Password)
        self._update_toggle_key_label()

    def _update_toggle_key_label(self) -> None:
        if self._key_visible:
            self.btn_toggle_key.setText(t("dialog.ai_settings.hide_key", default="Hide"))
        else:
            self.btn_toggle_key.setText(t("dialog.ai_settings.show_key", default="Show"))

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

    def _on_clear_key(self) -> None:
        self._key_cleared = True
        self.edit_api_key.clear()
        self._refresh_key_placeholder()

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

    def _validate_before_save(self, prefs: AIPreferences) -> Optional[str]:
        if not (prefs.ai_enabled and prefs.mode == "ai"):
            return None
        is_fa = get_localization_manager().current_locale.startswith("fa")

        _, err_en, err_fa = OpenAICompatibleProvider.validate_endpoint(prefs.endpoint_url)
        if err_en:
            return err_fa if is_fa else err_en

        if not prefs.model:
            return t(
                "dialog.ai_settings.err_missing_model",
                default="Enter a model identifier before saving External AI mode.",
            )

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
                return t(
                    "dialog.ai_settings.err_missing_key",
                    default="Enter an API key for the selected provider before saving.",
                )
        return None

    def _on_save_clicked(self) -> None:
        prefs = self._collect_preferences()
        err = self._validate_before_save(prefs)
        if err:
            pal = get_theme_manager().get_palette()
            danger = pal.get("danger", "#ef4444")
            self.lbl_test_status.setStyleSheet(f"color: {danger};")
            self.lbl_test_status.setText(err)
            return
        self.accept()

    def get_result(self) -> tuple[AIPreferences, Optional[str], bool]:
        """Return (new_preferences, new_api_key_or_none, key_cleared)."""
        entered = self.edit_api_key.text().strip() or None
        return self._collect_preferences(), entered, self._key_cleared

    def _on_test_connection(self) -> None:
        if self._probe_thread is not None and self._probe_thread.isRunning():
            return
        self.btn_test.setEnabled(False)
        pal = get_theme_manager().get_palette()
        self.lbl_test_status.setStyleSheet(f"color: {pal.get('text_secondary', '#a1a1aa')};")
        self.lbl_test_status.setText(t("dialog.ai_settings.testing", default="Testing connection..."))

        prefs = self._collect_preferences()
        # Allow testing external endpoint cleanly whenever External AI mode is selected in the combo
        if self.cb_enable_ai.isChecked() and self.combo_mode.currentData() == "ai":
            prefs.mode = "ai"
        self._probe_thread = _ConnectionProbeThread(
            prefs=prefs,
            credential_store=self._cred_store,
            pending_key_input=self.edit_api_key.text(),
            key_cleared=self._key_cleared,
            parent=self,
        )
        self._probe_thread.probe_done.connect(self._on_probe_done)
        self._probe_thread.start()

    def _on_probe_done(self, ok: bool, msg_en: str, msg_fa: str) -> None:
        self.btn_test.setEnabled(True)
        is_fa = get_localization_manager().current_locale.startswith("fa")
        msg = msg_fa if is_fa else msg_en
        pal = get_theme_manager().get_palette()
        color = "#16a34a" if ok else pal.get("danger", "#ef4444")
        self.lbl_test_status.setStyleSheet(f"color: {color}; font-weight: 500;")
        self.lbl_test_status.setText(msg)

    def retranslate_ui(self) -> None:
        lm = get_localization_manager()
        self.setLayoutDirection(Qt.RightToLeft if lm.is_rtl else Qt.LeftToRight)
        self.setWindowTitle(t("dialog.ai_settings.title", default="Intent & AI Settings"))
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
        self.lbl_privacy.setText(
            t(
                "dialog.ai_settings.privacy_note",
                default="Privacy: Only layer names and dimensions are shared when External AI is active. Image pixels and API keys stay local.",
            )
        )
        self.btn_cancel.setText(t("dialog.common.cancel", default="Cancel"))
        self.btn_save.setText(t("dialog.common.save", default="Save"))
        self._refresh_key_placeholder()

    def closeEvent(self, event) -> None:
        if self._probe_thread is not None and self._probe_thread.isRunning():
            self._probe_thread.cancel_event.set()
            self._probe_thread.wait(500)
        super().closeEvent(event)
