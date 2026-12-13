# parto/ui/widgets/toast.py
"""
Parto v0.4.1 - Floating Toast Feedback Notification
Reduced-motion-aware fade transitions and multi-line safe wrapping for EN/FA.
Author: Ali Kamrani (MRThugh)
"""

from __future__ import annotations
from typing import Optional
from PySide6.QtCore import Qt, QTimer, QPropertyAnimation, QEasingCurve
from PySide6.QtWidgets import QWidget, QLabel, QHBoxLayout, QGraphicsOpacityEffect
from parto.ui.animations import is_reduced_motion


class Toast(QWidget):
    """
    Floating banner providing subtle, non-intrusive action feedback.
    """

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setObjectName("ToastWidget")
        self.setAttribute(Qt.WA_TransparentForMouseEvents)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(16, 10, 16, 10)

        self.label = QLabel("", self)
        self.label.setAlignment(Qt.AlignCenter)
        self.label.setWordWrap(True)
        self.label.setStyleSheet("font-weight: 500; font-size: 13px; background: transparent; border: none; padding: 1px 0px;")
        layout.addWidget(self.label)

        self.opacity_effect = QGraphicsOpacityEffect(self)
        self.setGraphicsEffect(self.opacity_effect)

        self.anim = QPropertyAnimation(self.opacity_effect, b"opacity", self)
        self.anim.setDuration(200)
        self.anim.setEasingCurve(QEasingCurve.OutCubic)
        self.anim.finished.connect(self._on_anim_finished)
        self._is_fading_out: bool = False

        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self._fade_out)

        self.hide()

    def show_message(self, text: str, duration_ms: int = 2400) -> None:
        """Display toast message centered at bottom of parent widget."""
        if self.parentWidget():
            max_w = max(220, self.parentWidget().width() - 48)
            self.setMaximumWidth(max_w)
            self.label.setMaximumWidth(max(180, max_w - 36))

        self.label.setText(text)
        self.adjustSize()

        if self.parentWidget():
            pw = self.parentWidget().width()
            ph = self.parentWidget().height()
            w = min(self.width(), max(220, pw - 24))
            h = self.height()
            self.move(max(12, (pw - w) // 2), max(12, ph - h - 50))

        self._is_fading_out = False
        self.show()
        self.raise_()
        self.anim.stop()

        if is_reduced_motion():
            self.opacity_effect.setOpacity(1.0)
        else:
            self.anim.setStartValue(0.0)
            self.anim.setEndValue(1.0)
            self.anim.start()

        self.timer.start(duration_ms)

    def _fade_out(self):
        self._is_fading_out = True
        self.anim.stop()
        if is_reduced_motion():
            self._is_fading_out = False
            self.hide()
            return
        self.anim.setStartValue(1.0)
        self.anim.setEndValue(0.0)
        self.anim.start()

    def _on_anim_finished(self):
        if self._is_fading_out:
            self._is_fading_out = False
            self.hide()

    def _on_fade_out_finished(self):
        self._is_fading_out = False
        self.hide()
