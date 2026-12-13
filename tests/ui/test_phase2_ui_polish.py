# tests/ui/test_phase2_ui_polish.py
"""
Phase 2 UI Polish Regression & Visual Geometry Suite
Covers:
- HiDPI multi-scale vector iconography & active toolbar contrast recoloring
- Layers panel integrated transparent visibility button, centering, focus, & toggle
- Intent Assistant ModelIdentityChip, responsive truncation, tooltips, & composer
- Reusable animation helpers (reduced motion + mid-animation widget destruction safety)
- Persian (FA/RTL) & English (EN/LTR) typography sizing & 5-theme rendering audit
"""

from __future__ import annotations

import pytest
from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QIcon, QImage

from parto.brush.models.settings import BrushSettings
from parto.intent.security import (
    AIPreferences,
    AIPreferencesStore,
    CredentialStore,
    ImageGenPreferences,
    ImageGenPreferencesStore,
)
from parto.localization import get_localization_manager
from parto.resources.icons import _WARNED_MISSING_ICONS, get_parto_icon
from parto.themes.manager import get_theme_manager
from parto.ui.animations import (
    animate_expand_collapse,
    fade_in_widget,
    is_reduced_motion,
    set_reduced_motion,
    smooth_scroll_to_bottom,
)
from parto.ui.dialogs.about import AboutDialog
from parto.ui.dialogs.ai_settings import AISettingsDialog
from parto.ui.dialogs.filter_gallery import FilterDialog
from parto.ui.dialogs.image_info import ImageInfoDialog
from parto.ui.dialogs.resize import ResizeDialog
from parto.ui.dialogs.shortcuts_dialog import ShortcutsDialog
from parto.ui.main_window import MainWindow
from parto.ui.panels.brush.widgets.section import CollapsibleSection
from parto.ui.panels.intent_chat import IntentChatDock, format_compact_model_name


def _rects_overlap_x(w1, w2) -> bool:
    g1 = w1.geometry()
    g2 = w2.geometry()
    if g1.bottom() < g2.top() or g2.bottom() < g1.top():
        return False
    return g1.left() <= g2.right() and g2.left() <= g1.right()


def _image_has_variance(img: QImage) -> bool:
    if img.isNull() or img.width() < 4 or img.height() < 4:
        return False
    conv = img if img.format() == QImage.Format_ARGB32 else img.convertToFormat(QImage.Format_ARGB32)
    raw = bytes(conv.constBits())
    # Sample 4-byte ARGB pixels across rows/columns cleanly in C-speed slices
    step = max(4, (len(raw) // 600) & ~3)
    samples = {raw[i:i + 4] for i in range(0, len(raw) - 3, step)}
    return len(samples) >= 3


def test_hidpi_vector_icons_and_toolbar_checked_recoloring(qapp):
    """Verify multi-scale HiDPI icon generation, disabled state pixmaps, and checked tool contrast recoloring."""
    tm = get_theme_manager()
    orig_theme = tm.current_theme
    try:
        for icon_name in ("tool_move", "tool_crop", "tool_brush", "tool_eyedropper", "zoom_actual", "eye", "eye-off", "provider"):
            icon = get_parto_icon(icon_name, "#1e293b", 22)
            assert not icon.isNull()
            pix_1x = icon.pixmap(QSize(22, 22), 1.0)
            pix_2x = icon.pixmap(QSize(22, 22), 2.0)
            assert not pix_1x.isNull()
            assert pix_2x.size().width() >= 44
            assert pix_2x.size().height() >= 44
            disabled_pix = icon.pixmap(QSize(22, 22), QIcon.Mode.Disabled, QIcon.State.Off)
            assert not disabled_pix.isNull()

        tm.set_theme("light")
        win = MainWindow()
        try:
            win.show()
            qapp.processEvents()
            assert win.toolbar.ICON_LOGICAL_SIZE == 22

            unchecked_img = win.tb_tool_brush.icon().pixmap(QSize(22, 22)).toImage()
            win.action_tool_brush()
            qapp.processEvents()
            checked_img = win.tb_tool_brush.icon().pixmap(QSize(22, 22)).toImage()
            assert unchecked_img != checked_img

            # Switch theme while brush tool stays active and confirm icon updates dynamically
            # Nord uses dark primary_text (#2e3440) vs Light white (#ffffff), so checked icon recolors
            tm.set_theme("nord")
            qapp.processEvents()
            nord_checked_img = win.tb_tool_brush.icon().pixmap(QSize(22, 22)).toImage()
            assert nord_checked_img != checked_img
            assert len(_WARNED_MISSING_ICONS) == 0
        finally:
            win.document.set_modified(False)
            win.close()
            qapp.processEvents()
    finally:
        tm.set_theme(orig_theme)


def test_layers_visibility_button_transparent_centered_and_toggle(qapp):
    """Verify LayersDock visibility button is integrated seamlessly without gray box and toggles cleanly."""
    tm = get_theme_manager()
    orig_theme = tm.current_theme
    lm = get_localization_manager()
    orig_locale = lm.current_locale

    win = MainWindow()
    try:
        lm.set_locale("fa", persist=False)
        win.show()
        win.document.new_document(128, 128)
        win.document.add_layer("لایه متن و پس‌زمینه فارسی")
        win.set_layers_dock_visible(True, animate=False)
        win.layers_dock.resize(260, 420)
        qapp.processEvents()

        for theme_id in ("dark", "light", "graphite", "midnight", "nord"):
            tm.set_theme(theme_id)
            qapp.processEvents()

            item = win.layers_dock.layer_list.item(0)
            row = win.layers_dock.layer_list.itemWidget(item)
            assert row is not None
            assert row.objectName() == "LayerRowWidget"
            assert row.vis_btn.objectName() == "LayerVisButton"
            assert "background-color: transparent" in row.styleSheet()
            assert "LayerVisButton" in row.styleSheet()
            assert row.vis_btn.focusPolicy() == Qt.StrongFocus
            assert not row.vis_btn.icon().isNull()
            assert row.height() >= row.name_label.fontMetrics().height() + 8

            # Vertically centered inside row bounds
            center_diff = abs(row.vis_btn.geometry().center().y() - row.rect().center().y())
            assert center_diff <= 2

        # Clicking toggles layer visibility and updates icon
        item = win.layers_dock.layer_list.item(0)
        row = win.layers_dock.layer_list.itemWidget(item)
        before_pix = row.vis_btn.icon().pixmap(QSize(16, 16)).toImage()
        row.vis_btn.click()
        qapp.processEvents()
        row = win.layers_dock.layer_list.itemWidget(win.layers_dock.layer_list.item(0))
        after_pix = row.vis_btn.icon().pixmap(QSize(16, 16)).toImage()
        assert before_pix != after_pix
    finally:
        tm.set_theme(orig_theme)
        lm.set_locale(orig_locale, persist=False)
        win.document.set_modified(False)
        win.close()
        qapp.processEvents()


@pytest.mark.parametrize("locale", ["en", "fa"])
def test_intent_model_chip_responsive_across_widths_and_locales(qapp, tmp_path, locale):
    """Verify ModelIdentityChip compacts long model names cleanly without clipping or overlap across widths."""
    lm = get_localization_manager()
    orig_locale = lm.current_locale
    lm.set_locale(locale, persist=False)

    assert format_compact_model_name("accounts/fireworks/models/llama-v3p1-405b-instruct") == "llama-v3p1-405b-instruct"

    prefs_store = AIPreferencesStore(base_dir=str(tmp_path))
    img_store = ImageGenPreferencesStore(base_dir=str(tmp_path))
    prefs_store.save(
        AIPreferences(
            ai_enabled=True,
            mode="ai",
            provider_type="openrouter",
            endpoint_url="https://openrouter.ai/api/v1",
            model="accounts/fireworks/models/llama-v3p1-405b-instruct",
        )
    )
    img_store.save(
        ImageGenPreferences(
            enabled=True,
            provider_type="openai_images",
            endpoint_url="https://api.openai.com/v1",
            model="gpt-image-1",
        )
    )

    win = MainWindow()
    win.show()
    dock = IntentChatDock(
        win.document,
        main_window=win,
        prefs_store=prefs_store,
        img_prefs_store=img_store,
        credential_store=CredentialStore(base_dir=str(tmp_path), use_keyring=False),
    )
    try:
        dock.setFloating(True)
        dock.show()
        for dock_width in (250, 320, 460):
            dock.resize(dock_width, 640)
            qapp.processEvents()

            chip = dock.model_chip
            assert chip.isVisible()
            assert "llama-v3p1-405b-instruct" in chip.toolTip()
            assert "OpenRouter" in chip.toolTip()
            assert chip.toolTip() == dock.lbl_mode.toolTip()
            assert "accounts/fireworks/models/" not in dock.lbl_mode.text()

            row2_widgets = [dock.combo_domain, dock.model_chip, dock.btn_undo, dock.btn_redo, dock.btn_clear, dock.btn_help]
            for w in row2_widgets:
                assert w.isVisible()
                assert w.geometry().right() <= dock.widget().width()
            for i in range(len(row2_widgets) - 1):
                assert not _rects_overlap_x(row2_widgets[i], row2_widgets[i + 1])

            assert dock.composer_frame.isVisible()
            assert dock.input_edit.height() >= dock.input_edit.fontMetrics().lineSpacing() * 2
    finally:
        dock.shutdown()
        dock.close()
        win.close()
        lm.set_locale(orig_locale, persist=False)
        qapp.processEvents()


def test_animations_reduced_motion_and_destruction_safety(qapp, tmp_path):
    """Verify animations respect reduced motion, expand cleanly, and stay safe on mid-flight destruction."""
    orig_rm = is_reduced_motion()
    try:
        # 1. Reduced motion snaps cleanly
        set_reduced_motion(True)
        win = MainWindow()
        win.show()
        qapp.processEvents()
        win.set_layers_dock_visible(True, animate=True)
        qapp.processEvents()
        assert win.layers_dock.isVisible()
        assert not win.layers_animator.is_animating()

        sec = CollapsibleSection("Test Section", collapsed=True, parent=win)
        sec.show()
        sec.set_collapsed(False)
        qapp.processEvents()
        assert sec._clip_host.isVisible()
        assert sec._clip_host.maximumHeight() == 16777215

        # 2. Animated mode starts without exceptions and survives immediate deleteLater
        set_reduced_motion(False)
        dock = IntentChatDock(
            win.document,
            main_window=win,
            prefs_store=AIPreferencesStore(base_dir=str(tmp_path)),
            credential_store=CredentialStore(base_dir=str(tmp_path), use_keyring=False),
            parent=win,
        )
        dock.setFloating(True)
        dock.show()
        qapp.processEvents()
        bubble = dock._append_bubble("assistant", "Animating bubble safety check", animate=True)
        qapp.processEvents()
        assert fade_in_widget(bubble, duration_ms=140) is not None or bubble.isVisible()
        smooth_scroll_to_bottom(dock.scroll, duration_ms=120)
        animate_expand_collapse(dock.attach_bar, True, duration_ms=120)
        bubble.deleteLater()
        qapp.processEvents()

        dock.shutdown()
        dock.close()
        win.document.set_modified(False)
        win.close()
        qapp.processEvents()
    finally:
        set_reduced_motion(orig_rm)


def test_themes_rtl_typography_and_pixel_renders(qapp, tmp_path):
    """Verify zero Persian text clipping, live theme/RTL switching, and non-blank renders across all 5 themes and both locales."""
    tm = get_theme_manager()
    lm = get_localization_manager()
    orig_theme = tm.current_theme
    orig_locale = lm.current_locale

    win = MainWindow()
    try:
        win.resize(1120, 740)
        win.show()
        win.document.new_document(160, 120)
        win.set_layers_dock_visible(True, animate=False)
        win.set_intent_dock_visible(True, animate=False)
        win.action_tool_brush()
        qapp.processEvents()

        for locale in ("en", "fa"):
            lm.set_locale(locale, persist=False)
            expected_dir = Qt.RightToLeft if locale == "fa" else Qt.LeftToRight

            for theme_id in ("dark", "light", "graphite", "midnight", "nord"):
                tm.set_theme(theme_id)
                qapp.processEvents()

                assert win.layoutDirection() == expected_dir
                assert win.intent_dock.layoutDirection() == expected_dir
                assert win.layers_dock.layoutDirection() == expected_dir
                assert win.brush_dock.layoutDirection() == expected_dir
                assert win.statusbar.coord_label.layoutDirection() == Qt.LeftToRight
                assert win.statusbar.color_label.layoutDirection() == Qt.LeftToRight
                assert win.statusbar.zoom_label.layoutDirection() == Qt.LeftToRight
                assert "\u2066" in win.statusbar.dim_label.text()
                assert win.statusbar.dim_label.height() >= win.statusbar.dim_label.fontMetrics().height()
                assert win.brush_bar.spin_size.height() >= win.brush_bar.spin_size.fontMetrics().height()

                # Raise each tabified dock briefly and verify populated pixel renders
                for widget in (win.toolbar, win.layers_dock, win.brush_dock, win.intent_dock):
                    widget.raise_()
                    qapp.processEvents()
                    img = widget.grab().toImage()
                    assert _image_has_variance(img), f"Blank render for {widget.objectName()} in {theme_id}/{locale}"

            # Dialog checks in both EN and FA
            dlg = AISettingsDialog(
                preferences=AIPreferences(),
                credential_store=CredentialStore(base_dir=str(tmp_path), use_keyring=False),
                parent=win,
            )
            dlg.show()
            qapp.processEvents()
            assert dlg.layoutDirection() == expected_dir
            assert dlg.btn_save.height() >= dlg.btn_save.fontMetrics().height() + 4
            assert dlg.edit_endpoint.layoutDirection() == Qt.LeftToRight
            assert _image_has_variance(dlg.grab().toImage())
            dlg.close()

            rdlg = ResizeDialog(800, 600, win)
            rdlg.show()
            qapp.processEvents()
            assert rdlg.layoutDirection() == expected_dir
            assert rdlg.width_spin.layoutDirection() == Qt.LeftToRight
            assert rdlg.apply_btn.height() >= rdlg.apply_btn.fontMetrics().height() + 4
            rdlg.close()

            fdlg = FilterDialog(win.document.get_composite(), win)
            fdlg.show()
            qapp.processEvents()
            assert fdlg.layoutDirection() == expected_dir
            assert fdlg.apply_btn.height() >= fdlg.apply_btn.fontMetrics().height() + 4
            fdlg.close()

            sdlg = ShortcutsDialog(win)
            sdlg.show()
            qapp.processEvents()
            assert sdlg.layoutDirection() == expected_dir
            assert sdlg.btn_close.height() >= sdlg.btn_close.fontMetrics().height() + 4
            sdlg.close()

            idlg = ImageInfoDialog({"dimensions": "160 × 120"}, win)
            idlg.show()
            qapp.processEvents()
            assert idlg.layoutDirection() == expected_dir
            idlg.close()

            adlg = AboutDialog(win)
            adlg.show()
            qapp.processEvents()
            assert adlg.layoutDirection() == expected_dir
            adlg.close()
    finally:
        tm.set_theme(orig_theme)
        lm.set_locale(orig_locale, persist=False)
        win.document.set_modified(False)
        win.close()
        qapp.processEvents()
