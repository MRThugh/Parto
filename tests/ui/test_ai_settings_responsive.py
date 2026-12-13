# tests/ui/test_ai_settings_responsive.py
"""
UI & Regression Tests for Responsive AISettingsDialog Layout and Persistent Save/Cancel Accessibility.
Covers:
- Default window size and small-screen geometry clamping
- Vertical and horizontal resizing without clipping or overlapping footer controls
- Scrollable tab content (QScrollArea) with Save & Cancel permanently outside the scroll area
- Scrolling to bottom while keeping Save & Cancel visible and clickable
- Provider change, API configuration edit, save, and persisted reload
- Dark and Light themes
- RTL (Persian) and LTR (English) layout parity
"""

from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QScrollArea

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


def _assert_buttons_accessible(dlg: AISettingsDialog, qapp) -> None:
    """Assert Save and Cancel are visible, unclipped, inside dialog rect, and outside scroll areas."""
    qapp.processEvents()
    assert dlg.footer_bar.isVisible()
    assert dlg.btn_save.isVisible()
    assert dlg.btn_cancel.isVisible()
    assert dlg.btn_save.width() > 0 and dlg.btn_save.height() > 0
    assert dlg.btn_cancel.width() > 0 and dlg.btn_cancel.height() > 0

    # Ensure footer buttons are outside both scroll areas
    assert not dlg.intent_scroll.isAncestorOf(dlg.btn_save)
    assert not dlg.intent_scroll.isAncestorOf(dlg.btn_cancel)
    assert not dlg.img_scroll.isAncestorOf(dlg.btn_save)
    assert not dlg.img_scroll.isAncestorOf(dlg.btn_cancel)

    dlg_rect = dlg.rect()
    save_tl = dlg.btn_save.mapTo(dlg, QPoint(0, 0))
    save_br = dlg.btn_save.mapTo(dlg, QPoint(dlg.btn_save.width() - 1, dlg.btn_save.height() - 1))
    cancel_tl = dlg.btn_cancel.mapTo(dlg, QPoint(0, 0))
    cancel_br = dlg.btn_cancel.mapTo(dlg, QPoint(dlg.btn_cancel.width() - 1, dlg.btn_cancel.height() - 1))

    assert dlg_rect.contains(save_tl) and dlg_rect.contains(save_br), (
        f"Save button out of bounds: {save_tl}..{save_br} not in {dlg_rect}"
    )
    assert dlg_rect.contains(cancel_tl) and dlg_rect.contains(cancel_br), (
        f"Cancel button out of bounds: {cancel_tl}..{cancel_br} not in {dlg_rect}"
    )

    save_rect = QRect(save_tl, dlg.btn_save.size())
    cancel_rect = QRect(cancel_tl, dlg.btn_cancel.size())
    assert not save_rect.intersects(cancel_rect), "Save and Cancel buttons overlap"


def test_ai_settings_default_size_and_scroll_configuration(qapp, tmp_path):
    creds = CredentialStore(base_dir=str(tmp_path), use_keyring=False)
    dlg = AISettingsDialog(preferences=AIPreferences(), credential_store=creds)
    try:
        dlg.show()
        qapp.processEvents()

        # Scroll areas wrap each tab cleanly without nested scroll areas
        assert isinstance(dlg.tabs.widget(0), QScrollArea)
        assert isinstance(dlg.tabs.widget(1), QScrollArea)
        assert dlg.intent_scroll.widgetResizable() is True
        assert dlg.img_scroll.widgetResizable() is True
        assert dlg.intent_scroll.horizontalScrollBarPolicy() == Qt.ScrollBarAsNeeded
        assert dlg.intent_scroll.verticalScrollBarPolicy() == Qt.ScrollBarAsNeeded
        assert dlg.intent_scroll.findChildren(QScrollArea) == []
        assert dlg.img_scroll.findChildren(QScrollArea) == []

        # Dialog fits within active screen available geometry
        avail = dlg._available_screen_geometry()
        assert dlg.width() <= avail.width()
        assert dlg.height() <= avail.height()
        _assert_buttons_accessible(dlg, qapp)
    finally:
        dlg.close()
        qapp.processEvents()


def test_ai_settings_small_screen_clamping_and_offscreen_prevention(qapp, tmp_path):
    creds = CredentialStore(base_dir=str(tmp_path), use_keyring=False)
    dlg = AISettingsDialog(preferences=AIPreferences(), credential_store=creds)
    try:
        for small_avail in (
            QRect(0, 0, 1366, 720),
            QRect(0, 0, 1024, 560),
            QRect(0, 0, 800, 600),
            QRect(0, 0, 640, 480),
        ):
            dlg._apply_responsive_geometry(small_avail, force_resize=True)
            dlg.move(small_avail.right() + 100, small_avail.bottom() + 100)
            dlg.show()
            dlg._clamp_to_available_screen(small_avail)
            qapp.processEvents()

            assert dlg.width() <= small_avail.width()
            assert dlg.height() <= small_avail.height()
            assert dlg.x() >= small_avail.left()
            assert dlg.y() >= small_avail.top()
            assert dlg.x() + dlg.width() <= small_avail.right() + 1
            assert dlg.y() + dlg.height() <= small_avail.bottom() + 1
            _assert_buttons_accessible(dlg, qapp)
    finally:
        dlg.close()
        qapp.processEvents()


def test_ai_settings_resize_vertical_horizontal_and_scroll_to_bottom(qapp, tmp_path):
    creds = CredentialStore(base_dir=str(tmp_path), use_keyring=False)
    dlg = AISettingsDialog(preferences=AIPreferences(), credential_store=creds)
    try:
        dlg.show()
        qapp.processEvents()

        # Resize vertically down to a compact laptop/netbook height (360px)
        dlg.resize(520, 360)
        qapp.processEvents()
        _assert_buttons_accessible(dlg, qapp)

        vbar = dlg.intent_scroll.verticalScrollBar()
        assert vbar.maximum() > 0, "Vertical scrollbar must activate when viewport is shorter than form"

        # Scroll all the way to the bottom and confirm Save/Cancel never move out of view
        vbar.setValue(vbar.maximum())
        qapp.processEvents()
        _assert_buttons_accessible(dlg, qapp)

        # Last permission checkbox becomes reachable in viewport when scrolled to bottom
        bottom_cb_pos = dlg.cb_perm_upload_consent.mapTo(dlg.intent_scroll.viewport(), QPoint(0, 0))
        assert 0 <= bottom_cb_pos.y() < dlg.intent_scroll.viewport().height()

        # Switch to Tab 2 and scroll to bottom at compact height
        dlg.tabs.setCurrentIndex(1)
        qapp.processEvents()
        img_vbar = dlg.img_scroll.verticalScrollBar()
        img_vbar.setValue(img_vbar.maximum())
        qapp.processEvents()
        _assert_buttons_accessible(dlg, qapp)

        # Resize horizontally down to minimum width (380px) and back up (700px)
        dlg.tabs.setCurrentIndex(0)
        dlg.resize(dlg.minimumWidth(), 420)
        qapp.processEvents()
        _assert_buttons_accessible(dlg, qapp)

        dlg.resize(700, 620)
        qapp.processEvents()
        _assert_buttons_accessible(dlg, qapp)
    finally:
        dlg.close()
        qapp.processEvents()


def test_ai_settings_save_persist_and_reload(qapp, tmp_path):
    prefs_store = AIPreferencesStore(base_dir=str(tmp_path))
    img_store = ImageGenPreferencesStore(base_dir=str(tmp_path))
    creds = CredentialStore(base_dir=str(tmp_path), use_keyring=False)

    dlg = AISettingsDialog(
        preferences=prefs_store.load(),
        credential_store=creds,
        image_preferences=img_store.load(),
    )
    try:
        dlg.resize(500, 380)
        dlg.show()
        qapp.processEvents()

        # Scroll down, modify provider & API config, then click Save
        dlg.cb_enable_ai.setChecked(True)
        dlg.combo_mode.setCurrentIndex(dlg.combo_mode.findData("ai"))
        dlg.combo_provider.setCurrentIndex(dlg.combo_provider.findData("openrouter"))
        dlg.edit_endpoint.setText("https://openrouter.ai/api/v1/chat/completions")
        dlg.edit_model.setText("openai/gpt-4o-mini")
        dlg.edit_api_key.setText("sk-or-test-key-987654321")
        dlg.spin_timeout.setValue(45)
        dlg.cb_perm_destructive.setChecked(False)

        # Scroll to bottom before saving to verify Save button works regardless of scroll state
        vbar = dlg.intent_scroll.verticalScrollBar()
        vbar.setValue(vbar.maximum())
        qapp.processEvents()

        QTest.mouseClick(dlg.btn_save, Qt.LeftButton)
        qapp.processEvents()
        assert dlg.result() == dlg.DialogCode.Accepted

        new_prefs, new_key, cleared = dlg.get_result()
        assert new_key == "sk-or-test-key-987654321"
        assert cleared is False
        creds.set_api_key_for_provider(new_key, new_prefs.provider_type)
        prefs_store.save(new_prefs)
    finally:
        dlg.close()
        qapp.processEvents()

    # Re-open settings dialog from persisted stores and verify all fields match
    reloaded = AISettingsDialog(
        preferences=prefs_store.load(),
        credential_store=creds,
        image_preferences=img_store.load(),
    )
    try:
        reloaded.show()
        qapp.processEvents()
        assert reloaded.cb_enable_ai.isChecked() is True
        assert reloaded.combo_mode.currentData() == "ai"
        assert reloaded.combo_provider.currentData() == "openrouter"
        assert reloaded.edit_endpoint.text() == "https://openrouter.ai/api/v1/chat/completions"
        assert reloaded.edit_model.text() == "openai/gpt-4o-mini"
        assert reloaded.spin_timeout.value() == 45.0
        assert reloaded.cb_perm_destructive.isChecked() is False
        assert "sk-o...4321" in reloaded.edit_api_key.placeholderText()
        _assert_buttons_accessible(reloaded, qapp)
    finally:
        reloaded.close()
        qapp.processEvents()


def test_ai_settings_themes_and_rtl_ltr(qapp, tmp_path):
    tm = get_theme_manager()
    lm = get_localization_manager()
    orig_theme = tm.current_theme
    orig_locale = lm.current_locale

    creds = CredentialStore(base_dir=str(tmp_path), use_keyring=False)
    dlg = AISettingsDialog(preferences=AIPreferences(), credential_store=creds)
    try:
        dlg.resize(480, 380)
        dlg.show()
        qapp.processEvents()

        for theme_name in ("dark", "light"):
            tm.set_theme(theme_name)
            qapp.processEvents()
            _assert_buttons_accessible(dlg, qapp)
            pal = tm.get_palette(theme_name)
            assert pal["text_secondary"] in dlg.lbl_privacy.styleSheet()

        lm.set_locale("fa")
        dlg.retranslate_ui()
        qapp.processEvents()
        assert dlg.layoutDirection() == Qt.RightToLeft
        _assert_buttons_accessible(dlg, qapp)

        lm.set_locale("en")
        dlg.retranslate_ui()
        qapp.processEvents()
        assert dlg.layoutDirection() == Qt.LeftToRight
        _assert_buttons_accessible(dlg, qapp)
    finally:
        tm.set_theme(orig_theme)
        lm.set_locale(orig_locale)
        dlg.close()
        qapp.processEvents()
