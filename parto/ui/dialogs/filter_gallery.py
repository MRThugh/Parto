# parto/ui/dialogs/filter_gallery.py
"""
Parto v0.3.0 - Photographic Filter Gallery with Live Preview & Compare
Author: Ali Kamrani (MRThugh)
"""

from __future__ import annotations
from typing import Optional
from PIL import Image
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QFrame,
    QWidget,
)
from parto.image.filters import apply_filter, SUPPORTED_FILTERS
from parto.utils.conversions import pil_to_qpixmap
from parto.localization import get_localization_manager, t


class FilterDialog(QDialog):
    """
    Interactive photographic filter browser with instant thumbnail preview
    and before/after comparison.
    """

    def __init__(self, source_image: Image.Image, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setWindowTitle(t("dialog.filter.title", default="Filter Gallery — Parto"))
        self.setModal(True)
        self.setMinimumSize(540, 400)
        self.resize(620, 460)
        self.setLayoutDirection(Qt.RightToLeft if get_localization_manager().is_rtl else Qt.LeftToRight)

        # Generate a lightweight preview thumbnail
        thumb = source_image.copy()
        thumb.thumbnail((320, 240), Image.Resampling.BILINEAR)
        self.orig_thumbnail = thumb
        self.current_preview = thumb
        self.selected_filter: str = "grayscale"

        self._init_ui()
        self._update_preview()

    def _init_ui(self):
        layout = QHBoxLayout(self)
        layout.setContentsMargins(18, 18, 18, 18)
        layout.setSpacing(16)

        # Left Column: Filter list
        left_layout = QVBoxLayout()
        left_layout.setSpacing(8)

        self.list_label = QLabel(t("dialog.filter.subtitle", default="Available Filters:"), self)
        self.list_label.setStyleSheet("font-weight: 600; font-size: 12px;")
        left_layout.addWidget(self.list_label)

        self.filter_list = QListWidget(self)
        for f_id in SUPPORTED_FILTERS:
            filter_name = t(f"filter.{f_id}", default=f_id.replace("_", " ").title())
            item = QListWidgetItem(filter_name)
            item.setData(Qt.UserRole, f_id)
            self.filter_list.addItem(item)

        self.filter_list.setCurrentRow(0)
        self.filter_list.currentItemChanged.connect(self._on_filter_selection_changed)
        left_layout.addWidget(self.filter_list)

        layout.addLayout(left_layout, stretch=1)

        # Right Column: Preview and controls
        right_layout = QVBoxLayout()
        right_layout.setSpacing(12)

        # Preview Frame
        preview_frame = QFrame(self)
        preview_frame.setFrameShape(QFrame.StyledPanel)
        preview_frame.setMinimumSize(280, 220)
        preview_layout = QVBoxLayout(preview_frame)
        preview_layout.setAlignment(Qt.AlignCenter)

        self.preview_label = QLabel(self)
        self.preview_label.setAlignment(Qt.AlignCenter)
        preview_layout.addWidget(self.preview_label)

        right_layout.addWidget(preview_frame, stretch=1)

        ctrl_min_h = max(28, self.fontMetrics().height() + 10)
        # Compare Button
        self.compare_btn = QPushButton(t("panel.adjustments.compare", default="Hold to View Original"), self)
        self.compare_btn.setMinimumHeight(ctrl_min_h)
        self.compare_btn.pressed.connect(self._show_original)
        self.compare_btn.released.connect(self._show_filtered)
        right_layout.addWidget(self.compare_btn)

        # Action Buttons
        btn_layout = QHBoxLayout()
        btn_layout.setSpacing(10)

        self.cancel_btn = QPushButton(t("dialog.common.cancel", default="Cancel"), self)
        self.cancel_btn.setMinimumHeight(ctrl_min_h)
        self.cancel_btn.clicked.connect(self.reject)
        btn_layout.addWidget(self.cancel_btn)

        self.apply_btn = QPushButton(t("dialog.common.apply", default="Apply Filter"), self)
        self.apply_btn.setObjectName("PrimaryAction")
        self.apply_btn.setMinimumHeight(ctrl_min_h)
        self.apply_btn.clicked.connect(self.accept)
        btn_layout.addWidget(self.apply_btn)

        right_layout.addLayout(btn_layout)

        layout.addLayout(right_layout, stretch=2)

    def retranslate_ui(self):
        """Update texts when language changes."""
        self.setLayoutDirection(Qt.RightToLeft if get_localization_manager().is_rtl else Qt.LeftToRight)
        self.setWindowTitle(t("dialog.filter.title", default="Filter Gallery"))
        if hasattr(self, "list_label"):
            self.list_label.setText(t("dialog.filter.subtitle", default="Available Filters:"))
        if hasattr(self, "compare_btn"):
            self.compare_btn.setText(t("panel.adjustments.compare", default="Hold to View Original"))
        if hasattr(self, "cancel_btn"):
            self.cancel_btn.setText(t("dialog.common.cancel", default="Cancel"))
        if hasattr(self, "apply_btn"):
            self.apply_btn.setText(t("dialog.common.apply", default="Apply Filter"))
        if hasattr(self, "filter_list"):
            for idx in range(self.filter_list.count()):
                item = self.filter_list.item(idx)
                f_id = item.data(Qt.UserRole)
                if f_id:
                    item.setText(t(f"filter.{f_id}", default=f_id.replace("_", " ").title()))

    def _on_filter_selection_changed(self, current: Optional[QListWidgetItem], _: Optional[QListWidgetItem]):
        if current:
            self.selected_filter = current.data(Qt.UserRole)
            self._update_preview()

    def _update_preview(self):
        filtered = apply_filter(self.orig_thumbnail.copy(), self.selected_filter)
        self.current_preview = filtered
        self._set_pixmap(filtered)

    def _show_original(self):
        self._set_pixmap(self.orig_thumbnail)

    def _show_filtered(self):
        self._set_pixmap(self.current_preview)

    def _set_pixmap(self, img: Image.Image):
        pix = pil_to_qpixmap(img)
        self.preview_label.setPixmap(pix)

    def get_filter_name(self) -> str:
        return self.selected_filter
