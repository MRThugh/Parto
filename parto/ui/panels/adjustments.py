# parto/ui/panels/adjustments.py
"""
Parto v0.4.0 - Live Color Adjustments Dock Panel
Author: Ali Kamrani (MRThugh)
Integrated with Localization Subsystem.
"""

from __future__ import annotations
from typing import Optional, Any
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QDockWidget,
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
    QSlider,
    QPushButton,
    QGroupBox,
    QScrollArea,
    QSizePolicy,
)
from parto.themes.manager import get_theme_manager
from parto.localization import t


class AdjustmentDock(QDockWidget):
    """
    Dockable side panel for Brightness, Contrast, Saturation, and Sharpness controls.
    """
    adjustments_applied = Signal(float, float, float, float)
    preview_requested = Signal(float, float, float, float)
    reset_preview_requested = Signal()

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(t("panel.adjustments.title", default="Adjustments"), parent)
        self.setObjectName("AdjustmentDock")
        self.setAllowedAreas(Qt.LeftDockWidgetArea | Qt.RightDockWidgetArea)

        self._init_ui()
        self._apply_theme()
        get_theme_manager().theme_changed.connect(lambda _: self._apply_theme())

    def _init_ui(self):
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)

        container = QWidget(scroll)
        layout = QVBoxLayout(container)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(12)

        # Sliders group
        self.group = QGroupBox(t("panel.adjustments.title", default="Color Tuning"), container)
        g_layout = QVBoxLayout(self.group)
        g_layout.setContentsMargins(10, 16, 10, 10)
        g_layout.setSpacing(10)

        # Brightness (-100 to 100)
        self.b_lbl, self.b_slider, self.b_val_label = self._create_slider_row(
            t("panel.adjustments.brightness", default="Brightness") + ":", g_layout
        )
        # Contrast (-100 to 100)
        self.c_lbl, self.c_slider, self.c_val_label = self._create_slider_row(
            t("panel.adjustments.contrast", default="Contrast") + ":", g_layout
        )
        # Saturation (-100 to 100)
        self.s_lbl, self.s_slider, self.s_val_label = self._create_slider_row(
            t("panel.adjustments.saturation", default="Saturation") + ":", g_layout
        )
        # Sharpness (-100 to 100)
        self.sh_lbl, self.sh_slider, self.sh_val_label = self._create_slider_row(
            t("filter.sharpen", default="Sharpness") + ":", g_layout
        )

        layout.addWidget(self.group)

        # Compare Button
        self.compare_btn = QPushButton(t("panel.adjustments.compare", default="Hold to Compare Original"), container)
        self.compare_btn.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.compare_btn.setMinimumWidth(0)
        self.compare_btn.setMinimumHeight(max(28, self.compare_btn.fontMetrics().height() + 10))
        self.compare_btn.pressed.connect(self._on_compare_pressed)
        self.compare_btn.released.connect(self._on_compare_released)
        layout.addWidget(self.compare_btn)

        # Action Buttons
        btn_layout = QHBoxLayout()
        btn_layout.setSpacing(8)

        self.reset_btn = QPushButton(t("panel.adjustments.reset", default="Reset All"), container)
        self.reset_btn.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.reset_btn.setMinimumWidth(0)
        self.reset_btn.setMinimumHeight(max(28, self.reset_btn.fontMetrics().height() + 10))
        self.reset_btn.clicked.connect(self.reset_all)
        btn_layout.addWidget(self.reset_btn)

        self.apply_btn = QPushButton(t("panel.adjustments.apply", default="Apply"), container)
        self.apply_btn.setObjectName("PrimaryAction")
        self.apply_btn.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.apply_btn.setMinimumWidth(0)
        self.apply_btn.setMinimumHeight(max(28, self.apply_btn.fontMetrics().height() + 10))
        self.apply_btn.clicked.connect(self._on_apply)
        btn_layout.addWidget(self.apply_btn)

        layout.addLayout(btn_layout)
        layout.addStretch()

        scroll.setWidget(container)
        self.setWidget(scroll)

    def _create_slider_row(self, label_text: str, parent_layout: QVBoxLayout):
        header_row = QHBoxLayout()
        header_row.setSpacing(6)
        lbl = QLabel(label_text, self)
        lbl.setMinimumWidth(0)
        lbl.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        lbl.setStyleSheet("font-weight: 500; font-size: 12px; padding: 1px 0px;")
        val_lbl = QLabel("0%", self)
        val_lbl.setLayoutDirection(Qt.LeftToRight)
        val_lbl.setMinimumWidth(44)
        val_lbl.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        header_row.addWidget(lbl, 1)
        header_row.addWidget(val_lbl)
        parent_layout.addLayout(header_row)

        slider = QSlider(Qt.Horizontal, self)
        slider.setRange(-100, 100)
        slider.setValue(0)
        slider.valueChanged.connect(lambda v, l=val_lbl: self._on_slider_changed(v, l))
        parent_layout.addWidget(slider)

        return lbl, slider, val_lbl

    def _apply_theme(self):
        pal = get_theme_manager().get_palette()
        text_sec = pal.get("text_secondary", pal.get("text_muted", "#a1a1aa"))
        for v_lbl in (self.b_val_label, self.c_val_label, self.s_val_label, self.sh_val_label):
            v_lbl.setStyleSheet(f"font-size: 11px; font-weight: 600; color: {text_sec};")

    @staticmethod
    def slider_to_factor(val: int) -> float:
        """
        Convert slider position [-100, 100] to multiplicative adjustment factor [0.0, 2.0].
        Neutral (0%) maps to factor 1.0 (no change).
        -100% maps to factor 0.0 (total reduction).
        +100% maps to factor 2.0 (2x enhancement).
        """
        return max(0.0, 1.0 + (val / 100.0))

    @staticmethod
    def factor_to_slider(factor: float) -> int:
        """Inverse conversion from factor [0.0, 2.0] to slider position [-100, 100]."""
        return max(-100, min(100, int(round((factor - 1.0) * 100.0))))

    def _get_factors(self) -> tuple[float, float, float, float]:
        b = self.slider_to_factor(self.b_slider.value())
        c = self.slider_to_factor(self.c_slider.value())
        s = self.slider_to_factor(self.s_slider.value())
        sh = self.slider_to_factor(self.sh_slider.value())
        return b, c, s, sh

    def _on_slider_changed(self, val: int, label: QLabel):
        label.setText(f"{val:+d}%" if val != 0 else "0%")
        self._emit_preview()

    def _emit_preview(self):
        b, c, s, sh = self._get_factors()
        self.preview_requested.emit(b, c, s, sh)

    def _on_compare_pressed(self):
        self.reset_preview_requested.emit()

    def _on_compare_released(self):
        self._emit_preview()

    def _on_apply(self):
        b, c, s, sh = self._get_factors()
        self.adjustments_applied.emit(b, c, s, sh)
        self._reset_sliders_internal()

    def _reset_sliders_internal(self):
        for sld in (self.b_slider, self.c_slider, self.s_slider, self.sh_slider):
            sld.blockSignals(True)
            sld.setValue(0)
            sld.blockSignals(False)

        for l in (self.b_val_label, self.c_val_label, self.s_val_label, self.sh_val_label):
            l.setText("0%")

    def reset_all(self):
        self._reset_sliders_internal()
        self.reset_preview_requested.emit()

    def hideEvent(self, event: Any):
        super().hideEvent(event)
        self.reset_preview_requested.emit()

    def retranslate_ui(self):
        """Update texts when application language changes."""
        self.setWindowTitle(t("panel.adjustments.title", default="Adjustments"))
        if hasattr(self, "group"):
            self.group.setTitle(t("panel.adjustments.title", default="Color Tuning"))
        if hasattr(self, "b_lbl"):
            self.b_lbl.setText(t("panel.adjustments.brightness", default="Brightness") + ":")
        if hasattr(self, "c_lbl"):
            self.c_lbl.setText(t("panel.adjustments.contrast", default="Contrast") + ":")
        if hasattr(self, "s_lbl"):
            self.s_lbl.setText(t("panel.adjustments.saturation", default="Saturation") + ":")
        if hasattr(self, "sh_lbl"):
            self.sh_lbl.setText(t("filter.sharpen", default="Sharpness") + ":")
        if hasattr(self, "compare_btn"):
            self.compare_btn.setText(t("panel.adjustments.compare", default="Hold to Compare Original"))
        if hasattr(self, "reset_btn"):
            self.reset_btn.setText(t("panel.adjustments.reset", default="Reset All"))
        if hasattr(self, "apply_btn"):
            self.apply_btn.setText(t("panel.adjustments.apply", default="Apply"))
