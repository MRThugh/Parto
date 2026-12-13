# parto/ui/statusbar.py
"""
Parto v0.4.0 - Rich Editor Status Bar with Real-Time Pixel & Coordinate Telemetry
Theme-aware swatches, coordinates, resolution, aspect ratio, megapixels, and zoom level.
Author: Ali Kamrani (MRThugh)
"""

from __future__ import annotations
from typing import Optional, Tuple
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QStatusBar,
    QLabel,
    QWidget,
    QHBoxLayout,
    QFrame,
)
from ..themes.manager import get_theme_manager
from ..localization import t


class EditorStatusBar(QStatusBar):
    """
    Status bar displaying active coordinates, sampled pixel color swatches,
    resolution, aspect ratio, megapixels, and zoom level.
    """

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setObjectName("EditorStatusBar")
        self.setSizeGripEnabled(False)

        self._current_rgba = None
        self._last_info: Optional[Tuple[int, int, str, str]] = None
        self._init_widgets()
        get_theme_manager().theme_changed.connect(self._on_theme_changed)

    def _get_border_color(self) -> str:
        return get_theme_manager().get_semantic_color("border", "#3f3f46")

    def _init_widgets(self):
        self._separators = []

        def _make_sep() -> QFrame:
            sep = QFrame(self)
            sep.setFrameShape(QFrame.VLine)
            sep.setFixedWidth(1)
            sep.setFixedHeight(14)
            self._separators.append(sep)
            return sep

        # 1. Cursor coordinate telemetry
        self.coord_label = QLabel("—", self)
        self.coord_label.setMinimumWidth(92)
        self.coord_label.setContentsMargins(4, 0, 4, 0)
        self.addPermanentWidget(self.coord_label)

        self.addPermanentWidget(_make_sep())

        # 2. Pixel color swatch and value
        color_container = QWidget(self)
        c_layout = QHBoxLayout(color_container)
        c_layout.setContentsMargins(6, 0, 6, 0)
        c_layout.setSpacing(6)

        border = self._get_border_color()
        self.color_swatch = QFrame(self)
        self.color_swatch.setFixedSize(13, 13)
        self.color_swatch.setStyleSheet(f"background-color: transparent; border: 1px solid {border}; border-radius: 2px;")
        c_layout.addWidget(self.color_swatch, 0, Qt.AlignVCenter)

        self.color_label = QLabel(t("status.rgb_empty", default="RGB: —"), self)
        self.color_label.setMinimumWidth(124)
        c_layout.addWidget(self.color_label, 0, Qt.AlignVCenter)

        self.addPermanentWidget(color_container)

        self.addPermanentWidget(_make_sep())

        # 3. Dimensions & Megapixels
        self.dim_label = QLabel(t("status.no_image"), self)
        self.dim_label.setMinimumWidth(130)
        self.dim_label.setContentsMargins(6, 0, 6, 0)
        self.addPermanentWidget(self.dim_label)

        self.addPermanentWidget(_make_sep())

        # 4. Zoom percentage
        self.zoom_label = QLabel("100%", self)
        self.zoom_label.setMinimumWidth(48)
        self.zoom_label.setContentsMargins(6, 0, 4, 0)
        self.zoom_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.addPermanentWidget(self.zoom_label)

        self._style_separators()

    def _style_separators(self):
        border_subtle = get_theme_manager().get_semantic_color("border_subtle", "#27272a")
        for sep in getattr(self, "_separators", []):
            sep.setStyleSheet(f"background-color: {border_subtle};")

    def _on_theme_changed(self, _: str):
        self._style_separators()
        if self._current_rgba:
            r, g, b, a = self._current_rgba
            self.set_pixel_color(r, g, b, a)
        else:
            self.clear_pixel_telemetry()

    def set_coordinates(self, x: int, y: int):
        self.coord_label.setText(f"X: {x}, Y: {y}")

    def set_pixel_color(self, r: int, g: int, b: int, a: int):
        self._current_rgba = (r, g, b, a)
        border = self._get_border_color()
        hex_color = f"#{r:02X}{g:02X}{b:02X}"
        self.color_swatch.setStyleSheet(
            f"background-color: rgba({r},{g},{b},{a/255.0:.2f}); border: 1px solid {border}; border-radius: 2px;"
        )
        self.color_label.setText(f"{hex_color} ({r},{g},{b})")

    def clear_pixel_telemetry(self):
        self._current_rgba = None
        border = self._get_border_color()
        self.coord_label.setText("—")
        self.color_swatch.setStyleSheet(f"background-color: transparent; border: 1px solid {border}; border-radius: 2px;")
        self.color_label.setText(t("status.rgb_empty", default="RGB: —"))

    def set_image_info(self, width: int, height: int, aspect_ratio: str, megapixels: str):
        self._last_info = (width, height, aspect_ratio, megapixels)
        if width > 0 and height > 0:
            formatted = t("status.dimensions", width=width, height=height, aspect_ratio=aspect_ratio, megapixels=megapixels)
            self.dim_label.setText(formatted)
        else:
            self.dim_label.setText(t("status.no_image"))

    def set_zoom(self, factor: float):
        pct = int(round(factor * 100))
        self.zoom_label.setText(f"{pct}%")

    def retranslate_ui(self) -> None:
        """Update status bar textual elements with active language."""
        if self._last_info:
            w, h, ar, mp = self._last_info
            if w > 0 and h > 0:
                self.dim_label.setText(t("status.dimensions", width=w, height=h, aspect_ratio=ar, megapixels=mp))
            else:
                self.dim_label.setText(t("status.no_image"))
        else:
            self.dim_label.setText(t("status.no_image"))

        if self._current_rgba is None:
            self.color_label.setText(t("status.rgb_empty", default="RGB: —"))
