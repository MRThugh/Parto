# parto/ui/main_window.py
"""
Parto v0.3.0 - Production Application Shell & Main Window
Coordinates document, canvas, tools, panels, menus, and file I/O.
Author: Ali Kamrani (MRThugh)
"""

from __future__ import annotations
import logging
import os
from enum import Enum
from typing import Any, Optional, List, Tuple, Callable
from PIL import Image
from PySide6.QtCore import Qt, QPoint
from PySide6.QtGui import QCloseEvent, QDragEnterEvent, QDropEvent
from shiboken6 import isValid as _qt_is_valid
from PySide6.QtWidgets import (
    QMainWindow,
    QWidget,
    QStackedWidget,
    QVBoxLayout,
    QFileDialog,
    QMessageBox,
    QApplication,
    QDockWidget,
    QTabWidget,
    QTabBar,
)

from ..editor.document import Document
from ..editor.canvas import Canvas
from ..editor.engine import EditorEngine
from ..tools.move import MoveTool
from ..tools.crop import CropTool
from ..brush import BrushTool, BrushPresetManager
from ..tools.eyedropper import EyedropperTool
from ..image.info import get_image_metadata
from ..themes.manager import get_theme_manager
from ..resources.icons import get_parto_icon
from ..shortcuts.manager import get_shortcut_manager
from ..workers.image_worker import AsyncOperationRunner
from ..localization import t

from .widgets.welcome import WelcomeScreen
from .widgets.crop_bar import CropBar
from .widgets.brush_bar import BrushBar
from .widgets.toast import Toast
from .panels.adjustments import AdjustmentDock
from .panels.layers_panel import LayersDock
from .panels.brush_panel import BrushDock, BrushPanel
from .panels.intent_chat import IntentChatDock
from .dock_animator import DockAnimator
from .animations import fade_in_widget
from .statusbar import EditorStatusBar
from .toolbar import EditorToolBar
from .menus import EditorMenuBar
from .dialogs.resize import ResizeDialog
from .dialogs.filter_gallery import FilterDialog
from .dialogs.image_info import ImageInfoDialog
from .dialogs.command_palette import CommandPalette
from .dialogs.shortcuts_dialog import ShortcutsDialog
from .dialogs.about import AboutDialog

logger = logging.getLogger(__name__)


class SaveResult(Enum):
    SUCCESS = "success"
    CANCELLED = "cancelled"
    FAILED = "failed"


class MainWindow(QMainWindow):
    """
    Primary desktop window for Parto v0.3.0 image editor.
    """

    def __init__(self):
        super().__init__()
        from ..localization import t
        self.setWindowTitle(t("app.window_title", default="Parto — Lightweight Image Editor"))
        self.resize(1280, 800)
        self.setMinimumSize(800, 500)
        self.setAcceptDrops(True)

        # Set Window Icon
        app_icon = get_parto_icon("logo", "#0284c7", size=64)
        self.setWindowIcon(app_icon)

        # Document Model & Processing Engine
        self.document = Document(parent=self)
        self.engine = EditorEngine(document=self.document)
        self.async_runner = AsyncOperationRunner(parent=self)
        self.preset_manager = BrushPresetManager()

        # Action Architecture 2.0 Subsystem
        from ..actions.registry import get_action_registry
        from ..actions.builtins import register_all_builtins
        from ..actions.context import get_context_manager
        from ..actions.manager import get_action_manager
        self.action_registry = get_action_registry()
        register_all_builtins(self.action_registry)
        get_context_manager().set_environment(self, self.document)
        self.action_manager = get_action_manager()

        # Interactive Tools
        self.tool_move = MoveTool()
        self.tool_crop = CropTool()
        self.tool_brush = BrushTool()
        self.tool_eyedropper = EyedropperTool()

        # UI Initialization
        self._init_central_area()
        self._init_docks()
        self._init_toolbar()
        self._init_statusbar()
        self._init_menus()

        # Toast notification
        self.toast = Toast(self)

        # Localization Subsystem Integration
        from ..localization import get_localization_manager, t
        self.localization_manager = get_localization_manager()
        self.localization_manager.locale_changed.connect(self._on_locale_changed)
        if self.localization_manager.is_rtl:
            self.setLayoutDirection(Qt.RightToLeft)

        # Connect Document & Canvas Signals
        self.document.document_changed.connect(self._on_document_changed)
        self.document.modified_changed.connect(self._update_window_title)
        self.document.history.history_changed.connect(self._update_history_actions)
        self.canvas.zoom_changed.connect(self.statusbar.set_zoom)
        self.canvas.pixel_inspected.connect(self._on_pixel_inspected)

        # Apply active theme
        get_theme_manager().apply_to_application()
        self._update_window_title()
        self._update_history_actions()

    def _init_central_area(self):
        """Construct central stack hosting Welcome Screen and Editor Canvas."""
        self.central_container = QWidget(self)
        self.central_layout = QVBoxLayout(self.central_container)
        self.central_layout.setContentsMargins(0, 0, 0, 0)
        self.central_layout.setSpacing(0)

        # Crop Bar (Hidden by default until Crop tool is active)
        self.crop_bar = CropBar(self)
        self.crop_bar.hide()
        self.crop_bar.aspect_ratio_changed.connect(lambda r: self.tool_crop.set_aspect_ratio(r, self.canvas))
        self.crop_bar.apply_clicked.connect(self.apply_crop)
        self.crop_bar.cancel_clicked.connect(self.cancel_crop)
        self.central_layout.addWidget(self.crop_bar)

        # Brush Bar (Hidden by default until Brush tool is active)
        self.brush_bar = BrushBar(self)
        self.brush_bar.hide()
        self.brush_bar.bind_settings(self.tool_brush.settings)
        self.brush_bar.size_changed.connect(self.tool_brush.set_size)
        self.brush_bar.opacity_changed.connect(self.tool_brush.set_opacity)
        self.brush_bar.hardness_changed.connect(self.tool_brush.set_hardness)
        self.brush_bar.color_changed.connect(self.set_brush_color)
        self.brush_bar.colors_changed.connect(self._on_brush_colors_changed)
        self.central_layout.addWidget(self.brush_bar)

        # Stack: 0 -> Welcome Screen, 1 -> Canvas
        self.stack = QStackedWidget(self)

        self.welcome_screen = WelcomeScreen(self)
        self.welcome_screen.open_requested.connect(self.action_open_image)
        self.welcome_screen.new_requested.connect(self.action_new_canvas)
        self.welcome_screen.file_dropped.connect(self.open_image_file)
        self.stack.addWidget(self.welcome_screen)

        self.canvas = Canvas(self.document, parent=self)
        self.stack.addWidget(self.canvas)

        self.central_layout.addWidget(self.stack)
        self.setCentralWidget(self.central_container)

    def _init_docks(self):
        """Create side panels for Adjustments, Layers, Brush Studio, and Intent Assistant."""
        self.setDockOptions(
            QMainWindow.AnimatedDocks
            | QMainWindow.AllowTabbedDocks
            | QMainWindow.AllowNestedDocks
        )
        self.setTabPosition(Qt.LeftDockWidgetArea | Qt.RightDockWidgetArea, QTabWidget.North)
        self.setTabShape(QTabWidget.Rounded)

        # Layers Dock (Right)
        self.layers_dock = LayersDock(self.document, self)
        self.layers_dock.setMinimumWidth(240)
        self.layers_dock.setAllowedAreas(Qt.LeftDockWidgetArea | Qt.RightDockWidgetArea)
        self.addDockWidget(Qt.RightDockWidgetArea, self.layers_dock)

        # Adjustments Dock (Right, tabified with Layers)
        self.adjustments_dock = AdjustmentDock(self)
        self.adjustments_dock.setMinimumWidth(240)
        self.adjustments_dock.setAllowedAreas(Qt.LeftDockWidgetArea | Qt.RightDockWidgetArea)
        self.adjustments_dock.adjustments_applied.connect(self._on_apply_adjustments)
        self.adjustments_dock.preview_requested.connect(self._on_preview_adjustments)
        self.adjustments_dock.reset_preview_requested.connect(self._on_reset_preview_adjustments)
        self.addDockWidget(Qt.RightDockWidgetArea, self.adjustments_dock)

        self.tabifyDockWidget(self.layers_dock, self.adjustments_dock)
        self.layers_dock.hide()
        self.adjustments_dock.hide()

        # Brush Dock (Right, tabified with Layers and Adjustments)
        self.brush_dock = BrushDock(self.tool_brush.settings, self.preset_manager, self)
        self.brush_dock.setMinimumWidth(240)
        self.brush_dock.setAllowedAreas(Qt.LeftDockWidgetArea | Qt.RightDockWidgetArea)
        self.addDockWidget(Qt.RightDockWidgetArea, self.brush_dock)
        self.tabifyDockWidget(self.adjustments_dock, self.brush_dock)
        self.brush_dock.hide()

        # Intent Chat Dock (Right, tabified with other studio panels)
        self.intent_dock = IntentChatDock(self.document, main_window=self, parent=self)
        self.intent_dock.setMinimumWidth(260)
        self.intent_dock.setAllowedAreas(Qt.LeftDockWidgetArea | Qt.RightDockWidgetArea)
        self.addDockWidget(Qt.RightDockWidgetArea, self.intent_dock)
        self.tabifyDockWidget(self.brush_dock, self.intent_dock)
        self.intent_dock.hide()

        # Smooth dock transitions
        self.layers_animator = DockAnimator(self, self.layers_dock, target_width=280, duration_ms=200)
        self.adjustments_animator = DockAnimator(self, self.adjustments_dock, target_width=280, duration_ms=200)
        self.brush_animator = DockAnimator(self, self.brush_dock, target_width=290, duration_ms=200)
        self.intent_animator = DockAnimator(self, self.intent_dock, target_width=320, duration_ms=200)

        for anim in (self.layers_animator, self.adjustments_animator, self.brush_animator, self.intent_animator):
            anim.animation_finished.connect(self._on_dock_visibility_or_anim)
        for dock in (self.layers_dock, self.adjustments_dock, self.brush_dock, self.intent_dock):
            dock.visibilityChanged.connect(self._on_dock_visibility_or_anim)

        self._configure_dock_tabbars()

    def _on_dock_visibility_or_anim(self, _v: bool = False):
        if _qt_is_valid(self):
            self._configure_dock_tabbars()

    def _configure_dock_tabbars(self):
        """Ensure QMainWindow dock tab bars elide cleanly and never clip or overflow."""
        if not _qt_is_valid(self):
            return
        for tb in self.findChildren(QTabBar):
            if tb.parent() is self:
                tb.setElideMode(Qt.ElideRight)
                tb.setUsesScrollButtons(True)
                tb.setExpanding(False)

    def toggle_layers_dock(self, animate: bool = True):
        self.layers_animator.toggle(animate=animate)

    def toggle_adjustments_dock(self, animate: bool = True):
        self.adjustments_animator.toggle(animate=animate)

    def toggle_intent_dock(self, animate: bool = True):
        self.intent_animator.toggle(animate=animate)

    def toggle_brush_dock(self, animate: bool = True):
        if not self.brush_dock.isVisible():
            self.action_tool_brush()
        else:
            self.brush_animator.hide_dock(animate=animate)

    def set_brush_dock_visible(self, visible: bool, animate: bool = True):
        if visible and not self.tb_tool_brush.isChecked():
            self.action_tool_brush()
        else:
            self.brush_animator.set_visible(visible, animate=animate)

    def set_layers_dock_visible(self, visible: bool, animate: bool = True):
        self.layers_animator.set_visible(visible, animate=animate)
        sm = get_shortcut_manager()
        defn = sm.get("view_layers")
        if defn and defn.action:
            defn.action.setChecked(visible)

    def set_adjustments_dock_visible(self, visible: bool, animate: bool = True):
        self.adjustments_animator.set_visible(visible, animate=animate)
        sm = get_shortcut_manager()
        defn = sm.get("view_adjustments")
        if defn and defn.action:
            defn.action.setChecked(visible)

    def set_intent_dock_visible(self, visible: bool, animate: bool = True):
        self.intent_animator.set_visible(visible, animate=animate)
        sm = get_shortcut_manager()
        defn = sm.get("view_intent_chat")
        if defn and defn.action:
            defn.action.setChecked(visible)

    def _init_toolbar(self):
        """Construct top toolbar with icons and quick actions."""
        self.toolbar = EditorToolBar(self)
        self.addToolBar(Qt.TopToolBarArea, self.toolbar)

        # File actions
        self.toolbar.act_new = self.toolbar.register_action("new", "New Canvas", "new")
        self.toolbar.act_open = self.toolbar.register_action("open", "Open Image", "open")
        self.toolbar.act_save = self.toolbar.register_action("save", "Save Image", "save")
        self.toolbar.addSeparator()

        # Undo / Redo
        self.toolbar.act_undo = self.toolbar.register_action("undo", "Undo", "undo")
        self.toolbar.act_redo = self.toolbar.register_action("redo", "Redo", "redo")
        self.toolbar.addSeparator()

        # Tools (checkable)
        self.toolbar.act_tool_move = self.toolbar.register_action("tool_move", "Move Tool (V)", "tool_move", checkable=True, is_tool=True)
        self.toolbar.act_tool_crop = self.toolbar.register_action("tool_crop", "Crop Tool (C)", "tool_crop", checkable=True, is_tool=True)
        self.toolbar.act_tool_brush = self.toolbar.register_action("tool_brush", "Brush Tool (B)", "tool_brush", checkable=True, is_tool=True)
        self.toolbar.act_tool_eyedropper = self.toolbar.register_action("tool_eyedropper", "Eyedropper Tool (I)", "tool_eyedropper", checkable=True, is_tool=True)
        self.toolbar.act_tool_move.setChecked(True)
        self.toolbar.addSeparator()

        # Zoom
        self.toolbar.act_zoom_in = self.toolbar.register_action("zoom_in", "Zoom In", "zoom_in")
        self.toolbar.act_zoom_out = self.toolbar.register_action("zoom_out", "Zoom Out", "zoom_out")
        self.toolbar.act_zoom_fit = self.toolbar.register_action("zoom_fit", "Fit on Screen", "zoom_fit")
        self.toolbar.act_zoom_actual = self.toolbar.register_action("zoom_actual", "Actual Pixels", "zoom_actual")
        self.toolbar.addSeparator()

        # Transforms
        self.toolbar.act_rotate_left = self.toolbar.register_action("rot_left", "Rotate 90° CCW", "rot_left")
        self.toolbar.act_rotate_right = self.toolbar.register_action("rot_right", "Rotate 90° CW", "rot_right")
        self.toolbar.act_flip_h = self.toolbar.register_action("flip_h", "Flip Horizontal", "flip_h")
        self.toolbar.act_flip_v = self.toolbar.register_action("flip_v", "Flip Vertical", "flip_v")
        self.toolbar.addSeparator()

        # Docks
        self.toolbar.act_layers_panel = self.toolbar.register_action("layers", "Layers Panel (F7)", "layers")
        self.toolbar.act_adjustments_panel = self.toolbar.register_action("adjust", "Adjustments (F8)", "adjust")

        # Retain references for tests and tool switches
        self.tb_tool_move = self.toolbar.act_tool_move
        self.tb_tool_crop = self.toolbar.act_tool_crop
        self.tb_tool_brush = self.toolbar.act_tool_brush
        self.tb_tool_eyedropper = self.toolbar.act_tool_eyedropper
        self.tb_act_undo = self.toolbar.act_undo
        self.tb_act_redo = self.toolbar.act_redo

        # Wire Toolbar Triggers
        self.toolbar.act_tool_move.triggered.connect(self.action_tool_move)
        self.toolbar.act_tool_crop.triggered.connect(self.action_tool_crop)
        self.toolbar.act_tool_brush.triggered.connect(self.action_tool_brush)
        self.toolbar.act_tool_eyedropper.triggered.connect(self.action_tool_eyedropper)

        self.toolbar.act_new.triggered.connect(self.action_new_canvas)
        self.toolbar.act_open.triggered.connect(self.action_open_image)
        self.toolbar.act_save.triggered.connect(self.action_save_image)
        self.toolbar.act_undo.triggered.connect(self.action_undo)
        self.toolbar.act_redo.triggered.connect(self.action_redo)

        self.toolbar.act_zoom_in.triggered.connect(self.canvas.zoom_in)
        self.toolbar.act_zoom_out.triggered.connect(self.canvas.zoom_out)
        self.toolbar.act_zoom_fit.triggered.connect(self.canvas.zoom_fit)
        self.toolbar.act_zoom_actual.triggered.connect(self.canvas.zoom_actual)

        self.toolbar.act_rotate_left.triggered.connect(lambda: self.document.rotate_document(clockwise=False))
        self.toolbar.act_rotate_right.triggered.connect(lambda: self.document.rotate_document(clockwise=True))
        self.toolbar.act_flip_h.triggered.connect(self.document.flip_horizontal_document)
        self.toolbar.act_flip_v.triggered.connect(self.document.flip_vertical_document)

        self.toolbar.act_layers_panel.triggered.connect(self.toggle_layers_dock)
        self.toolbar.act_adjustments_panel.triggered.connect(self.toggle_adjustments_dock)

    def _init_statusbar(self):
        """Construct bottom statusbar showing coordinates, RGB, and zoom."""
        self.statusbar = EditorStatusBar(self)
        self.setStatusBar(self.statusbar)

    def _init_menus(self):
        """Build native-style menu bar with all operations and keyboard shortcuts."""
        EditorMenuBar.setup_menus(self.menuBar(), self)

    def _on_document_changed(self):
        if self.document.has_image:
            self.stack.setCurrentIndex(1)
            meta = get_image_metadata(self.document.get_composite(), self.document.filepath)
            self.statusbar.set_image_info(
                self.document.width,
                self.document.height,
                meta.get("aspect_ratio", "N/A"),
                meta.get("megapixels", "N/A"),
            )
        else:
            self.stack.setCurrentIndex(0)
            self.statusbar.set_image_info(0, 0, "", "")

        self._update_window_title()
        if hasattr(self, "action_manager"):
            self.action_manager.update_states()

    def _update_window_title(self, *_: Any):
        from ..localization import t
        fp = self.document.filepath
        fname = os.path.basename(fp) if fp else ("Untitled" if self.document.has_image else "")
        mod_mark = " *" if self.document.is_modified else ""

        if fname:
            self.setWindowTitle(t("app.window_title_with_file", filename=f"{fname}{mod_mark}", default=f"Parto — {fname}{mod_mark}"))
        else:
            self.setWindowTitle(t("app.window_title", default="Parto — Lightweight Image Editor"))

    def _on_locale_changed(self, locale_id: str):
        """
        Handle dynamic runtime language switch:
        - Update application and window layout directions (LTR <-> RTL)
        - Refresh window title and all UI component texts with subscriber isolation
        - Preserves all document, canvas, layers, history, tool, and theme state
        """
        from ..localization import t
        is_rtl = self.localization_manager.is_rtl
        target_dir = Qt.RightToLeft if is_rtl else Qt.LeftToRight
        try:
            self.setLayoutDirection(target_dir)
        except Exception as e:
            logger.error(f"Error updating window layout direction: {e}")

        try:
            self._update_window_title()
        except Exception as e:
            logger.error(f"Error updating window title: {e}")

        components = [
            ("toolbar", getattr(self, "toolbar", None)),
            ("statusbar", getattr(self, "statusbar", None)),
            ("welcome_screen", getattr(self, "welcome_screen", None)),
            ("crop_bar", getattr(self, "crop_bar", None)),
            ("brush_bar", getattr(self, "brush_bar", None)),
            ("layers_dock", getattr(self, "layers_dock", None)),
            ("adjustments_dock", getattr(self, "adjustments_dock", None)),
            ("brush_dock", getattr(self, "brush_dock", None)),
            ("intent_dock", getattr(self, "intent_dock", None)),
            ("shortcuts_dialog", getattr(self, "_current_shortcuts_dialog", None)),
            ("about_dialog", getattr(self, "_current_about_dialog", None)),
            ("info_dialog", getattr(self, "_current_info_dialog", None)),
            ("filter_dialog", getattr(self, "_current_filter_dialog", None)),
            ("resize_dialog", getattr(self, "_current_resize_dialog", None)),
            ("command_palette", getattr(self, "_current_command_palette", None)),
        ]

        refresh_errors = []
        for name, comp in components:
            if comp is not None and hasattr(comp, "retranslate_ui"):
                try:
                    comp.retranslate_ui()
                except Exception as ce:
                    logger.error(f"Error refreshing UI component '{name}': {ce}")
                    refresh_errors.append((name, str(ce)))

        try:
            EditorMenuBar.retranslate_menus(self.menuBar(), self)
        except Exception as me:
            logger.error(f"Error refreshing menu bar: {me}")
            refresh_errors.append(("menu_bar", str(me)))

        self._configure_dock_tabbars()

        if refresh_errors and hasattr(self.localization_manager, "_record_diagnostic"):
            self.localization_manager._record_diagnostic(
                "warning",
                f"Incomplete UI refresh during locale switch to '{locale_id}': {refresh_errors}",
                locale_id=locale_id,
            )

        lang_name = self.localization_manager.current_metadata.native_name
        if hasattr(self, "toast"):
            try:
                if not getattr(self.localization_manager, "last_persistence_succeeded", True):
                    self.toast.show_message(
                        t("toast.language_switched_not_saved",
                          language=lang_name,
                          default=f"Language changed to {lang_name} (settings not saved)")
                    )
                else:
                    self.toast.show_message(
                        t("toast.language_switched",
                          language=lang_name,
                          default=f"Language changed to {lang_name}")
                    )
            except Exception as te:
                logger.error(f"Error displaying language switch toast: {te}")

    def _update_history_actions(self):
        can_u = self.document.history.can_undo
        can_r = self.document.history.can_redo

        if hasattr(self, "act_undo"):
            self.act_undo.setEnabled(can_u)
            self.act_undo.setText(self.document.history.undo_description() if can_u else t("action.edit.undo", default="Undo"))
        if hasattr(self, "act_redo"):
            self.act_redo.setEnabled(can_r)
            self.act_redo.setText(self.document.history.redo_description() if can_r else t("action.edit.redo", default="Redo"))

        if hasattr(self, "tb_act_undo"):
            self.tb_act_undo.setEnabled(can_u)
            self.tb_act_undo.setToolTip(self.document.history.undo_description() if can_u else t("action.edit.undo_desc", default="Undo last action"))
        if hasattr(self, "tb_act_redo"):
            self.tb_act_redo.setEnabled(can_r)
            self.tb_act_redo.setToolTip(self.document.history.redo_description() if can_r else t("action.edit.redo_desc", default="Redo previously undone action"))

        if hasattr(self, "action_manager"):
            self.action_manager.update_states()

    def _on_pixel_inspected(self, x: int, y: int, r: int, g: int, b: int, a: int):
        self.statusbar.set_coordinates(x, y)
        self.statusbar.set_pixel_color(r, g, b, a)

    # --- Unsaved Changes Safety & File Operations ---

    def maybe_save_unsaved_changes(self) -> bool:
        """
        Safely prompts user about unsaved changes before New, Open, Close, or Exit.
        Returns True if operation may proceed (changes saved or discarded, or no changes).
        Returns False if operation should abort (user cancelled or save failed).
        """
        if not self.document.is_modified:
            return True

        fname = os.path.basename(self.document.filepath) if self.document.filepath else "Untitled"
        ans = QMessageBox.question(
            self,
            t("dialog.unsaved.title", default="Unsaved Changes"),
            t("dialog.unsaved.message", filename=fname, default=f'Save changes to "{fname}" before closing?'),
            QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel,
            QMessageBox.Save,
        )
        if ans == QMessageBox.Save:
            result = self.action_save_image()
            return result == SaveResult.SUCCESS
        elif ans == QMessageBox.Discard:
            return True
        else:
            return False

    def action_new_canvas(self):
        if not self.maybe_save_unsaved_changes():
            return
        self.document.new_document(1920, 1080)
        self.canvas.zoom_fit()
        self.toast.show_message(
            t("toast.canvas_created", width=1920, height=1080, default="Created new 1920 × 1080 canvas")
        )

    def action_open_image(self):
        if not self.maybe_save_unsaved_changes():
            return
        file_filter = (
            "Supported Images (*.png *.jpg *.jpeg *.webp *.bmp *.tif *.tiff *.heic);;"
            "PNG Files (*.png);;"
            "JPEG Files (*.jpg *.jpeg);;"
            "WebP Files (*.webp);;"
            "All Files (*.*)"
        )
        path, _ = QFileDialog.getOpenFileName(
            self,
            t("dialog.open.title", default="Open Image — Parto"),
            "",
            file_filter,
        )
        if path:
            self.open_image_file(path, check_unsaved=False)

    def open_image_file(self, path: str, check_unsaved: bool = True):
        if check_unsaved and not self.maybe_save_unsaved_changes():
            return
        if not os.path.exists(path):
            QMessageBox.warning(self, t("dialog.common.error", default="Error"), f"File not found: {path}")
            return

        success = self.document.load_file(path)
        if success:
            comp = self.document.get_composite()
            self.engine.set_original_image(comp)
            self.canvas.zoom_fit()
            self.toast.show_message(
                t("toast.opened", filename=os.path.basename(path), default=f"Opened {os.path.basename(path)}")
            )
        else:
            QMessageBox.critical(
                self,
                t("dialog.common.error", default="Error"),
                t("dialog.error.open_failed", path=path, default=f"Failed to open image: {path}")
            )

    def open_image_by_path(self, path: str):
        """Compatibility method for opening image by path."""
        self.open_image_file(path)

    @property
    def theme_mode(self) -> str:
        """Compatibility property returning 'dark' or 'light'."""
        tid = get_theme_manager().current_theme_id
        return "light" if "light" in tid else "dark"

    def toggle_theme(self):
        """Compatibility method to toggle between dark and light themes."""
        cur = self.theme_mode
        new_theme = "light" if cur == "dark" else "dark"
        get_theme_manager().set_theme(new_theme)

    def cancel_crop_mode(self):
        """Compatibility method to cancel crop mode."""
        self.cancel_crop()

    def action_save_image(self) -> SaveResult:
        if not self.document.filepath:
            return self.action_save_as()

        success, err = self.document.save_file()
        if success:
            saved_name = os.path.basename(self.document.filepath)
            self.toast.show_message(t("toast.saved", filename=saved_name, default=f"Saved {saved_name}"))
            return SaveResult.SUCCESS
        else:
            QMessageBox.critical(
                self,
                t("dialog.error.save_title", default="Save Error"),
                t("dialog.error.save_failed", error=str(err), default=f"Could not save file: {err}")
            )
            return SaveResult.FAILED

    def action_save_as(self) -> SaveResult:
        file_filter = (
            "PNG Image (*.png);;"
            "JPEG Image (*.jpg *.jpeg);;"
            "WebP Image (*.webp);;"
            "BMP Image (*.bmp);;"
            "TIFF Image (*.tiff)"
        )
        default_name = self.document.filepath or "Untitled.png"
        path, _ = QFileDialog.getSaveFileName(
            self,
            t("dialog.save_as.title", default="Save Image As — Parto"),
            default_name,
            file_filter,
        )
        if path:
            success, err = self.document.save_file(path)
            if success:
                saved_name = os.path.basename(path)
                self.toast.show_message(t("toast.saved", filename=saved_name, default=f"Saved {saved_name}"))
                return SaveResult.SUCCESS
            else:
                QMessageBox.critical(
                    self,
                    t("dialog.error.save_title", default="Save Error"),
                    t("dialog.error.save_failed", error=str(err), default=f"Could not save file: {err}")
                )
                return SaveResult.FAILED
        return SaveResult.CANCELLED

    def action_export_image(self):
        self.action_save_as()

    def action_show_info(self):
        if not self.document.has_image:
            QMessageBox.information(
                self,
                t("dialog.info.title", default="Properties"),
                t("dialog.info.no_image", default="No image is currently open.")
            )
            return

        meta = get_image_metadata(self.document.get_composite(), self.document.filepath)
        dlg = ImageInfoDialog(meta, self)
        self._current_info_dialog = dlg
        try:
            dlg.exec()
        finally:
            self._current_info_dialog = None

    # Edit & History Actions
    def action_undo(self):
        if self.document.history.undo():
            self.toast.show_message(t("toast.undone", default="Undone"))

    def action_redo(self):
        if self.document.history.redo():
            self.toast.show_message(t("toast.redone", default="Redone"))

    def action_resize_image(self):
        if not self.document.has_image:
            return

        dlg = ResizeDialog(self.document.width, self.document.height, self)
        self._current_resize_dialog = dlg
        try:
            if dlg.exec():
                nw, nh = dlg.get_dimensions()
                resample = dlg.get_resample_filter()
                self.document.resize_document(nw, nh, resample=resample)
                self.canvas.zoom_fit()
                self.toast.show_message(t("toast.image_resized", default=f"Resized image to {nw} × {nh} px"))
        finally:
            self._current_resize_dialog = None

    # Tool Switching
    def action_tool_move(self):
        self.crop_bar.hide()
        self.brush_bar.hide()
        if hasattr(self, "brush_animator"):
            self.brush_animator.set_visible(False, animate=False)
        elif hasattr(self, "brush_dock"):
            self.brush_dock.hide()
        if hasattr(self, "brush_menu"):
            self.brush_menu.menuAction().setVisible(False)
        self.canvas.set_tool(self.tool_move)
        self.tb_tool_move.setChecked(True)

    def action_tool_crop(self):
        if not self.document.has_image:
            return
        self.brush_bar.hide()
        if hasattr(self, "brush_animator"):
            self.brush_animator.set_visible(False, animate=False)
        elif hasattr(self, "brush_dock"):
            self.brush_dock.hide()
        if hasattr(self, "brush_menu"):
            self.brush_menu.menuAction().setVisible(False)
        self.crop_bar.show()
        fade_in_widget(self.crop_bar, duration_ms=130)
        self.crop_bar.set_dimension_text(f"{self.document.width} × {self.document.height} px")
        self.canvas.set_tool(self.tool_crop)
        self.tb_tool_crop.setChecked(True)
        self.toast.show_message(t("toast.crop_active", default="Crop Tool active — Drag handles, Enter to apply, Esc to cancel"))

    def apply_crop(self):
        if not self.document.has_image:
            return
        rect = self.tool_crop.get_crop_rect()
        self.action_tool_move()
        self.document.crop_document(rect)
        self.canvas.zoom_fit()
        self.toast.show_message(t("toast.canvas_cropped", default=f"Cropped to {self.document.width} × {self.document.height} px"))

    def cancel_crop(self):
        self.action_tool_move()
        self.toast.show_message(t("toast.crop_cancelled", default="Crop cancelled"))

    def action_tool_brush(self):
        self.crop_bar.hide()
        self.brush_bar.show()
        fade_in_widget(self.brush_bar, duration_ms=130)
        if hasattr(self, "brush_menu"):
            self.brush_menu.menuAction().setVisible(True)
        if hasattr(self, "brush_animator"):
            self.brush_animator.set_visible(True, animate=False)
        elif hasattr(self, "brush_dock"):
            self.brush_dock.show()
            self.brush_dock.raise_()
        self.brush_bar.set_size(self.tool_brush.size)
        self.brush_bar.set_opacity(self.tool_brush.opacity)
        self.brush_bar.set_hardness(self.tool_brush.hardness)
        self.brush_bar.set_colors(self.tool_brush.color, self.tool_brush.background_color)
        self.canvas.set_tool(self.tool_brush)
        self.tb_tool_brush.setChecked(True)
        self.toast.show_message(t("toast.brush_active", default="Brush Tool active — [ / ] resize, X swap, D reset"))

    def action_tool_eyedropper(self):
        self.crop_bar.hide()
        self.brush_bar.hide()
        if hasattr(self, "brush_animator"):
            self.brush_animator.set_visible(False, animate=False)
        elif hasattr(self, "brush_dock"):
            self.brush_dock.hide()
        if hasattr(self, "brush_menu"):
            self.brush_menu.menuAction().setVisible(False)
        self.canvas.set_tool(self.tool_eyedropper)
        self.tb_tool_eyedropper.setChecked(True)
        self.toast.show_message(t("toast.eyedropper_active", default="Eyedropper active — Click pixel to sample color"))

    def action_focus_brush_presets(self):
        """Focus presets in Brush Studio (Ctrl+Shift+B)."""
        if not self.tb_tool_brush.isChecked():
            self.action_tool_brush()
        elif hasattr(self, "set_brush_dock_visible") and not self.brush_dock.isVisible():
            self.set_brush_dock_visible(True, animate=True)
        if hasattr(self.brush_dock, "focus_search"):
            self.brush_dock.focus_search()

    def action_focus_brush_properties(self):
        """Focus tip properties in Brush Studio (Alt+B)."""
        if not self.tb_tool_brush.isChecked():
            self.action_tool_brush()
        elif hasattr(self, "set_brush_dock_visible") and not self.brush_dock.isVisible():
            self.set_brush_dock_visible(True, animate=True)
        if hasattr(self.brush_dock, "focus_properties"):
            self.brush_dock.focus_properties()

    def action_reset_brush(self):
        """Reset brush settings to defaults (Shift+F9)."""
        if hasattr(self.brush_dock, "reset_all_to_defaults"):
            self.brush_dock.reset_all_to_defaults()
        elif hasattr(self.tool_brush.settings, "reset_to_defaults"):
            self.tool_brush.settings.reset_to_defaults()
        self.toast.show_message(t("toast.brush_reset", default="Brush settings reset to defaults"))

    def action_cycle_brush_mode(self):
        """Toggle between Paint and Eraser mode (Shift+B)."""
        new_mode = not self.tool_brush.is_eraser
        self.tool_brush.is_eraser = new_mode
        if hasattr(self, "brush_bar"):
            self.brush_bar._on_settings_updated()
        mode_label = t("brush.mode.eraser", default="Eraser") if new_mode else t("brush.mode.paint", default="Paint")
        self.toast.show_message(t("toast.brush_mode", mode=mode_label, default=f"Brush Mode: {mode_label}"))

    def _on_brush_colors_changed(self, fg: Tuple[int, int, int, int], bg: Tuple[int, int, int, int]):
        self.tool_brush.color = fg
        self.tool_brush.background_color = bg

    def set_brush_color(self, rgba: Tuple[int, int, int, int]):
        self.tool_brush.set_color(rgba)
        if hasattr(self, "brush_bar"):
            self.brush_bar.set_colors(self.tool_brush.color, self.tool_brush.background_color)
        r, g, b, _ = rgba
        hex_val = f"#{r:02X}{g:02X}{b:02X}"
        self.toast.show_message(t("toast.brush_color", hex=hex_val, default=f"Brush color {hex_val}"))

    # Adjustments
    def _on_apply_adjustments(self, b: float, c: float, s: float, sh: float):
        self.document.apply_color_adjustments(b, c, s, sh)
        self.toast.show_message(t("toast.adjustments_applied", default="Color adjustments applied to active layer"))

    def _on_preview_adjustments(self, b: float, c: float, s: float, sh: float):
        if not self.document.has_image or not self.document.active_layer:
            return
        preview_comp = self.document.get_adjusted_preview(b, c, s, sh)
        if preview_comp:
            self.canvas.show_preview_image(preview_comp)

    def _on_reset_preview_adjustments(self):
        """Display actual unadjusted composite when comparing original or resetting."""
        self.canvas.update_composite_pixmap()

    # Filters
    def action_show_filter_gallery(self):
        if not self.document.has_image or not self.document.active_layer:
            return

        dlg = FilterDialog(self.document.active_layer.image, self)
        self._current_filter_dialog = dlg
        try:
            if dlg.exec():
                fname = dlg.get_filter_name()
                self.document.apply_filter(fname)
                self.toast.show_message(t("toast.applied_filter", filter=fname.title(), default=f"Applied {fname.title()} filter"))
        finally:
            self._current_filter_dialog = None

    # Command Palette & Cheat Sheet
    def action_show_command_palette(self):
        # Action-driven Command Palette with fallback to registered shortcuts
        actions = self.action_registry.get_all() if hasattr(self, "action_registry") else None
        dlg = CommandPalette(actions, self)
        self._current_command_palette = dlg
        try:
            dlg.exec()
        finally:
            self._current_command_palette = None

    def action_show_shortcuts(self):
        dlg = ShortcutsDialog(self)
        self._current_shortcuts_dialog = dlg
        try:
            dlg.exec()
        finally:
            self._current_shortcuts_dialog = None

    def action_show_about(self):
        dlg = AboutDialog(self)
        self._current_about_dialog = dlg
        try:
            dlg.exec()
        finally:
            self._current_about_dialog = None

    def action_toggle_fullscreen(self):
        if self.isFullScreen():
            self.showNormal()
        else:
            self.showFullScreen()

    def apply_remove_background(self, tolerance: int = 28, feather_radius: int = 2):
        if hasattr(self, "document") and self.document.has_image:
            self.document.remove_background(tolerance=tolerance, feather_radius=feather_radius)
            self.canvas.update_composite_pixmap()
            self.toast.show_message(t("toast.bg_removed", default="Background removed"))

    def remove_background(self, tolerance: int = 28, feather_radius: int = 2):
        self.apply_remove_background(tolerance=tolerance, feather_radius=feather_radius)

    # Drag & Drop Support
    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event: QDropEvent) -> None:
        urls = event.mimeData().urls()
        if urls and urls[0].isLocalFile():
            path = urls[0].toLocalFile()
            self.open_image_file(path)
            event.acceptProposedAction()

    # Window Closing Safeguard
    def closeEvent(self, event: QCloseEvent) -> None:
        if self.maybe_save_unsaved_changes():
            if hasattr(self, "intent_dock") and hasattr(self.intent_dock, "shutdown"):
                self.intent_dock.shutdown()
            if hasattr(self, "async_runner") and hasattr(self.async_runner, "shutdown"):
                self.async_runner.shutdown()
            toast = getattr(self, "toast", None)
            if toast is not None and _qt_is_valid(toast):
                for attr in ("timer", "anim"):
                    obj = getattr(toast, attr, None)
                    if obj is not None and _qt_is_valid(obj):
                        obj.stop()
            for anim_attr in ("layers_animator", "adjustments_animator", "brush_animator", "intent_animator"):
                animator = getattr(self, anim_attr, None)
                if animator is not None and _qt_is_valid(animator):
                    anim = getattr(animator, "anim", None)
                    if anim is not None and _qt_is_valid(anim):
                        anim.stop()
            try:
                from ..actions.context import get_context_manager
                ctx = get_context_manager()
                if ctx._active_window is self:
                    ctx.set_environment(None, None)
            except Exception:
                pass
            event.accept()
        else:
            event.ignore()
