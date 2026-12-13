# parto/ui/panels/brush/presets.py
"""
Parto Brush Studio — Presets Section
Provides category filtering, responsive search, visual grid of presets,
and preset management workflows.
Author & Maintainer: Ali Kamrani (علی کامرانی)
"""

from __future__ import annotations
import os
from typing import Optional, List, Tuple
from PySide6.QtCore import Qt, Signal, QSize
from PySide6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QGridLayout,
    QLineEdit,
    QComboBox,
    QPushButton,
    QMessageBox,
    QInputDialog,
    QFileDialog,
    QSizePolicy,
)
from parto.brush.models.settings import BrushSettings
from parto.brush.presets.preset_manager import BrushPresetManager
from parto.localization import t
from parto.themes.manager import get_theme_manager
from parto.resources.icons import get_parto_icon
from .widgets.preset_grid import PresetGridWidget
from .widgets.section import CollapsibleSection


CATEGORY_SPECS: List[Tuple[str, str, str]] = [
    ("All", "brush.presets.category_all", "All"),
    ("Basic", "brush.presets.category_basic", "Basic"),
    ("Pencil", "brush.presets.category_pencil", "Pencil"),
    ("Ink", "brush.presets.category_ink", "Ink"),
    ("Paint", "brush.presets.category_paint", "Paint"),
    ("Airbrush", "brush.presets.category_airbrush", "Airbrush"),
    ("Marker", "brush.presets.category_marker", "Marker"),
    ("Texture", "brush.presets.category_texture", "Texture"),
    ("Eraser", "brush.presets.category_eraser", "Eraser"),
    ("Custom", "brush.presets.category_custom", "Custom"),
    ("★ Favorites", "brush.presets.category_favorites", "★ Favorites"),
]

CATEGORIES: List[str] = [cat[0] for cat in CATEGORY_SPECS]


class BrushPresetsSection(QWidget):
    """
    Modular preset browser section featuring search, category filter, and visual preset grid.
    """

    preset_changed = Signal(str)

    def __init__(
        self,
        settings: BrushSettings,
        preset_manager: BrushPresetManager,
        parent: Optional[QWidget] = None,
    ):
        super().__init__(parent)
        self.settings = settings
        self.preset_manager = preset_manager

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)

        self.section = CollapsibleSection(t("brush.studio.presets_title", default="Brush Presets"), collapsed=False, parent=self)
        layout.addWidget(self.section)

        # Content of Section
        # Row 1: Search & Category Filter
        filter_row = QHBoxLayout()
        filter_row.setSpacing(6)

        self.search_edit = QLineEdit(self)
        self.search_edit.setPlaceholderText(t("brush.studio.search_placeholder", default="🔍 Search presets... (Ctrl+Shift+B)"))
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.setMinimumWidth(0)
        self.search_edit.setMinimumHeight(max(28, self.search_edit.fontMetrics().height() + 10))
        self.search_edit.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.search_edit.textChanged.connect(self._on_filter_changed)
        filter_row.addWidget(self.search_edit, stretch=3)

        self.category_combo = QComboBox(self)
        self.category_combo.setMinimumWidth(84)
        self.category_combo.setMinimumHeight(max(28, self.category_combo.fontMetrics().height() + 10))
        self.category_combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.category_combo.setMinimumContentsLength(7)
        self.category_combo.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        self._populate_categories()
        self.category_combo.currentIndexChanged.connect(self._on_filter_changed)
        filter_row.addWidget(self.category_combo, stretch=2)

        self.section.add_layout(filter_row)

        # Row 2: Visual Preset Grid
        self.grid = PresetGridWidget(self)
        self.grid.setMinimumHeight(196)
        self.grid.setFixedHeight(204)
        self.grid.preset_activated.connect(self._on_preset_activated)
        self.grid.preset_duplicate_requested.connect(self.duplicate_preset)
        self.grid.preset_delete_requested.connect(self.delete_preset)
        self.grid.preset_rename_requested.connect(self.rename_preset)
        self.grid.preset_favorite_toggled.connect(self.toggle_favorite)
        self.grid.preset_export_requested.connect(self.export_preset)
        self.grid.save_current_requested.connect(self.save_new_preset)
        self.section.add_widget(self.grid)

        # Row 3: Action Buttons (responsive 2-row grid so EN & FA labels never collide)
        btn_grid = QGridLayout()
        btn_grid.setContentsMargins(0, 0, 0, 0)
        btn_grid.setSpacing(6)

        self.btn_save = QPushButton(t("brush.presets.save_btn", default="+ Save Preset..."), self)
        self.btn_save.setToolTip(t("brush.presets.save_tip", default="Save current brush settings as a new custom preset"))
        self.btn_save.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.btn_save.setMinimumWidth(0)
        self.btn_save.setMinimumHeight(max(28, self.btn_save.fontMetrics().height() + 10))
        self.btn_save.setIconSize(QSize(13, 13))
        self.btn_save.clicked.connect(self.save_new_preset)
        btn_grid.addWidget(self.btn_save, 0, 0, 1, 2)

        self.btn_dup = QPushButton(t("brush.presets.duplicate_btn", default="Duplicate"), self)
        self.btn_dup.setToolTip(t("brush.presets.duplicate_tip", default="Duplicate selected preset (Ctrl+D)"))
        self.btn_dup.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.btn_dup.setMinimumWidth(0)
        self.btn_dup.setMinimumHeight(max(28, self.btn_dup.fontMetrics().height() + 10))
        self.btn_dup.setIconSize(QSize(13, 13))
        self.btn_dup.clicked.connect(self._on_duplicate_clicked)
        btn_grid.addWidget(self.btn_dup, 1, 0)

        self.btn_del = QPushButton(t("brush.presets.delete_btn", default="Delete"), self)
        self.btn_del.setToolTip(t("brush.presets.delete_tip", default="Delete selected user preset (Delete)"))
        self.btn_del.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.btn_del.setMinimumWidth(0)
        self.btn_del.setMinimumHeight(max(28, self.btn_del.fontMetrics().height() + 10))
        self.btn_del.setIconSize(QSize(13, 13))
        self.btn_del.clicked.connect(self._on_delete_clicked)
        btn_grid.addWidget(self.btn_del, 1, 1)

        self.section.content_layout.addLayout(btn_grid)
        self._apply_button_icons()
        get_theme_manager().theme_changed.connect(lambda _: self._apply_button_icons())
        self.refresh()

    def _apply_button_icons(self) -> None:
        pal = get_theme_manager().get_palette()
        text_col = pal.get("text", "#f4f4f5")
        danger_col = pal.get("danger", "#ef4444")
        self.btn_save.setIcon(get_parto_icon("add", text_col, size=13))
        self.btn_dup.setIcon(get_parto_icon("layer-duplicate", text_col, size=13))
        self.btn_del.setIcon(get_parto_icon("layer-delete", danger_col, size=13))

    def _populate_categories(self) -> None:
        current_data = self.category_combo.currentData() if self.category_combo.count() > 0 else "All"
        self.category_combo.blockSignals(True)
        self.category_combo.clear()
        for cat_id, key, def_txt in CATEGORY_SPECS:
            label = t(key, default=def_txt)
            self.category_combo.addItem(label, cat_id)
        matched = False
        for idx in range(self.category_combo.count()):
            if self.category_combo.itemData(idx) == current_data:
                self.category_combo.setCurrentIndex(idx)
                matched = True
                break
        if not matched and self.category_combo.count() > 0:
            self.category_combo.setCurrentIndex(0)
        self.category_combo.blockSignals(False)

    def focus_search(self) -> None:
        """Focus the search input for rapid keyboard search."""
        self.section.set_collapsed(False)
        self.search_edit.setFocus()
        self.search_edit.selectAll()

    def focus_grid(self) -> None:
        """Focus the preset grid for keyboard arrow navigation."""
        self.section.set_collapsed(False)
        self.grid.setFocus()

    def refresh(self) -> None:
        """Refresh presets in the grid according to search and category filters."""
        all_presets = self.preset_manager.get_all_presets()
        active_name = self.preset_manager.active_preset_name
        self.grid.set_presets(all_presets, active_name=active_name)
        self.apply_filter()

    def apply_filter(self) -> None:
        """Apply query and category filters to the grid in-place."""
        query = self.search_edit.text()
        cat = self.category_combo.currentData()
        if cat is None:
            cat = self.category_combo.currentText()
        self.grid.filter_items(query=query, category=str(cat))
        self._update_btn_states()

    def _on_filter_changed(self, *_) -> None:
        self.apply_filter()

    def _on_preset_activated(self, name: str) -> None:
        success = self.preset_manager.apply_preset(name, self.settings)
        if success:
            self._update_btn_states()
            self.preset_changed.emit(name)

    def _update_btn_states(self) -> None:
        item = self.grid.currentItem()
        name = str(item.data(Qt.UserRole)) if item else ""
        preset = self.preset_manager.get_preset(name) if name else None

        has_user_preset = bool(preset and not preset.is_builtin)
        self.btn_del.setEnabled(has_user_preset)
        self.btn_dup.setEnabled(bool(preset))

    def _on_duplicate_clicked(self) -> None:
        item = self.grid.currentItem()
        if item:
            name = str(item.data(Qt.UserRole))
            self.duplicate_preset(name)

    def _on_delete_clicked(self) -> None:
        item = self.grid.currentItem()
        if item:
            name = str(item.data(Qt.UserRole))
            self.delete_preset(name)

    def duplicate_preset(self, name: str) -> None:
        dup = self.preset_manager.duplicate_user_preset(name)
        if dup:
            self.refresh()
            self.preset_changed.emit(dup.name)

    def delete_preset(self, name: str) -> None:
        preset = self.preset_manager.get_preset(name)
        if not preset or preset.is_builtin:
            return

        confirm = QMessageBox.question(
            self,
            t("brush.presets.delete_title", default="Delete Preset"),
            t("brush.presets.delete_confirm", name=name, default=f"Are you sure you want to delete preset '{name}'?"),
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if confirm == QMessageBox.Yes:
            self.preset_manager.delete_user_preset(name)
            self.refresh()
            if self.preset_manager.active_preset_name:
                self.preset_changed.emit(self.preset_manager.active_preset_name)

    def rename_preset(self, old_name: str) -> None:
        preset = self.preset_manager.get_preset(old_name)
        if not preset or preset.is_builtin:
            return

        new_name, ok = QInputDialog.getText(
            self,
            t("brush.presets.rename_title", default="Rename Preset"),
            t("brush.presets.rename_label", default="New Preset Name:"),
            text=old_name,
        )
        if ok and new_name.strip() and new_name.strip() != old_name:
            if self.preset_manager.rename_user_preset(old_name, new_name.strip()):
                self.refresh()
                self.preset_changed.emit(new_name.strip())

    def toggle_favorite(self, name: str) -> None:
        self.preset_manager.toggle_favorite(name)
        self.refresh()

    def save_new_preset(self) -> None:
        default_name = f"Custom {len(self.preset_manager.get_user_presets()) + 1}"
        name, ok = QInputDialog.getText(
            self,
            t("brush.presets.save_title", default="Save Brush Preset"),
            t("brush.presets.save_label", default="Preset Name:"),
            text=default_name,
        )
        if ok and name.strip():
            preset = self.preset_manager.create_user_preset(
                name.strip(),
                self.settings,
                description=f"User preset ({self.settings.size}px)",
                category="Custom",
            )
            self.refresh()
            self.preset_changed.emit(preset.name)

    def export_preset(self, name: str) -> None:
        preset = self.preset_manager.get_preset(name)
        if not preset:
            return

        clean_file_name = "".join(c for c in preset.name if c.isalnum() or c in (" ", "_", "-")).rstrip()
        path, _ = QFileDialog.getSaveFileName(
            self,
            t("brush.presets.export_title", default="Export Brush Preset"),
            f"{clean_file_name}.json",
            "Parto Brush Presets (*.json)",
        )
        if path:
            self.preset_manager.export_preset(name, path)

    def import_preset_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            t("brush.presets.import_title", default="Import Brush Preset"),
            "",
            "Parto Brush Presets (*.json);;All Files (*.*)",
        )
        if path and os.path.exists(path):
            imported = self.preset_manager.import_preset(path)
            if imported:
                self.refresh()
                self.preset_changed.emit(imported.name)
            else:
                QMessageBox.warning(
                    self,
                    t("brush.presets.import_failed_title", default="Import Failed"),
                    t("brush.presets.import_failed_msg", filename=os.path.basename(path), default=f"Could not read brush preset from {os.path.basename(path)}"),
                )

    def retranslate_ui(self) -> None:
        """Update presets section header, buttons, and search placeholder with active language."""
        self.section.set_title(t("brush.studio.presets_title", default="Brush Presets"))
        self.search_edit.setPlaceholderText(t("brush.studio.search_placeholder", default="🔍 Search presets... (Ctrl+Shift+B)"))
        self.btn_save.setText(t("brush.presets.save_btn", default="+ Save Preset..."))
        self.btn_save.setToolTip(t("brush.presets.save_tip", default="Save current brush settings as a new custom preset"))
        self.btn_dup.setText(t("brush.presets.duplicate_btn", default="Duplicate"))
        self.btn_dup.setToolTip(t("brush.presets.duplicate_tip", default="Duplicate selected preset (Ctrl+D)"))
        self.btn_del.setText(t("brush.presets.delete_btn", default="Delete"))
        self.btn_del.setToolTip(t("brush.presets.delete_tip", default="Delete selected user preset (Delete)"))
        self._populate_categories()
        if hasattr(self.grid, "retranslate_ui"):
            self.grid.retranslate_ui()
