# parto/ui/panels/layers_panel.py
"""
Parto v0.4.1 - Multi-Layer Stack Management Dock Panel
HiDPI vector icons, integrated transparent visibility toggles, font-metric row
heights, theme-aware contrast, and smooth opacity control.
Author: Ali Kamrani (MRThugh)
"""

from __future__ import annotations
from typing import Optional
from PySide6.QtCore import Qt, QSize
from PySide6.QtWidgets import (
    QDockWidget,
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QListWidget,
    QListWidgetItem,
    QLabel,
    QSlider,
    QToolButton,
    QFrame,
    QSizePolicy,
)
from parto.editor.document import Document
from parto.resources.icons import get_parto_icon
from parto.themes.manager import get_theme_manager
from parto.localization import t


class LayerItemWidget(QWidget):
    """Custom row widget for layer items with integrated transparent visibility icon."""

    def __init__(
        self,
        doc_idx: int,
        name: str,
        visible: bool,
        opacity: float,
        on_toggle_vis,
        parent: Optional[QWidget] = None,
    ):
        super().__init__(parent)
        self.setObjectName("LayerRowWidget")
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.doc_idx = doc_idx
        self.visible_state = visible
        self.on_toggle_vis = on_toggle_vis
        self._full_name = name

        layout = QHBoxLayout(self)
        layout.setContentsMargins(6, 4, 8, 4)
        layout.setSpacing(8)

        # Visibility Toggle Button (Integrated Icon-Only Transparent Control)
        self.vis_btn = QToolButton(self)
        self.vis_btn.setObjectName("LayerVisButton")
        self.vis_btn.setFixedSize(22, 22)
        self.vis_btn.setIconSize(QSize(16, 16))
        self.vis_btn.setAutoRaise(False)
        self.vis_btn.setFocusPolicy(Qt.StrongFocus)
        self.vis_btn.setCursor(Qt.PointingHandCursor)
        self.vis_btn.setToolTip(t("panel.layers.toggle_vis", default="Toggle Layer Visibility"))
        self.vis_btn.clicked.connect(self._on_vis_clicked)
        layout.addWidget(self.vis_btn, 0, Qt.AlignVCenter)

        # Layer Name Label (elides cleanly without clipping descenders or crowding opacity)
        self.name_label = QLabel(name, self)
        self.name_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.name_label.setMinimumWidth(0)
        layout.addWidget(self.name_label, 1, Qt.AlignVCenter)

        # Opacity readout when < 100%
        self.pct_label = QLabel(self)
        self.pct_label.setLayoutDirection(Qt.LeftToRight)
        self.pct_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        layout.addWidget(self.pct_label, 0, Qt.AlignVCenter)

        self.apply_theme()
        self.update_row(doc_idx, name, visible, opacity)

    def preferred_row_height(self) -> int:
        fm = self.name_label.fontMetrics()
        return max(32, fm.height() + 14)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._update_elided_name()

    def _update_elided_name(self) -> None:
        avail = max(40, self.name_label.width()) if self.name_label.width() > 0 else 150
        elided = self.name_label.fontMetrics().elidedText(self._full_name, Qt.ElideRight, avail)
        self.name_label.setText(elided)

    def update_row(self, doc_idx: int, name: str, visible: bool, opacity: float) -> None:
        self.doc_idx = doc_idx
        self._full_name = name
        self.name_label.setToolTip(name)
        self._update_elided_name()
        if self.visible_state != visible:
            self.visible_state = visible
        self._update_eye_icon()
        if opacity < 0.999:
            self.pct_label.setText(f"{int(round(opacity * 100))}%")
            self.pct_label.show()
        else:
            self.pct_label.hide()

    def apply_theme(self) -> None:
        pal = get_theme_manager().get_palette()
        text_col = pal.get("text", "#f4f4f5")
        text_sec = pal.get("text_secondary", pal.get("text_muted", "#a1a1aa"))
        hover_bg = pal.get("surface_raised", "#3f3f46")
        border_subtle = pal.get("border_subtle", "#2e2e33")
        focus_col = pal.get("border_focus", "#0284c7")

        self.setStyleSheet(
            f"QWidget#LayerRowWidget {{ background: transparent; }} "
            f"QToolButton#LayerVisButton {{ "
            f"background-color: transparent; border: 1px solid transparent; border-radius: 4px; padding: 0px; margin: 0px; "
            f"}} "
            f"QToolButton#LayerVisButton:hover {{ "
            f"background-color: {hover_bg}; border-color: {border_subtle}; "
            f"}} "
            f"QToolButton#LayerVisButton:pressed {{ "
            f"background-color: {border_subtle}; "
            f"}} "
            f"QToolButton#LayerVisButton:focus {{ "
            f"border-color: {focus_col}; "
            f"}}"
        )
        self.name_label.setStyleSheet(
            f"font-size: 12px; font-weight: 500; color: {text_col}; background: transparent; padding: 1px 0px;"
        )
        self.pct_label.setStyleSheet(
            f"font-size: 11px; color: {text_sec}; background: transparent; padding: 1px 0px;"
        )
        self.setMinimumHeight(self.preferred_row_height() - 2)
        self._update_eye_icon()

    def retranslate_ui(self):
        self.vis_btn.setToolTip(t("panel.layers.toggle_vis", default="Toggle Layer Visibility"))

    def _update_eye_icon(self):
        pal = get_theme_manager().get_palette()
        icon_color = get_theme_manager().get_icon_color()
        dim_color = pal.get("icon_dim", pal.get("text_muted", "#71717a"))
        icon_name = "eye" if self.visible_state else "eye-off"
        self.vis_btn.setIcon(get_parto_icon(icon_name, icon_color if self.visible_state else dim_color, 16))
        self.vis_btn.setAccessibleName(
            t("panel.layers.toggle_vis", default="Toggle Layer Visibility")
        )

    def _on_vis_clicked(self):
        self.on_toggle_vis(self.doc_idx, not self.visible_state)


class LayersDock(QDockWidget):
    """
    Dockable panel showing document layer stack, opacity, and stack manipulation tools.
    """

    def __init__(self, document: Document, parent: Optional[QWidget] = None):
        super().__init__(t("panel.layers.title", default="Layers"), parent)
        self.setObjectName("LayersDock")
        self.setAllowedAreas(Qt.LeftDockWidgetArea | Qt.RightDockWidgetArea)
        self.document = document

        self._updating = False
        self._init_ui()

        self.document.document_changed.connect(self.refresh_layers)
        self.document.layer_selection_changed.connect(self._on_layer_selection_changed)
        get_theme_manager().theme_changed.connect(self._on_theme_changed)

    def _init_ui(self):
        container = QWidget(self)
        layout = QVBoxLayout(container)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)

        # Opacity Control Row
        op_layout = QHBoxLayout()
        op_layout.setSpacing(8)
        self.op_lbl = QLabel(t("panel.layers.opacity", default="Opacity:"), self)
        self.op_lbl.setStyleSheet("font-size: 12px; font-weight: 500; background: transparent;")
        op_layout.addWidget(self.op_lbl)

        self.opacity_slider = QSlider(Qt.Horizontal, self)
        self.opacity_slider.setRange(0, 100)
        self.opacity_slider.setValue(100)
        self.opacity_slider.setToolTip(t("panel.layers.opacity_tip", default="Adjust selected layer transparency"))
        self.opacity_slider.sliderPressed.connect(self._on_opacity_slider_pressed)
        self.opacity_slider.valueChanged.connect(self._on_opacity_slider_changed)
        self.opacity_slider.sliderReleased.connect(self._on_opacity_slider_released)
        op_layout.addWidget(self.opacity_slider, 1)

        self.opacity_label = QLabel("100%", self)
        self.opacity_label.setLayoutDirection(Qt.LeftToRight)
        self.opacity_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.opacity_label.setFixedWidth(max(38, self.opacity_label.fontMetrics().horizontalAdvance("100%") + 10))
        self.opacity_label.setStyleSheet("font-size: 11px; font-weight: 600; background: transparent;")
        op_layout.addWidget(self.opacity_label)
        layout.addLayout(op_layout)

        # Layers List (Displayed top-to-bottom: index N-1 down to 0)
        self.layer_list = QListWidget(self)
        self.layer_list.setObjectName("LayersList")
        self.layer_list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.layer_list.setSpacing(2)
        self.layer_list.currentRowChanged.connect(self._on_list_row_changed)
        layout.addWidget(self.layer_list, 1)

        # Bottom Action Bar
        btn_layout = QHBoxLayout()
        btn_layout.setContentsMargins(0, 2, 0, 0)
        btn_layout.setSpacing(4)

        def _make_action_btn(tooltip_text: str, slot) -> QToolButton:
            btn = QToolButton(self)
            btn.setObjectName("LayersActionBtn")
            btn.setFixedSize(26, 26)
            btn.setIconSize(QSize(16, 16))
            btn.setAutoRaise(True)
            btn.setCursor(Qt.PointingHandCursor)
            btn.setToolTip(tooltip_text)
            btn.clicked.connect(slot)
            return btn

        self.add_btn = _make_action_btn(t("action.layer.new", default="Add New Layer"), self._on_add_layer)
        btn_layout.addWidget(self.add_btn)

        self.dup_btn = _make_action_btn(t("action.layer.duplicate", default="Duplicate Active Layer"), self._on_duplicate_layer)
        btn_layout.addWidget(self.dup_btn)

        self.del_btn = _make_action_btn(t("action.layer.delete", default="Delete Active Layer"), self._on_delete_layer)
        btn_layout.addWidget(self.del_btn)

        self._bar_sep = QFrame(self)
        self._bar_sep.setFrameShape(QFrame.VLine)
        self._bar_sep.setFixedWidth(1)
        self._bar_sep.setFixedHeight(16)
        btn_layout.addSpacing(2)
        btn_layout.addWidget(self._bar_sep)
        btn_layout.addSpacing(2)

        self.up_btn = _make_action_btn(t("action.layer.move_up", default="Move Layer Up"), self.document.move_layer_up)
        btn_layout.addWidget(self.up_btn)

        self.down_btn = _make_action_btn(t("action.layer.move_down", default="Move Layer Down"), self.document.move_layer_down)
        btn_layout.addWidget(self.down_btn)

        self.merge_btn = _make_action_btn(t("action.layer.merge_down", default="Merge Down"), self.document.merge_down)
        btn_layout.addWidget(self.merge_btn)

        btn_layout.addStretch()
        layout.addLayout(btn_layout)

        self.setWidget(container)
        self._apply_theme_icons()

    def _apply_theme_icons(self):
        pal = get_theme_manager().get_palette()
        icon_color = get_theme_manager().get_icon_color()
        danger = pal.get("danger", "#ef4444")
        border_subtle = pal.get("border_subtle", "#27272a")
        surface = pal.get("surface", "#27272a")
        raised = pal.get("surface_raised", "#3f3f46")
        sunken = pal.get("surface_sunken", "#141416")
        primary = pal.get("primary", "#0284c7")
        text_col = pal.get("text", "#f4f4f5")
        border = pal.get("border", "#3f3f46")

        self.layer_list.setStyleSheet(
            f"QListWidget#LayersList {{ "
            f"background-color: {surface}; border: 1px solid {border}; border-radius: 6px; padding: 4px; "
            f"}} "
            f"QListWidget#LayersList::item {{ "
            f"border-radius: 5px; padding: 0px; border: 1px solid transparent; "
            f"}} "
            f"QListWidget#LayersList::item:hover {{ "
            f"background-color: {sunken}; "
            f"}} "
            f"QListWidget#LayersList::item:selected {{ "
            f"background-color: {raised}; color: {text_col}; border: 1px solid {border_subtle}; border-left: 3px solid {primary}; "
            f"}}"
        )

        self.add_btn.setIcon(get_parto_icon("layer-add", icon_color, 16))
        self.dup_btn.setIcon(get_parto_icon("layer-duplicate", icon_color, 16))
        self.del_btn.setIcon(get_parto_icon("layer-delete", danger, 16))
        self.up_btn.setIcon(get_parto_icon("layer-up", icon_color, 16))
        self.down_btn.setIcon(get_parto_icon("layer-down", icon_color, 16))
        self.merge_btn.setIcon(get_parto_icon("layer-merge", icon_color, 16))
        self._bar_sep.setStyleSheet(f"background-color: {border_subtle};")

    def _on_theme_changed(self, _: str):
        self._apply_theme_icons()
        for row in range(self.layer_list.count()):
            item = self.layer_list.item(row)
            widget = self.layer_list.itemWidget(item)
            if isinstance(widget, LayerItemWidget):
                widget.apply_theme()
        self.refresh_layers()

    def _on_toggle_visibility(self, doc_idx: int, new_visible: bool):
        self.document.set_layer_visible(doc_idx, new_visible)

    def _update_action_states(self):
        count = len(self.document.layers)
        idx = self.document.active_layer_index
        has_doc = self.document.has_image and count > 0
        self.add_btn.setEnabled(has_doc)
        self.dup_btn.setEnabled(has_doc)
        self.del_btn.setEnabled(has_doc and count > 1)
        self.up_btn.setEnabled(has_doc and idx < count - 1)
        self.down_btn.setEnabled(has_doc and idx > 0)
        self.merge_btn.setEnabled(has_doc and idx > 0)
        self.opacity_slider.setEnabled(has_doc)

    def refresh_layers(self):
        """Synchronize list items from document layers, updating in-place when stack structure is unchanged."""
        self._updating = True
        layers = self.document.layers
        expected_ids = [layers[idx].id for idx in reversed(range(len(layers)))]
        current_ids = [
            self.layer_list.item(row).data(Qt.UserRole + 1)
            for row in range(self.layer_list.count())
        ]

        if current_ids == expected_ids and self.layer_list.count() == len(layers):
            for row, doc_idx in enumerate(reversed(range(len(layers)))):
                layer = layers[doc_idx]
                item = self.layer_list.item(row)
                item.setData(Qt.UserRole, doc_idx)
                widget = self.layer_list.itemWidget(item)
                if isinstance(widget, LayerItemWidget):
                    widget.update_row(doc_idx, layer.name, layer.visible, layer.opacity)
                    item.setSizeHint(QSize(0, widget.preferred_row_height()))
        else:
            self.layer_list.clear()
            for doc_idx in reversed(range(len(layers))):
                layer = layers[doc_idx]
                item = QListWidgetItem(self.layer_list)
                item.setData(Qt.UserRole, doc_idx)
                item.setData(Qt.UserRole + 1, layer.id)

                row_widget = LayerItemWidget(
                    doc_idx=doc_idx,
                    name=layer.name,
                    visible=layer.visible,
                    opacity=layer.opacity,
                    on_toggle_vis=self._on_toggle_visibility,
                    parent=self.layer_list,
                )
                item.setSizeHint(QSize(0, row_widget.preferred_row_height()))
                self.layer_list.setItemWidget(item, row_widget)

        # Select corresponding visual row for active layer index
        num_layers = len(layers)
        active_idx = self.document.active_layer_index
        visual_row = (num_layers - 1) - active_idx
        if 0 <= visual_row < self.layer_list.count():
            self.layer_list.setCurrentRow(visual_row)

        # Update opacity slider
        active_layer = self.document.active_layer
        if active_layer:
            pct = int(round(active_layer.opacity * 100))
            self.opacity_slider.blockSignals(True)
            self.opacity_slider.setValue(pct)
            self.opacity_slider.blockSignals(False)
            self.opacity_label.setText(f"{pct}%")

        self._update_action_states()
        self._updating = False

    def _on_list_row_changed(self, row: int):
        if self._updating or row < 0:
            return
        item = self.layer_list.item(row)
        if item:
            doc_idx = item.data(Qt.UserRole)
            self.document.set_active_layer_index(doc_idx)

    def _on_layer_selection_changed(self, doc_idx: int):
        if self._updating:
            return
        num_layers = len(self.document.layers)
        visual_row = (num_layers - 1) - doc_idx
        if 0 <= visual_row < self.layer_list.count():
            self._updating = True
            self.layer_list.setCurrentRow(visual_row)
            active_layer = self.document.active_layer
            if active_layer:
                pct = int(round(active_layer.opacity * 100))
                self.opacity_slider.blockSignals(True)
                self.opacity_slider.setValue(pct)
                self.opacity_slider.blockSignals(False)
                self.opacity_label.setText(f"{pct}%")
            self._updating = False
        self._update_action_states()

    def _on_opacity_slider_pressed(self):
        pass

    def _on_opacity_slider_changed(self, val: int):
        if self._updating:
            return
        self.opacity_label.setText(f"{val}%")
        active = self.document.active_layer
        if active:
            self.document.set_layer_opacity(self.document.active_layer_index, val / 100.0, record_history=True)

    def _on_opacity_slider_released(self):
        if self.document and hasattr(self.document, "history") and self.document.history.undo_stack:
            top_cmd = self.document.history.undo_stack[-1]
            if hasattr(top_cmd, "seal"):
                top_cmd.seal()

    def _on_add_layer(self):
        self.document.add_layer()

    def _on_duplicate_layer(self):
        self.document.duplicate_active_layer()

    def _on_delete_layer(self):
        self.document.remove_active_layer()

    def retranslate_ui(self):
        """Update layers dock title, tooltips, and labels with current locale."""
        self.setWindowTitle(t("panel.layers.title", default="Layers"))
        if hasattr(self, "op_lbl"):
            self.op_lbl.setText(t("panel.layers.opacity", default="Opacity:"))
        if hasattr(self, "opacity_slider"):
            self.opacity_slider.setToolTip(t("panel.layers.opacity_tip", default="Adjust selected layer transparency"))
        if hasattr(self, "add_btn"):
            self.add_btn.setToolTip(t("action.layer.new", default="Add New Layer"))
        if hasattr(self, "dup_btn"):
            self.dup_btn.setToolTip(t("action.layer.duplicate", default="Duplicate Active Layer"))
        if hasattr(self, "del_btn"):
            self.del_btn.setToolTip(t("action.layer.delete", default="Delete Active Layer"))
        if hasattr(self, "up_btn"):
            self.up_btn.setToolTip(t("action.layer.move_up", default="Move Layer Up"))
        if hasattr(self, "down_btn"):
            self.down_btn.setToolTip(t("action.layer.move_down", default="Move Layer Down"))
        if hasattr(self, "merge_btn"):
            self.merge_btn.setToolTip(t("action.layer.merge_down", default="Merge Down"))
        self.refresh_layers()
