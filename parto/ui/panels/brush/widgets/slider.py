# parto/ui/panels/brush/widgets/slider.py
"""
Parto Brush Studio — Precision Slider & SpinBox Row Widget
Clean, unified numeric control combining a smooth slider and precise spinbox.
Author & Maintainer: Ali Kamrani (علی کامرانی)
"""

from __future__ import annotations
from typing import Optional
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
    QSlider,
    QSpinBox,
    QSizePolicy,
)
from parto.themes.manager import get_theme_manager


class LabeledSliderSpinRow(QWidget):
    """
    Precision control row pairing a clean descriptive label over a responsive
    slider and font-metric-sized editable spinbox.
    Maintains synchronized bidirectional value tracking in LTR & RTL layouts.
    """

    valueChanged = Signal(int)

    def __init__(
        self,
        label: str,
        min_val: int,
        max_val: int,
        suffix: str = "",
        default_val: int = 1,
        tooltip: str = "",
        parent: Optional[QWidget] = None,
    ):
        super().__init__(parent)
        self._min_val = min_val
        self._max_val = max_val
        self._suffix = suffix
        self._updating = False

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 2, 0, 3)
        outer.setSpacing(4)

        self.label = QLabel(label, self)
        self.label.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self.label.setMinimumWidth(0)
        self.label.setWordWrap(True)
        self.label.setContentsMargins(0, 1, 0, 1)
        self.label.setStyleSheet("font-size: 11px; font-weight: 500;")
        outer.addWidget(self.label)

        control_row = QHBoxLayout()
        control_row.setContentsMargins(0, 0, 0, 0)
        control_row.setSpacing(8)

        self.slider = QSlider(Qt.Horizontal, self)
        self.slider.setRange(min_val, max_val)
        self.slider.setValue(default_val)
        self.slider.setMinimumWidth(80)
        self.slider.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        control_row.addWidget(self.slider, 1)

        self.spin = QSpinBox(self)
        self.spin.setLayoutDirection(Qt.LeftToRight)
        self.spin.setRange(min_val, max_val)
        self.spin.setValue(default_val)
        self.spin.setSuffix(suffix)
        self.spin.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self._update_spin_width()
        control_row.addWidget(self.spin)

        outer.addLayout(control_row)

        if tooltip:
            self.setToolTip(tooltip)
            self.label.setToolTip(tooltip)
            self.slider.setToolTip(tooltip)
            self.spin.setToolTip(tooltip)

        self.slider.valueChanged.connect(self._on_slider_changed)
        self.spin.valueChanged.connect(self._on_spin_changed)
        self._apply_theme()
        get_theme_manager().theme_changed.connect(lambda _: self._apply_theme())

    def _update_spin_width(self) -> None:
        fm = self.spin.fontMetrics()
        sample_max = f"{self._max_val}{self._suffix}"
        sample_min = f"{self._min_val}{self._suffix}"
        text_w = max(fm.horizontalAdvance(sample_max), fm.horizontalAdvance(sample_min))
        # Account for left padding (6px), spinner button width + right padding (22px), frame/safety buffer (12px)
        self.spin.setFixedWidth(max(68, text_w + 40))
        self.spin.setMinimumHeight(max(26, fm.height() + 8))

    def _apply_theme(self) -> None:
        pal = get_theme_manager().get_palette()
        self.label.setStyleSheet(
            f"font-size: 11px; font-weight: 500; color: {pal.get('text', '#f4f4f5')}; padding: 1px 0px;"
        )
        self._update_spin_width()

    def update_text(self, label: str, tooltip: str = "") -> None:
        """Update label text and optional tooltip for localization."""
        self.label.setText(label)
        if tooltip:
            self.setToolTip(tooltip)
            self.label.setToolTip(tooltip)
            self.slider.setToolTip(tooltip)
            self.spin.setToolTip(tooltip)

    def _on_slider_changed(self, val: int) -> None:
        if self._updating:
            return
        self._updating = True
        self.spin.setValue(val)
        self._updating = False
        self.valueChanged.emit(val)

    def _on_spin_changed(self, val: int) -> None:
        if self._updating:
            return
        self._updating = True
        self.slider.setValue(val)
        self._updating = False
        self.valueChanged.emit(val)

    def value(self) -> int:
        return self.slider.value()

    def setValue(self, val: int) -> None:
        clamped = max(self._min_val, min(self._max_val, int(val)))
        if self.slider.value() != clamped or self.spin.value() != clamped:
            self._updating = True
            self.slider.setValue(clamped)
            self.spin.setValue(clamped)
            self._updating = False
