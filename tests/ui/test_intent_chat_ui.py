# tests/ui/test_intent_chat_ui.py
"""
UI integration tests for IntentChatDock, MainWindow integration, F6 View menu toggle,
EN/FA + RTL runtime localization, confirmation controls, Undo/Redo parity, and AISettingsDialog.
Author: Ali Kamrani (MRThugh)
"""

import time
from PySide6.QtCore import Qt

from parto.intent.models import IntentStatus
from parto.intent.security import AIPreferences, AIPreferencesStore, CredentialStore
from parto.localization import get_localization_manager
from parto.ui.dialogs.ai_settings import AISettingsDialog
from parto.ui.main_window import MainWindow
from parto.ui.panels.intent_chat import IntentChatDock


def _wait_for_dock_idle(dock: IntentChatDock, qapp, timeout_s: float = 3.0) -> None:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        qapp.processEvents()
        if dock._worker is None or not dock._worker.isRunning():
            qapp.processEvents()
            return
        time.sleep(0.01)


def test_intent_chat_dock_main_window_integration_and_rtl(qapp, tmp_path):
    lm = get_localization_manager()
    orig_locale = lm.current_locale
    lm.set_locale("en")
    qapp.processEvents()

    win = MainWindow()
    try:
        win.show()
        qapp.processEvents()
        assert hasattr(win, "intent_dock")
        assert hasattr(win, "act_tintent")
        assert win.act_tintent.shortcut().toString() == "F6"

        # Toggle visible cleanly
        win.set_intent_dock_visible(True, animate=False)
        qapp.processEvents()
        assert win.intent_dock.isVisible() is True
        assert win.act_tintent.isChecked() is True

        # Switch runtime locale to FA -> RTL direction updates cleanly
        lm.set_locale("fa")
        qapp.processEvents()
        assert win.intent_dock.layoutDirection() == Qt.RightToLeft
        assert win.intent_dock.btn_send.text() == "ارسال"
        assert "دستیار" in win.act_tintent.text()

        # Switch back to EN -> LTR
        lm.set_locale("en")
        qapp.processEvents()
        assert win.intent_dock.layoutDirection() == Qt.LeftToRight
        assert win.intent_dock.btn_send.text() == "Send"
    finally:
        lm.set_locale(orig_locale)
        win.document.set_modified(False)
        win.close()
        qapp.processEvents()


def test_intent_chat_send_confirmation_and_undo_redo_parity(qapp, tmp_path):
    lm = get_localization_manager()
    orig_locale = lm.current_locale
    lm.set_locale("en")
    qapp.processEvents()

    win = MainWindow()
    try:
        win.document.new_document(120, 90)
        dock = IntentChatDock(
            win.document,
            main_window=win,
            prefs_store=AIPreferencesStore(base_dir=str(tmp_path)),
            credential_store=CredentialStore(base_dir=str(tmp_path), use_keyring=False),
            parent=win,
        )

        # Send layer creation instruction asynchronously
        dock.input_edit.setText("add layer named Accent")
        dock.send_current_input()
        _wait_for_dock_idle(dock, qapp)

        assert len(win.document.layers) == 2
        assert win.document.active_layer.name == "Accent"
        assert len(dock._bubbles) == 2
        assert dock._bubbles[-1]._status == IntentStatus.COMPLETED

        # Destructive command triggers inline Confirm / Cancel buttons
        dock.input_edit.setText("delete layer Accent")
        dock.send_current_input()
        _wait_for_dock_idle(dock, qapp)

        confirm_bubble = dock._bubbles[-1]
        assert confirm_bubble._status == IntentStatus.AWAITING_CONFIRMATION
        assert confirm_bubble.btn_confirm is not None
        assert len(win.document.layers) == 2

        # Click inline Confirm button
        confirm_bubble.btn_confirm.click()
        qapp.processEvents()
        assert len(win.document.layers) == 1
        assert dock._bubbles[-1]._status == IntentStatus.COMPLETED

        # Undo via document history restores deleted Accent layer cleanly
        assert win.document.undo() is True
        assert len(win.document.layers) == 2
        assert win.document.undo() is True
        assert len(win.document.layers) == 1

        # Clear conversation resets history & bubbles
        dock.clear_conversation()
        assert len(dock._bubbles) == 0
        assert len(dock.conversation.messages) == 0
        dock.shutdown()
    finally:
        lm.set_locale(orig_locale)
        win.document.set_modified(False)
        win.close()
        qapp.processEvents()


def test_ai_settings_dialog_masked_key_and_offline_probe(qapp, tmp_path):
    creds = CredentialStore(base_dir=str(tmp_path), use_keyring=False)
    creds.set_api_key("sk-supersecret123456")
    prefs = AIPreferences(ai_enabled=False, mode="native")

    dlg = AISettingsDialog(preferences=prefs, credential_store=creds)
    try:
        assert "sk-s...3456" in dlg.edit_api_key.placeholderText()
        assert dlg.edit_api_key.text() == ""
        assert dlg.cb_perm_layers.isChecked() is True

        # Test offline connection probe
        dlg._on_test_connection()
        deadline = time.time() + 3.0
        while time.time() < deadline:
            qapp.processEvents()
            if dlg._probe_thread is None or not dlg._probe_thread.isRunning():
                qapp.processEvents()
                break
            time.sleep(0.01)

        assert "ready" in dlg.lbl_test_status.text().lower() or "آماده" in dlg.lbl_test_status.text()

        # Toggle AI mode and check permission collection
        dlg.cb_enable_ai.setChecked(True)
        idx = dlg.combo_mode.findData("ai")
        dlg.combo_mode.setCurrentIndex(idx)
        dlg.cb_perm_destructive.setChecked(False)
        new_prefs, entered, cleared = dlg.get_result()
        assert new_prefs.ai_enabled is True
        assert new_prefs.mode == "ai"
        assert new_prefs.permissions.allow_destructive is False
        assert entered is None
        assert cleared is False
    finally:
        dlg.close()
        qapp.processEvents()


def test_ai_settings_dialog_provider_switch_show_key_and_validation(qapp, tmp_path):
    creds = CredentialStore(base_dir=str(tmp_path), use_keyring=False)
    prefs = AIPreferences(ai_enabled=True, mode="ai", provider_type="openai", endpoint_url="https://api.openai.com/v1", model="gpt-4o-mini")
    dlg = AISettingsDialog(preferences=prefs, credential_store=creds)
    try:
        # Provider switching updates default Base URL and model when at preset defaults
        or_idx = dlg.combo_provider.findData("openrouter")
        assert or_idx >= 0
        dlg.combo_provider.setCurrentIndex(or_idx)
        assert "openrouter.ai" in dlg.edit_endpoint.text()

        # Toggle Show/Hide API key echo mode
        dlg.btn_toggle_key.click()
        assert dlg.edit_api_key.echoMode() == dlg.edit_api_key.EchoMode.Normal
        dlg.btn_toggle_key.click()
        assert dlg.edit_api_key.echoMode() == dlg.edit_api_key.EchoMode.Password

        # Empty model triggers inline validation failure rather than silent fallback
        dlg.edit_model.clear()
        dlg._on_save_clicked()
        assert dlg.result() != dlg.DialogCode.Accepted
        assert dlg.lbl_test_status.text() != ""
    finally:
        dlg.close()
        qapp.processEvents()


def test_intent_chat_bubble_contrast_light_dark_states_and_rtl_multiline(qapp, tmp_path):
    from parto.themes.manager import get_theme_manager
    from parto.ui.panels.intent_chat import _relative_luminance, contrast_ratio

    tm = get_theme_manager()
    lm = get_localization_manager()
    orig_theme = tm.current_theme
    orig_locale = lm.current_locale

    win = MainWindow()
    try:
        win.document.new_document(100, 100)
        dock = IntentChatDock(
            win.document,
            main_window=win,
            prefs_store=AIPreferencesStore(base_dir=str(tmp_path)),
            credential_store=CredentialStore(base_dir=str(tmp_path), use_keyring=False),
            parent=win,
        )

        # Create user, completed, awaiting confirmation, clarification, and error bubbles
        b_user = dock._append_bubble("user", "Make the image brighter")
        b_ok = dock._append_bubble(
            "assistant",
            "Completed:\nBrightness updated cleanly.",
            status=IntentStatus.COMPLETED,
            steps_summary="Adjust brightness=1.25",
        )
        b_warn = dock._append_bubble(
            "assistant",
            "Please confirm destructive action:\nDelete layer 'Overlay'",
            status=IntentStatus.AWAITING_CONFIRMATION,
            awaiting_confirmation=True,
        )
        b_clar = dock._append_bubble(
            "assistant",
            "شفافیت لایه را روی چند درصد تنظیم کنم؟\nلطفاً عددی بین ۰ تا ۱۰۰ بنویسید.",
            status=IntentStatus.NEEDS_CLARIFICATION,
        )
        b_err = dock._append_bubble(
            "assistant",
            "Error:\nUnsupported endpoint URL.",
            status=IntentStatus.FAILED,
        )

        # Verify RTL/LTR alignment on Persian multiline vs English multiline
        assert b_clar.body.layoutDirection() == Qt.RightToLeft
        assert bool(b_clar.body.alignment() & Qt.AlignRight)
        lm.set_locale("en")
        b_ok._update_text_direction()
        assert b_ok.body.layoutDirection() == Qt.LeftToRight
        assert bool(b_ok.body.alignment() & Qt.AlignLeft)

        # Verify readability and contrast across both Light and Dark themes (never black bg in Light!)
        for theme_key in ("light", "dark", "graphite", "midnight", "nord"):
            tm.set_theme(theme_key)
            qapp.processEvents()
            for bubble in (b_user, b_ok, b_warn, b_clar, b_err):
                colors = bubble._resolved_colors
                ratio = contrast_ratio(colors["fg"], colors["bg"])
                assert ratio >= 4.5, f"Low contrast ({ratio:.2f}) in theme={theme_key} role={bubble._role} status={bubble._status}"
                if theme_key == "light" and bubble._role == "assistant":
                    # Light theme assistant explanation/result background must be bright, never black
                    assert _relative_luminance(colors["bg"]) > 0.70, f"Assistant bg too dark in light theme: {colors['bg']}"
                    assert "panel_bg" not in bubble.styleSheet()
                    assert f"color: {colors['fg']}" in bubble.styleSheet()

        dock.shutdown()
    finally:
        tm.set_theme(orig_theme)
        lm.set_locale(orig_locale)
        win.document.set_modified(False)
        win.close()
        qapp.processEvents()

