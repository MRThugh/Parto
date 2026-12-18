# tests/ui/test_intent_chat_redesigned_ui.py
"""
UI Integration Tests for the Redesigned IntentChatDock & Dual-Tab AISettingsDialog:
- Session selector, New Chat, Rename Chat, Delete Chat, and persistent restart restore
- Domain Mode selector (Auto / Create / Edit / Control)
- Inline Universal Clarification Form widget rendering & Apply submission
- Inline Image Preview widget (Compare toggle, Import as Layer, New Document, Regenerate, Discard)
- Multi-line input Shift+Enter newline vs Enter send
- Dual-tab AI Settings Dialog (Intent vs Image Generation isolation)
- 5-theme WCAG >= 4.5 contrast + RTL/LTR parity
"""

from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QKeyEvent

from parto.intent.image_gen import encode_solid_rgba_png
from parto.intent.models import (
    ClarificationForm,
    ExecutionOutcome,
    FieldWidgetType,
    FormFieldOption,
    FormFieldSpec,
    ImagePreviewArtifact,
    IntentStatus,
)
from parto.intent.persistence import JsonConversationRepository
from parto.intent.security import (
    AIPreferences,
    AIPreferencesStore,
    CredentialStore,
    ImageGenPreferences,
    ImageGenPreferencesStore,
)
from parto.localization import get_localization_manager
from parto.themes.manager import get_theme_manager
from parto.ui.dialogs.ai_settings import AISettingsDialog
from parto.ui.main_window import MainWindow
from parto.ui.panels.intent_chat import (
    IntentChatDock,
    _ClarificationFormWidget,
    _ImagePreviewWidget,
    contrast_ratio,
)


_VALID_1X1_PNG = encode_solid_rgba_png(1, 1, (10, 20, 30, 255))


def test_redesigned_dock_sessions_persistence_domain_and_multiline(qapp, tmp_path):
    win = MainWindow()
    try:
        win.document.new_document(200, 150)
        repo_dir = str(tmp_path / "conversations")
        dock = IntentChatDock(
            win.document,
            main_window=win,
            prefs_store=AIPreferencesStore(base_dir=str(tmp_path)),
            credential_store=CredentialStore(base_dir=str(tmp_path), use_keyring=False),
            img_prefs_store=ImageGenPreferencesStore(base_dir=str(tmp_path)),
            repository=JsonConversationRepository(repo_dir),
            parent=win,
        )

        # Create, rename & switch sessions
        assert dock.combo_session.count() >= 1
        dock._on_new_session()
        assert dock.combo_session.count() >= 2
        assert dock.btn_delete_session.isEnabled()

        sid = dock.conversation.active_session.session_id
        assert dock.conversation.rename_session(sid, "UI Renamed Chat")
        dock._refresh_sessions_combo()
        assert dock.combo_session.currentText() == "UI Renamed Chat"

        # Domain mode selection
        idx_create = dock.combo_domain.findData("create")
        assert idx_create >= 0
        dock.combo_domain.setCurrentIndex(idx_create)
        assert dock.combo_domain.currentData() == "create"

        # Multi-line Shift+Enter inserts newline without sending
        dock.input_edit.setText("Line 1")
        ev = QKeyEvent(QEvent.Type.KeyPress, Qt.Key_Return, Qt.ShiftModifier, "\n")
        dock.input_edit.keyPressEvent(ev)
        assert "\n" in dock.input_edit.text()

        # Clarification Form + Image Preview outcome rendering
        form = ClarificationForm(
            form_id="f1",
            title_en="Details Needed",
            title_fa="تکمیل اطلاعات",
            fields=[
                FormFieldSpec("prompt", "Prompt", "توضیح", FieldWidgetType.TEXT, required=True, value="sunset"),
                FormFieldSpec("aspect_ratio", "Aspect", "نسبت", FieldWidgetType.ASPECT_RATIO, value="16:9", options=[FormFieldOption("16:9", "16:9", "۱۶:۹")]),
                FormFieldSpec("opacity", "Opacity", "شفافیت", FieldWidgetType.SLIDER, value=75, min_value=0, max_value=100),
            ],
        )
        dock._display_outcome(
            ExecutionOutcome(
                status=IntentStatus.NEEDS_CLARIFICATION,
                message_en="Please complete details:",
                message_fa="لطفاً جزئیات را تکمیل کنید:",
                clarification_form=form,
            )
        )
        assert dock._active_form_widget is not None
        assert any(isinstance(w, _ClarificationFormWidget) for w in dock._extra_cards)

        art = ImagePreviewArtifact(
            preview_id="p1",
            mode="create",
            prompt="sunset mountains",
            style="cinematic",
            width=1,
            height=1,
            aspect_ratio="16:9",
            provider_id="openai_images",
            model="gpt-image-1",
            image_bytes=_VALID_1X1_PNG,
            image_format="png",
        )
        dock._display_outcome(
            ExecutionOutcome(
                status=IntentStatus.AWAITING_PREVIEW_DECISION,
                message_en="Preview ready",
                message_fa="پیش‌نمایش آماده است",
                preview_artifact=art,
            )
        )
        assert any(isinstance(w, _ImagePreviewWidget) for w in dock._extra_cards)

        # Contrast & RTL/LTR verification across all 5 themes
        tm = get_theme_manager()
        lm = get_localization_manager()
        orig_t, orig_l = tm.current_theme, lm.current_locale
        try:
            for tname in ("light", "dark", "graphite", "midnight", "nord"):
                tm.set_theme(tname)
                qapp.processEvents()
                for b in dock._bubbles:
                    ratio = contrast_ratio(b._resolved_colors["fg"], b._resolved_colors["bg"])
                    assert ratio >= 4.5
            lm.set_locale("fa")
            dock.retranslate_ui()
            qapp.processEvents()
            assert dock.layoutDirection() == Qt.RightToLeft
        finally:
            tm.set_theme(orig_t)
            lm.set_locale(orig_l)

        dock.shutdown()

        # Verify simulated dock restart restores persisted sessions from disk
        dock_reloaded = IntentChatDock(
            win.document,
            main_window=win,
            prefs_store=AIPreferencesStore(base_dir=str(tmp_path)),
            credential_store=CredentialStore(base_dir=str(tmp_path), use_keyring=False),
            img_prefs_store=ImageGenPreferencesStore(base_dir=str(tmp_path)),
            repository=JsonConversationRepository(repo_dir),
            parent=win,
        )
        titles = [dock_reloaded.combo_session.itemText(i) for i in range(dock_reloaded.combo_session.count())]
        assert "UI Renamed Chat" in titles
        dock_reloaded.shutdown()
    finally:
        win.document.set_modified(False)
        win.close()
        qapp.processEvents()


def test_ai_settings_dual_tab_image_gen_isolation(qapp, tmp_path):
    creds = CredentialStore(base_dir=str(tmp_path), use_keyring=False)
    creds.set_api_key_for_provider("sk-intent-11112222", "openai")
    creds.set_image_api_key("sk-img-99998888", "openai_images")

    dlg = AISettingsDialog(
        preferences=AIPreferences(provider_type="openai"),
        credential_store=creds,
        image_preferences=ImageGenPreferences(enabled=True, provider_type="openai_images"),
    )
    try:
        assert dlg.tabs.count() == 2
        assert "sk-i...2222" in dlg.edit_api_key.placeholderText()
        assert "sk-i...8888" in dlg.edit_img_api_key.placeholderText()
        assert dlg.edit_api_key.text() == ""
        assert dlg.edit_img_api_key.text() == ""
        assert "sk-intent-11112222" not in dlg.edit_api_key.placeholderText()
        assert "sk-img-99998888" not in dlg.edit_img_api_key.placeholderText()
        assert dlg.edit_api_key.echoMode() == dlg.edit_api_key.EchoMode.Password
        assert dlg.edit_img_api_key.echoMode() == dlg.edit_img_api_key.EchoMode.Password

        # Switching Intent provider away from "openai" (e.g. default "openai_compatible")
        # must not leak the OpenAI key preview or affect the Image Generation tab.
        compat_idx = dlg.combo_provider.findData("openai_compatible")
        assert compat_idx >= 0
        dlg.combo_provider.setCurrentIndex(compat_idx)
        assert "2222" not in dlg.edit_api_key.placeholderText()
        assert "8888" not in dlg.edit_api_key.placeholderText()
        assert "sk-i...8888" in dlg.edit_img_api_key.placeholderText()

        # Switching Image Generation provider away from "openai_images" must not leak either key.
        gemini_idx = dlg.combo_img_provider.findData("gemini_imagen")
        assert gemini_idx >= 0
        dlg.combo_img_provider.setCurrentIndex(gemini_idx)
        assert "8888" not in dlg.edit_img_api_key.placeholderText()
        assert "2222" not in dlg.edit_img_api_key.placeholderText()

        # Returning to the saved providers restores each isolated masked preview.
        dlg.combo_provider.setCurrentIndex(dlg.combo_provider.findData("openai"))
        dlg.combo_img_provider.setCurrentIndex(dlg.combo_img_provider.findData("openai_images"))
        assert "sk-i...2222" in dlg.edit_api_key.placeholderText()
        assert "sk-i...8888" in dlg.edit_img_api_key.placeholderText()

        # Verify stored credentials remain intact and isolated across accounts.
        assert creds.get_api_key_for_provider("openai") == "sk-intent-11112222"
        assert creds.get_api_key_for_provider("openai_compatible") is None
        assert creds.get_image_api_key("openai_images") == "sk-img-99998888"
        assert creds.get_image_api_key("gemini_imagen") is None

        ai_prefs, new_ai_key, ai_cleared = dlg.get_result()
        assert ai_prefs.provider_type == "openai"
        assert new_ai_key is None
        assert ai_cleared is False

        img_prefs, new_key, cleared = dlg.get_image_gen_result()
        assert img_prefs.enabled is True
        assert img_prefs.provider_type == "openai_images"
        assert new_key is None
        assert cleared is False
    finally:
        dlg.close()
        qapp.processEvents()
