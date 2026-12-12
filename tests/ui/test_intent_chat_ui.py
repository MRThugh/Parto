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
