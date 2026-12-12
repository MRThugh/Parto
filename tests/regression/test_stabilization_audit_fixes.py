# tests/regression/test_stabilization_audit_fixes.py
"""
Regression test suite covering all verified Phase 1 audit bug fixes.
Author: Ali Kamrani (علی کامرانی)
"""

import time
import numpy as np
from PIL import Image
from PySide6.QtCore import QPointF, Qt
from PySide6.QtWidgets import QDockWidget, QLabel

from parto.brush.engine.dab import DabGenerator
from parto.brush.engine.renderer import BrushRenderer
from parto.brush.models.settings import BrushSettings
from parto.brush.tools.brush_tool import BrushTool
from parto.commands.base import Command
from parto.commands.layers import (
    DuplicateLayerCommand,
    MergeDownCommand,
    RenameLayerCommand,
)
from parto.commands.transform import CropCommand, ResizeCommand, RotateCommand
from parto.editor.document import Document
from parto.editor.canvas import Canvas
from parto.history.manager import HistoryManager
from parto.image.filters import filter_grayscale, filter_invert, filter_sepia
from parto.themes.palettes import THEME_PALETTES, get_spinbox_arrow_icons
from parto.ui.dialogs.command_palette import CommandPalette
from parto.ui.dock_animator import DockAnimator
from parto.ui.main_window import MainWindow
from parto.ui.panels.layers_panel import LayersDock
from parto.ui.widgets.toast import Toast
from parto.workers.image_worker import AsyncOperationRunner


def test_aud001_main_window_locale_change_logger_and_dialog_tracking(qapp, monkeypatch):
    win = MainWindow()
    assert hasattr(win, "_on_locale_changed")

    # Force an error inside _update_window_title to verify logger.error does NOT raise NameError
    monkeypatch.setattr(
        win,
        "_update_window_title",
        lambda *_: (_ for _ in ()).throw(RuntimeError("simulated title error")),
    )
    win._on_locale_changed("fa")
    win._on_locale_changed("en")
    win.close()


def test_aud002_history_is_clean_no_collision_after_undo_and_push():
    hm = HistoryManager(max_history=20)

    class NoopCmd(Command):
        def __init__(self, name: str):
            super().__init__(name)

        def redo(self):
            pass

        def undo(self):
            pass

    c1 = NoopCmd("c1")
    hm.execute(c1)
    hm.set_clean()
    assert hm.is_clean is True

    # Undo c1 and execute a different command c2; must NOT falsely collide with clean revision 1
    assert hm.undo() is True
    assert hm.is_clean is False

    c2 = NoopCmd("c2")
    hm.execute(c2)
    assert hm.is_clean is False


def test_aud003_async_worker_no_signal_shadowing_and_clean_callbacks(qapp):
    runner = AsyncOperationRunner()
    results = []
    errors = []

    runner.run_task(
        lambda a, b: a + b,
        2,
        3,
        on_success=lambda res: results.append(res),
        on_error=lambda err: errors.append(err),
    )

    deadline = time.time() + 3.0
    while not results and time.time() < deadline:
        qapp.processEvents()
        time.sleep(0.01)

    assert results == [5]
    assert errors == []

    def boom():
        raise ValueError("worker failure")

    runner.run_task(
        boom,
        on_success=lambda res: results.append(res),
        on_error=lambda err: errors.append(err),
    )
    deadline = time.time() + 3.0
    while not errors and time.time() < deadline:
        qapp.processEvents()
        time.sleep(0.01)

    assert errors == ["worker failure"]
    runner.shutdown()


def test_aud004_brush_single_dot_no_double_stamp_and_continuous_no_vertex_overlap():
    renderer = BrushRenderer()
    settings = BrushSettings(
        size=10,
        opacity=0.5,
        flow=1.0,
        hardness=1.0,
        color=(255, 0, 0, 255),
    )

    # Zero-distance segment should stamp once (~127 alpha, NOT ~191 from double stamp)
    img_dot = Image.new("RGBA", (30, 30), (0, 0, 0, 0))
    stamped = renderer.render_segment(img_dot, settings, 15.0, 15.0, 15.0, 15.0)
    assert stamped is True
    center_alpha = img_dot.getpixel((15, 15))[3]
    assert 120 <= center_alpha <= 135

    # Continuous stroke with large spacing must not double-stamp start vertex (10, 25)
    doc = Document()
    doc.new_document(50, 50, fill_color=(0, 0, 0, 0))
    tool = BrushTool()
    tool.set_size(10)
    tool.set_opacity(0.5)
    tool.set_hardness(1.0)
    tool.set_spacing(2.0)
    tool.set_color((0, 255, 0, 255))

    tool.start_stroke(QPointF(10, 25), doc)
    tool.continue_stroke(QPointF(10, 25), doc)
    tool.continue_stroke(QPointF(30, 25), doc)
    tool.end_stroke(doc)

    # At start vertex (10, 25), alpha should correspond to single stamp (~127), not double-stamped (~191+)
    arr = np.array(doc.active_layer.image)
    assert 120 <= arr[25, 10, 3] <= 135


def test_aud005_canvas_selection_actions_and_undo_redo(qapp):
    doc = Document()
    doc.new_document(40, 40)
    canvas = Canvas(doc)

    assert canvas.selection_state is None
    assert canvas.select_all() is True
    assert canvas.selection_state == "all"

    assert canvas.invert_selection() is True
    assert canvas.selection_state is None

    assert canvas.select_all() is True
    assert canvas.deselect() is True
    assert canvas.selection_state is None

    assert doc.undo() is True
    assert canvas.selection_state == "all"
    assert doc.redo() is True
    assert canvas.selection_state is None


def test_aud006_spinbox_svg_assets_pregenerated_and_readonly_fallback(tmp_path, monkeypatch):
    import os
    import parto.themes.palettes as pal_mod

    for theme_key, pal in THEME_PALETTES.items():
        icons = get_spinbox_arrow_icons(theme_key, pal)
        assert len(icons) == 4
        for p in icons.values():
            assert os.path.exists(p), f"Missing SVG icon for theme {theme_key}: {p}"

    # Simulate read-only package asset directory fallback
    monkeypatch.setattr(pal_mod, "_ASSET_CACHE_DIR", "/nonexistent_readonly_dir_parto")
    fallback_icons = pal_mod.get_spinbox_arrow_icons("dark", THEME_PALETTES["dark"])
    for p in fallback_icons.values():
        assert os.path.exists(p)


def test_aud007_eraser_works_when_foreground_alpha_is_zero():
    gen = DabGenerator()
    settings = BrushSettings(
        size=10,
        opacity=1.0,
        flow=1.0,
        hardness=1.0,
        color=(0, 0, 0, 0),
        is_eraser=True,
    )
    dab = gen.generate_dab(settings)
    assert np.array(dab)[:, :, 3].max() == 255

    img = Image.new("RGBA", (30, 30), (255, 0, 0, 255))
    renderer = BrushRenderer(gen)
    assert renderer.render_segment(img, settings, 15.0, 15.0, 15.0, 15.0) is True
    assert img.getpixel((15, 15))[3] == 0


def test_aud008_toast_interrupting_fade_out_remains_visible(qapp):
    from PySide6.QtWidgets import QWidget

    host = QWidget()
    host.resize(400, 300)
    host.show()
    toast = Toast(host)

    toast.show_message("First", duration_ms=5000)
    toast._fade_out()
    # Interrupt fade-out immediately with a new message
    toast.show_message("Second", duration_ms=5000)

    # Advance events long enough for fade-in animation (220ms) to finish
    end = time.time() + 0.35
    while time.time() < end:
        qapp.processEvents()
        time.sleep(0.01)

    assert toast.isVisible() is True
    assert toast.label.text() == "Second"
    toast.timer.stop()
    toast.anim.stop()
    host.close()


def test_aud009_layers_panel_rounding_and_inplace_row_updates(qapp):
    doc = Document()
    doc.new_document(20, 20)
    dock = LayersDock(doc)

    # Verify IEEE float 0.29 * 100 -> 29 (not 28)
    doc.set_layer_opacity(0, 0.29)
    assert dock.opacity_slider.value() == 29
    assert dock.opacity_label.text() == "29%"

    # Verify list row widget object persists across in-place opacity update
    first_widget = dock.layer_list.itemWidget(dock.layer_list.item(0))
    doc.set_layer_opacity(0, 0.57)
    second_widget = dock.layer_list.itemWidget(dock.layer_list.item(0))
    assert first_widget is second_widget
    assert dock.opacity_slider.value() == 57


def test_aud010_filters_preserve_palette_transparency():
    pal_img = Image.new("P", (10, 10), 0)
    pal_img.putpalette([0, 0, 0, 200, 100, 50] + [0] * (256 - 2) * 3)
    pal_img.putpixel((5, 5), 1)
    pal_img.info["transparency"] = 0

    for fn in (filter_grayscale, filter_sepia, filter_invert):
        out = fn(pal_img)
        assert out.mode == "RGBA"
        assert out.getpixel((0, 0))[3] == 0
        assert out.getpixel((5, 5))[3] == 255


def test_aud011_command_preconditions_lazy_snapshots_and_invalid_crop():
    doc = Document()
    doc.new_document(40, 20)

    # RenameLayerCommand precondition & invalidation
    bad_rename = RenameLayerCommand(doc, doc.active_layer, doc.active_layer.name, "   ")
    assert bad_rename.can_execute() is False

    good_rename = RenameLayerCommand(doc, doc.active_layer, doc.active_layer.name, "Foreground")
    assert doc.history.execute(good_rename) is True
    assert doc.active_layer.name == "Foreground"

    # MergeDownCommand precondition on single layer
    merge_cmd = MergeDownCommand(doc, upper_index=0)
    assert merge_cmd.can_execute() is False

    # DuplicateLayerCommand precondition when layer absent
    orphan = doc.active_layer.duplicate()
    dup_cmd = DuplicateLayerCommand(doc, original_layer=orphan)
    assert dup_cmd.can_execute() is False

    # Lazy snapshot in deferred transform plan (Rotate -> Resize)
    doc.history.begin_transaction("Rotate + Resize")
    doc.history.execute(RotateCommand(doc, clockwise=True))
    # After rotate: 20x40
    resize_cmd = ResizeCommand(doc, 100, 100)
    doc.history.execute(resize_cmd)
    doc.history.commit_transaction()
    assert (doc.width, doc.height) == (100, 100)
    assert doc.undo() is True
    assert (doc.width, doc.height) == (40, 20)

    # Invalid/empty crop leaves is_clean intact
    doc.history.set_clean()
    doc.set_modified(False)
    invalid_crop = CropCommand(doc, (100, 100, 120, 120))
    assert invalid_crop.can_execute() is False
    doc.crop_document((100, 100, 120, 120))
    assert doc.is_modified is False
    assert doc.history.is_clean is True


def test_aud012_dock_animator_deleted_widget_safety(qapp):
    from PySide6.QtCore import QEvent
    from PySide6.QtWidgets import QMainWindow

    mw = QMainWindow()
    mw.show()
    dock = QDockWidget("Test", mw)
    dock.setWidget(QLabel("Content"))
    mw.addDockWidget(Qt.RightDockWidgetArea, dock)
    animator = DockAnimator(mw, dock, target_width=200, duration_ms=120)

    animator.set_visible(True, animate=True)
    dock.deleteLater()
    qapp.sendPostedEvents(dock, QEvent.DeferredDelete)
    deadline = time.time() + 0.5
    while animator.is_animating() and time.time() < deadline:
        qapp.processEvents()
        time.sleep(0.01)
    assert not animator.is_animating()
    mw.close()


def test_aud013_command_palette_filters_disabled_actions(qapp):
    from parto.actions.builtins import register_all_builtins
    from parto.actions.context import get_context_manager
    from parto.actions.registry import get_action_registry

    doc = Document()  # Empty document (has_image is False)
    reg = get_action_registry()
    reg.clear()
    register_all_builtins(reg)
    get_context_manager().set_environment(None, doc)

    palette = CommandPalette(reg.get_all())
    ids = {entry[0] for entry in palette._entries}
    assert "document.save" not in ids
    assert "layer.merge_down" not in ids
    assert "app.about" in ids
