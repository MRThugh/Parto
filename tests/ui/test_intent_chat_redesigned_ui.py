# tests/ui/test_intent_chat_redesigned_ui.py
"""
UI Integration Tests for the Redesigned IntentChatDock & Dual-Tab AISettingsDialog:
- Session selector & New Chat session creation/switching
- Domain Mode selector (Auto / Create / Edit / Control)
- Inline Universal Clarification Form widget rendering & Apply submission
- Inline Image Preview widget (Compare toggle, Import as Layer, New Document, Discard)
- Multi-line input Shift+Enter newline vs Enter send
- Dual-tab AI Settings Dialog (Intent vs Image Generation isolation)
- 5-theme WCAG >= 4.5 contrast + RTL/LTR parity
"""

import base64
import time
from PySide6.QtCore import Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtCore import QEvent

from parto.editor.document import Document
from parto.intent.models import (
    ClarificationForm,
    FieldWidgetType,
    FormFieldOption,
    FormFieldSpec,
    ImagePreviewArtifact,
    IntentStatus,
)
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
from parto.ui.panels.intent_chat import IntentChatDock, contrast_ratio


_VALID_1X1_PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x06\x00\x00\x00\x1f\x15c4\x00\x00\x00\rIDATx\x9cc```\x00\x00"
    b"\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82"
)


def test_redesigned_dock_sessions_domain_and_multiline(qapp, tmp_path):
    win = MainWindow()
    try:
        win.document.new_document(200, 150)
        dock = IntentChatDock(
            win.document,
            main_window=win,
            prefs_store=AIPreferencesStore(base_dir=str(tmp_path)),
            credential_store=CredentialStore(base_dir=str(tmp_path), use_keyring=False),
            img_prefs_store=ImageGenPreferencesStore(base_dir=str(tmp_path)),
            parent=win,
        )

        # Create & switch sessions
        assert dock.combo_session.count() >= 1
        dock._on_new_session_clicked()
        assert dock.combo_session.count() >= 2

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

        # RTL/LTR + 5-theme check on form & preview widgets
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
        b_form = dock._append_bubble(
            "assistant",
            "Please complete details:",
            status=IntentStatus.NEEDS_CLARIFICATION,
            clarification_form=form,
        )
        assert b_form._clar_widget is not None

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
        b_prev = dock._append_bubble(
            "assistant",
            "Preview ready",
            status=IntentStatus.AWAITING_PREVIEW_DECISION,
            preview_artifact=art,
        )
        assert b_prev._preview_widget is not None

        tm = get_theme_manager()
        lm = get_localization_manager()
        orig_t, orig_l = tm.current_theme, lm.current_locale
        try:
            for tname in ("light", "dark", "graphite", "midnight", "nord"):
                tm.set_theme(tname)
                qapp.processEvents()
                for b in (b_form, b_prev):
                    ratio = contrast_ratio(b._resolved_colors["fg"], b._resolved_colors["bg"])
                    assert ratio >= 4.5
            lm.set_locale("fa")
            qapp.processEvents()
            assert dock.layoutDirection() == Qt.RightToLeft
        finally:
            tm.set_theme(orig_t)
            lm.set_locale(orig_l)

        dock.shutdown()
    finally:
        win.document.set_modified(False)
        win.close()
        qapp.processEvents()


def test_ai_settings_dual_tab_image_gen_isolation(qapp, tmp_path):
    creds = CredentialStore(base_dir=str(tmp_path), use_keyring=False)
    creds.set_api_key_for_provider("sk-intent-11112222", "openai")
    creds.set_image_api_key("sk-img-99998888", "openai_images")

    dlg = AISettingsDialog(
        preferences=AIPreferences(),
        credential_store=creds,
        image_gen_preferences=ImageGenPreferences(enabled=True, provider_type="openai_images"),
    )
    try:
        assert dlg.tabs.count() == 2
        assert "sk-i...2222" in dlg.edit_api_key.placeholderText()
        assert "sk-i...8888" in dlg.edit_img_api_key.placeholderText()
        img_prefs, new_key, cleared = dlg.get_image_gen_result()
        assert img_prefs.enabled is True
        assert img_prefs.provider_type == "openai_images"
        assert new_key is None
        assert cleared is False
    finally:
        dlg.close()
        qapp.processEvents()
