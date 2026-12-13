# parto/ui/animations.py
"""
Parto v0.4.1 - Purposeful Motion Design & Reusable Qt Animation Helpers
Non-blocking, reduced-motion-aware micro-interactions with strict shiboken6
lifecycle cleanup on widget destruction.
Author: Ali Kamrani (MRThugh)
"""

from __future__ import annotations
import os
from typing import Any, Optional
from PySide6.QtCore import (
    QEasingCurve,
    QPropertyAnimation,
    QVariantAnimation,
)
from PySide6.QtWidgets import (
    QGraphicsOpacityEffect,
    QScrollArea,
    QWidget,
)
from shiboken6 import isValid as _qt_is_valid

_REDUCED_MOTION: Optional[bool] = None


def _is_alive(obj: Any) -> bool:
    return obj is not None and _qt_is_valid(obj)


def is_reduced_motion() -> bool:
    """Return True when UI motion should snap immediately without transitions."""
    global _REDUCED_MOTION
    if _REDUCED_MOTION is None:
        env_val = os.environ.get("PARTO_REDUCED_MOTION", "").strip().lower()
        _REDUCED_MOTION = env_val in ("1", "true", "yes", "on")
    return _REDUCED_MOTION


def set_reduced_motion(enabled: bool) -> None:
    """Enable or disable reduced-motion mode across Parto UI animations."""
    global _REDUCED_MOTION
    _REDUCED_MOTION = bool(enabled)


def stop_widget_animations(widget: Optional[QWidget]) -> None:
    """Stop any tracked animations attached to widget cleanly."""
    if not _is_alive(widget):
        return
    for attr in ("_parto_fade_anim", "_parto_expand_anim"):
        anim = getattr(widget, attr, None)
        if _is_alive(anim) and anim.state() == QVariantAnimation.Running:
            anim.stop()
        setattr(widget, attr, None)


def fade_in_widget(
    widget: Optional[QWidget],
    duration_ms: int = 160,
    start_opacity: float = 0.0,
) -> Optional[QPropertyAnimation]:
    """
    Subtly fade in a newly revealed widget/card without blocking layout or user interaction.
    Automatically removes its temporary QGraphicsOpacityEffect upon completion.
    """
    if not _is_alive(widget):
        return None
    if is_reduced_motion() or duration_ms <= 0 or not widget.isVisible():
        return None

    prev = getattr(widget, "_parto_fade_anim", None)
    if _is_alive(prev) and prev.state() == QPropertyAnimation.Running:
        prev.stop()

    effect = widget.graphicsEffect()
    if not isinstance(effect, QGraphicsOpacityEffect):
        effect = QGraphicsOpacityEffect(widget)
        widget.setGraphicsEffect(effect)

    effect.setOpacity(max(0.0, min(1.0, start_opacity)))

    anim = QPropertyAnimation(effect, b"opacity", widget)
    anim.setDuration(max(60, min(320, int(duration_ms))))
    anim.setStartValue(max(0.0, min(1.0, start_opacity)))
    anim.setEndValue(1.0)
    anim.setEasingCurve(QEasingCurve.OutCubic)
    setattr(widget, "_parto_fade_anim", anim)

    def _cleanup(*_: Any) -> None:
        if _is_alive(widget):
            if widget.graphicsEffect() is effect:
                widget.setGraphicsEffect(None)
            setattr(widget, "_parto_fade_anim", None)

    def _on_destroyed(*_: Any) -> None:
        if _is_alive(anim) and anim.state() == QPropertyAnimation.Running:
            anim.stop()

    anim.finished.connect(_cleanup)
    widget.destroyed.connect(_on_destroyed)
    anim.start()
    return anim


def animate_expand_collapse(
    widget: Optional[QWidget],
    expanded: bool,
    duration_ms: int = 150,
) -> Optional[QVariantAnimation]:
    """
    Smoothly expand or collapse a widget vertically using height animation,
    always restoring unconstrained maximumHeight once completed.
    """
    if not _is_alive(widget):
        return None

    prev = getattr(widget, "_parto_expand_anim", None)
    if _is_alive(prev) and prev.state() == QVariantAnimation.Running:
        prev.stop()
        setattr(widget, "_parto_expand_anim", None)

    parent = widget.parentWidget()
    can_animate = (
        not is_reduced_motion()
        and duration_ms > 0
        and parent is not None
        and parent.isVisible()
    )

    if not can_animate:
        widget.setMaximumHeight(16777215)
        widget.setVisible(expanded)
        return None

    if expanded:
        widget.setMaximumHeight(16777215)
        hint_w = parent.width() if parent is not None and parent.width() > 0 else widget.sizeHint().width()
        target_h = (
            widget.heightForWidth(hint_w)
            if widget.hasHeightForWidth() and hint_w > 0
            else widget.sizeHint().height()
        )
        target_h = max(1, target_h)
        start_h = max(0, widget.height()) if widget.isVisible() else 0
        widget.setMaximumHeight(start_h)
        widget.show()

        anim = QVariantAnimation(widget)
        anim.setDuration(max(70, min(260, int(duration_ms))))
        anim.setStartValue(start_h)
        anim.setEndValue(target_h)
        anim.setEasingCurve(QEasingCurve.OutCubic)
        setattr(widget, "_parto_expand_anim", anim)

        def _step(val: Any) -> None:
            if _is_alive(widget):
                widget.setMaximumHeight(max(0, int(val)))

        def _done(*_: Any) -> None:
            if _is_alive(widget):
                widget.setMaximumHeight(16777215)
                setattr(widget, "_parto_expand_anim", None)

        def _destroyed(*_: Any) -> None:
            if _is_alive(anim) and anim.state() == QVariantAnimation.Running:
                anim.stop()

        anim.valueChanged.connect(_step)
        anim.finished.connect(_done)
        widget.destroyed.connect(_destroyed)
        anim.start()
        return anim

    # Collapsing
    if not widget.isVisible():
        widget.setMaximumHeight(16777215)
        return None

    start_h = max(1, widget.height())
    anim = QVariantAnimation(widget)
    anim.setDuration(max(70, min(240, int(duration_ms))))
    anim.setStartValue(start_h)
    anim.setEndValue(0)
    anim.setEasingCurve(QEasingCurve.InOutCubic)
    setattr(widget, "_parto_expand_anim", anim)

    def _step_c(val: Any) -> None:
        if _is_alive(widget):
            widget.setMaximumHeight(max(0, int(val)))

    def _done_c(*_: Any) -> None:
        if _is_alive(widget):
            widget.hide()
            widget.setMaximumHeight(16777215)
            setattr(widget, "_parto_expand_anim", None)

    def _destroyed_c(*_: Any) -> None:
        if _is_alive(anim) and anim.state() == QVariantAnimation.Running:
            anim.stop()

    anim.valueChanged.connect(_step_c)
    anim.finished.connect(_done_c)
    widget.destroyed.connect(_destroyed_c)
    anim.start()
    return anim


def smooth_scroll_to_bottom(
    scroll_area: Optional[QScrollArea],
    duration_ms: int = 160,
) -> Optional[QPropertyAnimation]:
    """
    Smoothly scroll QScrollArea vertical scrollbar to the latest bottom item.
    Snaps immediately when reduced-motion is enabled or scroll area is hidden.
    """
    if not _is_alive(scroll_area):
        return None
    bar = scroll_area.verticalScrollBar()
    if not _is_alive(bar):
        return None

    target_val = bar.maximum()
    if is_reduced_motion() or duration_ms <= 0 or not scroll_area.isVisible() or bar.value() == target_val:
        bar.setValue(target_val)
        return None

    prev = getattr(bar, "_parto_scroll_anim", None)
    if _is_alive(prev) and prev.state() == QPropertyAnimation.Running:
        prev.stop()

    anim = QPropertyAnimation(bar, b"value", bar)
    anim.setDuration(max(60, min(260, int(duration_ms))))
    anim.setStartValue(bar.value())
    anim.setEndValue(target_val)
    anim.setEasingCurve(QEasingCurve.OutCubic)
    setattr(bar, "_parto_scroll_anim", anim)

    def _cleanup(*_: Any) -> None:
        if _is_alive(bar):
            setattr(bar, "_parto_scroll_anim", None)

    def _destroyed(*_: Any) -> None:
        if _is_alive(anim) and anim.state() == QPropertyAnimation.Running:
            anim.stop()

    anim.finished.connect(_cleanup)
    bar.destroyed.connect(_destroyed)
    anim.start()
    return anim
