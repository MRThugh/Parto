# tests/ui/test_ui_audit_regressions.py
"""
UI/UX Engineering Audit Regression Suite
Covers:
- Live 5-theme switching without restart (dark, light, graphite, midnight, nord)
- Zero missing icons across vector icon subsystem
- Brush Studio narrow-width & EN/FA (LTR/RTL) numeric control geometry
- Intent Assistant compact 2-row header, icon clarity, and responsive layout
- Layers panel elision, theme-reactive eye toggles, and action boundary states
- Status bar alignment & tabified dock stability
"""

from __future__ import annotations

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDockWidget, QTabBar

from parto.brush.models.settings import BrushSettings
from parto.intent.security import AIPreferencesStore, CredentialStore
from parto.localization import get_localization_manager
from parto.resources.icons import _WARNED_MISSING_ICONS
from parto.themes.manager import get_theme_manager
from parto.themes.palettes import THEME_PALETTES
from parto.ui.main_window import MainWindow
from parto.ui.panels.brush.dock import BrushStudioDock
from parto.ui.panels.intent_chat import IntentChatDock


def _rects_overlap_x(w1, w2) -> bool:
    """Check whether two sibling widgets sharing a horizontal band overlap horizontally."""
    g1 = w1.geometry()
    g2 = w2.geometry()
    if g1.bottom() < g2.top() or g2.bottom() < g1.top():
        return False
    return g1.left() <= g2.right() and g2.left() <= g1.right()


def test_all_five_themes_live_switch_and_icons(qapp, tmp_path):
    """Verify switching across all 5 themes updates palettes, icons, layers, and generates zero missing-icon warnings."""
    tm = get_theme_manager()
    orig_theme = tm.current_theme
    lm = get_localization_manager()
    orig_locale = lm.current_locale
    lm.set_locale("en")

    win = MainWindow()
    try:
        win.show()
        win.document.new_document(200, 150)
        win.document.add_layer("Layer Two")
        win.set_brush_dock_visible(True, animate=False)
        win.set_intent_dock_visible(True, animate=False)
        qapp.processEvents()

        # Verify semantic palette completeness first
        for theme_id in ("dark", "light", "graphite", "midnight", "nord"):
            pal = THEME_PALETTES[theme_id]
            assert "success" in pal
            assert "warning" in pal
            assert pal["text_muted"] != pal["border"]

            tm.set_theme(theme_id)
            qapp.processEvents()
            assert tm.current_theme == theme_id

            # Verify live icon presence across Header & Intent Dock
            assert not win.brush_dock.header.btn_reset.icon().isNull()
            assert not win.brush_dock.header.btn_save.icon().isNull()
            assert not win.brush_dock.header.btn_more.icon().isNull()
            assert not win.brush_dock.color_section.btn_swap.icon().isNull()
            assert not win.brush_dock.color_section.btn_reset.icon().isNull()

            for btn in (
                win.intent_dock.btn_new_session,
                win.intent_dock.btn_rename_session,
                win.intent_dock.btn_delete_session,
                win.intent_dock.btn_settings,
                win.intent_dock.btn_undo,
                win.intent_dock.btn_redo,
                win.intent_dock.btn_clear,
                win.intent_dock.btn_help,
                win.intent_dock.btn_attach,
                win.intent_dock.btn_send,
            ):
                assert not btn.icon().isNull(), f"Missing icon on {btn.objectName()} in theme {theme_id}"

            # Verify existing layer row eye icon refreshes dynamically without recreation
            assert win.layers_dock.layer_list.count() == 2
            item = win.layers_dock.layer_list.item(0)
            row_widget = win.layers_dock.layer_list.itemWidget(item)
            assert row_widget is not None
            assert not row_widget.vis_btn.icon().isNull()
            assert pal["text"] in row_widget.name_label.styleSheet()

        assert len(_WARNED_MISSING_ICONS) == 0, f"Unexpected missing icons: {_WARNED_MISSING_ICONS}"
    finally:
        tm.set_theme(orig_theme)
        lm.set_locale(orig_locale)
        win.document.set_modified(False)
        win.close()
        qapp.processEvents()


@pytest.mark.parametrize("locale", ["en", "fa"])
def test_brush_studio_narrow_width_no_numeric_clipping_ltr_and_rtl(qapp, locale):
    """Verify Brush Studio numeric controls fit cleanly at 240px width in both EN (LTR) and FA (RTL)."""
    lm = get_localization_manager()
    orig_locale = lm.current_locale
    lm.set_locale(locale)

    settings = BrushSettings()
    dock = BrushStudioDock(settings)
    try:
        dock.setLayoutDirection(Qt.RightToLeft if lm.is_rtl else Qt.LeftToRight)
        dock.resize(240, 720)
        dock.show()
        qapp.processEvents()

        # Expand dynamics and advanced so all slider rows have real geometry
        dock.dynamics_section.section.set_collapsed(False)
        dock.advanced_section.section.set_collapsed(False)
        qapp.processEvents()

        rows = [
            dock.properties_section.row_size,
            dock.properties_section.row_hardness,
            dock.properties_section.row_spacing,
            dock.properties_section.row_angle,
            dock.properties_section.row_roundness,
            dock.blend_section.row_opacity,
            dock.blend_section.row_flow,
            dock.advanced_section.row_smoothing,
            dock.advanced_section.row_scatter,
            dock.advanced_section.row_size_jitter,
            dock.advanced_section.row_angle_jitter,
        ]
        for row in rows:
            assert row.isVisible()
            assert row.slider.width() >= 80, f"Slider too narrow in {locale}: {row.label.text()} -> {row.slider.width()}"
            fm = row.spin.fontMetrics()
            max_text = f"{row.spin.maximum()}{row.spin.suffix()}"
            assert row.spin.width() >= fm.horizontalAdvance(max_text) + 28, (
                f"SpinBox clipped suffix in {locale}: {max_text} width={row.spin.width()}"
            )
            assert not _rects_overlap_x(row.slider, row.spin), f"Slider and spinbox overlap in {locale}"
            assert row.label.geometry().bottom() <= row.slider.geometry().top() + 2

        # RTL-aware collapsible section icon stays valid
        dock.properties_section.section.set_collapsed(True)
        qapp.processEvents()
        assert not dock.properties_section.section.btn_toggle.icon().isNull()

        # Color palette 5x2 grid fits inside dock width
        assert len(dock.color_section._palette_buttons) == 10
        for btn, _ in dock.color_section._palette_buttons:
            assert btn.mapTo(dock, btn.rect().bottomRight()).x() <= dock.width()
        assert dock.presets_section.grid.gridSize().width() >= 80
        assert dock.presets_section.grid.gridSize().height() >= 84
    finally:
        lm.set_locale(orig_locale)
        dock.close()
        qapp.processEvents()


def test_intent_chat_compact_header_bounds_and_icons(qapp, tmp_path):
    """Verify Intent Assistant 2-row header fits inside 260px dock width without clipping or sibling overlap."""
    lm = get_localization_manager()
    orig_locale = lm.current_locale
    lm.set_locale("en")

    win = MainWindow()
    dock = IntentChatDock(
        win.document,
        prefs_store=AIPreferencesStore(base_dir=str(tmp_path)),
        credential_store=CredentialStore(base_dir=str(tmp_path)),
    )
    try:
        dock.resize(260, 650)
        dock.show()
        qapp.processEvents()

        row1_widgets = [
            dock.combo_session,
            dock.btn_new_session,
            dock.btn_rename_session,
            dock.btn_delete_session,
            dock.btn_settings,
        ]
        row2_widgets = [
            dock.combo_domain,
            dock.btn_undo,
            dock.btn_redo,
            dock.btn_clear,
            dock.btn_help,
        ]
        for group in (row1_widgets, row2_widgets):
            for w in group:
                assert w.isVisible()
                assert w.geometry().right() <= dock.widget().width()
            for i in range(len(group) - 1):
                assert not _rects_overlap_x(group[i], group[i + 1])

        assert dock.btn_send.text() == "Send"
        assert not dock.btn_send.icon().isNull()
        assert not dock.btn_attach.icon().isNull()
    finally:
        lm.set_locale(orig_locale)
        dock.close()
        win.close()
        qapp.processEvents()


def test_layers_elision_boundary_states_and_statusbar_layout(qapp):
    """Verify LayersPanel elision, action boundary enabled states, and clean StatusBar geometry."""
    win = MainWindow()
    try:
        win.resize(900, 580)
        win.show()
        win.document.new_document(128, 128)
        long_name = "Very Long Descriptive Background Composition Layer Name 001"
        win.document.add_layer(long_name)
        win.layers_dock.resize(240, 400)
        qapp.processEvents()

        # Verify elision with tooltip preservation and non-overlapping opacity badge
        top_item = win.layers_dock.layer_list.item(0)
        top_row = win.layers_dock.layer_list.itemWidget(top_item)
        assert top_row is not None
        assert top_row.name_label.toolTip() == long_name
        assert top_row.name_label.text() != ""
        assert top_row.vis_btn.geometry().right() < top_row.name_label.geometry().left()

        # Top layer selected: cannot move up; can move down, merge down, and delete
        assert win.layers_dock.up_btn.isEnabled() is False
        assert win.layers_dock.down_btn.isEnabled() is True
        assert win.layers_dock.merge_btn.isEnabled() is True
        assert win.layers_dock.del_btn.isEnabled() is True

        # Select bottom layer: cannot move down or merge down
        win.document.set_active_layer_index(0)
        qapp.processEvents()
        assert win.layers_dock.up_btn.isEnabled() is True
        assert win.layers_dock.down_btn.isEnabled() is False
        assert win.layers_dock.merge_btn.isEnabled() is False

        # Status bar permanent widgets sit cleanly side-by-side without overlap
        sb = win.statusbar
        assert len(sb._separators) == 3
        sb_widgets = [sb.coord_label, sb.color_label, sb.dim_label, sb.zoom_label]
        for w in sb_widgets:
            assert w.isVisible()
            assert w.width() > 20
        assert sb.coord_label.mapTo(sb, sb.coord_label.rect().topRight()).x() < sb.zoom_label.mapTo(sb, sb.zoom_label.rect().topLeft()).x()
    finally:
        win.document.set_modified(False)
        win.close()
        qapp.processEvents()


def test_tabified_docking_and_tool_switching_stability(qapp):
    """Verify tabifying all right-side docks and switching brush->move tool keeps dock state synchronized."""
    win = MainWindow()
    try:
        win.resize(1200, 760)
        win.show()
        win.set_brush_dock_visible(True, animate=False)
        win.set_intent_dock_visible(True, animate=False)
        win.tabifyDockWidget(win.layers_dock, win.adjustments_dock)
        win.tabifyDockWidget(win.layers_dock, win.brush_dock)
        win.tabifyDockWidget(win.layers_dock, win.intent_dock)
        qapp.processEvents()
        win._configure_dock_tabbars()
        qapp.processEvents()

        tabbars = win.findChildren(QTabBar)
        assert any(tb.elideMode() == Qt.ElideRight for tb in tabbars)

        # Tool switch routes through BrushAnimator cleanly
        win.action_tool_brush()
        qapp.processEvents()
        assert win.brush_dock.isVisible() is True
        assert win.tb_tool_brush.isChecked() is True

        win.action_tool_move()
        qapp.processEvents()
        assert win.brush_dock.isVisible() is False
        assert win.tb_tool_brush.isChecked() is False
        assert win.tb_tool_move.isChecked() is True
    finally:
        win.document.set_modified(False)
        win.close()
        qapp.processEvents()
