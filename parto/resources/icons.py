# parto/resources/icons.py
"""
Parto v0.4.1 - Canonical HiDPI Multi-Scale Vector Icon Generation System
Crisp, geometric vector icons generated on a normalized 24x24 optical grid with
1x / 2x / 3x device-pixel-ratio pixmaps, automatic disabled states, optical weight
balance, and dynamic theme adaptation.
Author: Ali Kamrani (MRThugh)
"""

from __future__ import annotations
import logging
import math
from typing import Dict, Tuple
from PySide6.QtCore import Qt, QPointF, QRectF
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QIcon,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)

logger = logging.getLogger("parto.icons")

_ICON_CACHE: Dict[Tuple[str, str, int], QIcon] = {}
_WARNED_MISSING_ICONS: set = set()
_HIDPI_SCALES: Tuple[float, ...] = (1.0, 2.0, 3.0)

# Canonical name aliases
ICON_ALIASES: Dict[str, str] = {
    # Navigation / View
    "zoom_in": "zoom-in",
    "zoom-in": "zoom-in",
    "zoom_out": "zoom-out",
    "zoom-out": "zoom-out",
    "zoom_fit": "zoom-fit",
    "zoom-fit": "zoom-fit",
    "fit": "zoom-fit",
    "zoom_actual": "zoom-actual",
    "zoom-actual": "zoom-actual",
    "actual": "zoom-actual",
    "zoom_100": "zoom-actual",
    "zoom-100": "zoom-actual",
    "zoom_reset": "zoom-actual",
    "zoom-reset": "zoom-actual",

    # Transformations
    "rot_cw": "rotate-cw",
    "rot-cw": "rotate-cw",
    "rotate_cw": "rotate-cw",
    "rotate-cw": "rotate-cw",
    "rot_right": "rotate-cw",
    "rot-right": "rotate-cw",
    "rotate_right": "rotate-cw",
    "rotate-right": "rotate-cw",
    "rot_ccw": "rotate-ccw",
    "rot-ccw": "rotate-ccw",
    "rotate_ccw": "rotate-ccw",
    "rotate-ccw": "rotate-ccw",
    "rot_left": "rotate-ccw",
    "rot-left": "rotate-ccw",
    "rotate_left": "rotate-ccw",
    "rotate-left": "rotate-ccw",
    "rot_180": "rotate-180",
    "rot-180": "rotate-180",
    "rotate_180": "rotate-180",
    "rotate-180": "rotate-180",
    "flip-h": "flip-horizontal",
    "flip_h": "flip-horizontal",
    "flip-v": "flip-vertical",
    "flip_v": "flip-vertical",
    "flip_horizontal": "flip-horizontal",
    "flip-horizontal": "flip-horizontal",
    "flip_vertical": "flip-vertical",
    "flip-vertical": "flip-vertical",

    # Document
    "save_as": "save-as",
    "save-as": "save-as",
    "new_canvas": "new",
    "new-canvas": "new",
    "new_document": "new",
    "new-document": "new",
    "open_image": "open",
    "open-image": "open",
    "save_image": "save",
    "save-image": "save",
    "export_image": "export",
    "export-image": "export",

    # Adjustments & Filters
    "adjustments": "adjust",
    "filters": "filter",

    # Layers
    "add_layer": "layer-add",
    "add-layer": "layer-add",
    "new_layer": "layer-add",
    "new-layer": "layer-add",
    "layer_add": "layer-add",
    "layer-add": "layer-add",
    "duplicate_layer": "layer-duplicate",
    "duplicate-layer": "layer-duplicate",
    "dup_layer": "layer-duplicate",
    "dup-layer": "layer-duplicate",
    "layer_duplicate": "layer-duplicate",
    "layer-duplicate": "layer-duplicate",
    "delete_layer": "layer-delete",
    "delete-layer": "layer-delete",
    "del_layer": "layer-delete",
    "del-layer": "layer-delete",
    "remove_layer": "layer-delete",
    "remove-layer": "layer-delete",
    "layer_delete": "layer-delete",
    "layer-delete": "layer-delete",
    "move_up": "layer-up",
    "move-up": "layer-up",
    "layer_up": "layer-up",
    "layer-up": "layer-up",
    "move_down": "layer-down",
    "move-down": "layer-down",
    "layer_down": "layer-down",
    "layer-down": "layer-down",
    "merge_down": "layer-merge",
    "merge-down": "layer-merge",
    "layer_merge": "layer-merge",
    "layer-merge": "layer-merge",
    "layer-visible": "eye",
    "layer_visible": "eye",
    "visible": "eye",
    "visibility": "eye",
    "eye_open": "eye",
    "eye-open": "eye",
    "layer-hidden": "eye-off",
    "layer_hidden": "eye-off",
    "hidden": "eye-off",
    "eye_closed": "eye-off",
    "eye-closed": "eye-off",

    # Tools
    "tool_move": "move",
    "tool-move": "move",
    "hand": "move",
    "pan": "move",
    "tool_hand": "move",
    "tool-hand": "move",
    "tool_pan": "move",
    "tool-pan": "move",
    "tool_crop": "crop",
    "tool-crop": "crop",
    "tool_brush": "brush",
    "tool-brush": "brush",
    "paint": "brush",
    "tool_paint": "brush",
    "tool-paint": "brush",
    "tool_eyedropper": "eyedropper",
    "tool-eyedropper": "eyedropper",
    "dropper": "eyedropper",
    "tool_dropper": "eyedropper",
    "tool-dropper": "eyedropper",

    # Help, Info, Themes, Settings
    "properties": "info",
    "file_info": "info",
    "help_about": "info",
    "shortcut": "shortcuts",
    "help_shortcuts": "shortcuts",
    "palette": "shortcuts",
    "command_palette": "shortcuts",
    "command-palette": "shortcuts",

    # Studio, Chat & Action Controls
    "plus": "add",
    "add_preset": "add",
    "new_chat": "add",
    "edit": "rename",
    "pencil": "rename",
    "trash": "layer-delete",
    "delete": "layer-delete",
    "remove": "layer-delete",
    "broom": "clear",
    "clear_chat": "clear",
    "capabilities": "help",
    "sparkles": "help",
    "question": "help",
    "paperclip": "attach",
    "attachment": "attach",
    "paper_plane": "send",
    "confirm": "check",
    "apply": "check",
    "cancel": "close",
    "dismiss": "close",
    "refresh": "reset",
    "retry": "reset",
    "regenerate": "reset",
    "swap_colors": "swap",
    "more": "more-vertical",
    "more_options": "more-vertical",
    "model": "provider",
    "ai": "provider",
    "cpu": "provider",
}


def clear_icon_cache() -> None:
    """Clear cached QIcon instances when theme changes."""
    _ICON_CACHE.clear()


def _make_tint(color: QColor, alpha: int = 38) -> QColor:
    c = QColor(color)
    c.setAlpha(max(0, min(255, int(alpha * (color.alpha() / 255.0)))))
    return c


def _draw_arrowhead(painter: QPainter, tip: QPointF, dx: float, dy: float, length: float = 3.2, half_width: float = 2.4) -> None:
    """Draw a balanced vector chevron arrowhead pointing along normalized (dx, dy)."""
    mag = math.hypot(dx, dy) or 1.0
    ux, uy = dx / mag, dy / mag
    nx, ny = -uy, ux
    bx, by = tip.x() - ux * length, tip.y() - uy * length
    path = QPainterPath()
    path.moveTo(bx + nx * half_width, by + ny * half_width)
    path.lineTo(tip)
    path.lineTo(bx - nx * half_width, by - ny * half_width)
    painter.drawPath(path)


def _draw_canonical_vector(painter: QPainter, canonical_name: str, base_color: QColor, raw_name: str) -> None:
    """
    Draw vector glyph on a normalized 24x24 optical grid (safe margin 3.5..20.5, center 12,12).
    """
    stroke_w = 1.9
    pen = QPen(base_color)
    pen.setWidthF(stroke_w)
    pen.setCapStyle(Qt.RoundCap)
    pen.setJoinStyle(Qt.RoundJoin)
    painter.setPen(pen)
    painter.setBrush(Qt.NoBrush)

    tint_soft = _make_tint(base_color, 34)
    tint_mid = _make_tint(base_color, 58)

    # 1. Document & File Actions
    if canonical_name == "new":
        sheet = QPainterPath()
        sheet.moveTo(5.0, 3.0)
        sheet.lineTo(14.0, 3.0)
        sheet.lineTo(19.0, 8.0)
        sheet.lineTo(19.0, 21.0)
        sheet.lineTo(5.0, 21.0)
        sheet.closeSubpath()
        painter.fillPath(sheet, tint_soft)
        painter.drawPath(sheet)

        fold = QPainterPath()
        fold.moveTo(14.0, 3.0)
        fold.lineTo(14.0, 8.0)
        fold.lineTo(19.0, 8.0)
        painter.drawPath(fold)

        # Clean centered plus mark
        painter.drawLine(QPointF(9.2, 14.5), QPointF(14.8, 14.5))
        painter.drawLine(QPointF(12.0, 11.7), QPointF(12.0, 17.3))

    elif canonical_name == "open":
        back = QPainterPath()
        back.moveTo(3.2, 5.5)
        back.lineTo(9.4, 5.5)
        back.lineTo(11.3, 7.6)
        back.lineTo(19.8, 7.6)
        back.lineTo(19.8, 10.6)
        back.lineTo(3.2, 10.6)
        back.closeSubpath()
        painter.fillPath(back, tint_soft)
        painter.drawPath(back)

        front = QPainterPath()
        front.moveTo(3.2, 10.6)
        front.lineTo(20.8, 10.6)
        front.lineTo(19.0, 19.2)
        front.lineTo(4.6, 19.2)
        front.closeSubpath()
        painter.fillPath(front, tint_mid)
        painter.drawPath(front)

    elif canonical_name == "save":
        body = QPainterPath()
        body.moveTo(4.2, 3.6)
        body.lineTo(16.2, 3.6)
        body.lineTo(19.8, 7.2)
        body.lineTo(19.8, 19.8)
        body.lineTo(4.2, 19.8)
        body.closeSubpath()
        painter.fillPath(body, tint_soft)
        painter.drawPath(body)

        # Top metal shutter
        shutter = QRectF(7.4, 3.6, 7.2, 5.0)
        painter.fillRect(shutter, tint_mid)
        painter.drawRect(shutter)
        # Bottom label card
        painter.drawRoundedRect(QRectF(7.0, 13.0, 10.0, 6.8), 1.0, 1.0)

    elif canonical_name == "save-as":
        body = QPainterPath()
        body.moveTo(4.0, 3.6)
        body.lineTo(15.2, 3.6)
        body.lineTo(18.6, 7.0)
        body.lineTo(18.6, 12.0)
        body.moveTo(11.6, 19.4)
        body.lineTo(4.0, 19.4)
        body.lineTo(4.0, 3.6)
        painter.drawPath(body)
        painter.drawRect(QRectF(7.0, 3.6, 6.4, 4.4))
        # Plus badge
        painter.drawLine(QPointF(14.5, 17.2), QPointF(20.5, 17.2))
        painter.drawLine(QPointF(17.5, 14.2), QPointF(17.5, 20.2))

    elif canonical_name == "export":
        tray = QPainterPath()
        tray.moveTo(4.2, 14.2)
        tray.lineTo(4.2, 19.4)
        tray.lineTo(19.8, 19.4)
        tray.lineTo(19.8, 14.2)
        painter.drawPath(tray)
        painter.drawLine(QPointF(12.0, 15.2), QPointF(12.0, 4.6))
        _draw_arrowhead(painter, QPointF(12.0, 4.6), 0.0, -1.0, length=4.2, half_width=3.8)

    # 2. History Actions
    elif canonical_name == "undo":
        arc = QPainterPath()
        arc.moveTo(5.2, 9.6)
        arc.lineTo(13.6, 9.6)
        arc.cubicTo(17.4, 9.6, 19.2, 11.7, 19.2, 14.4)
        arc.cubicTo(19.2, 17.2, 17.2, 19.0, 13.8, 19.0)
        arc.lineTo(8.5, 19.0)
        painter.drawPath(arc)
        _draw_arrowhead(painter, QPointF(4.6, 9.6), -1.0, 0.0, length=4.0, half_width=3.6)

    elif canonical_name == "redo":
        arc = QPainterPath()
        arc.moveTo(18.8, 9.6)
        arc.lineTo(10.4, 9.6)
        arc.cubicTo(6.6, 9.6, 4.8, 11.7, 4.8, 14.4)
        arc.cubicTo(4.8, 17.2, 6.8, 19.0, 10.2, 19.0)
        arc.lineTo(15.5, 19.0)
        painter.drawPath(arc)
        _draw_arrowhead(painter, QPointF(19.4, 9.6), 1.0, 0.0, length=4.0, half_width=3.6)

    # 3. Geometry & Transformations
    elif canonical_name == "crop":
        # Two crisp interlocking L-brackets with clean overhangs
        painter.drawLine(QPointF(3.5, 7.2), QPointF(16.8, 7.2))
        painter.drawLine(QPointF(16.8, 7.2), QPointF(16.8, 20.5))
        painter.drawLine(QPointF(7.2, 3.5), QPointF(7.2, 16.8))
        painter.drawLine(QPointF(7.2, 16.8), QPointF(20.5, 16.8))
        painter.fillRect(QRectF(8.2, 8.2, 7.6, 7.6), tint_soft)

    elif canonical_name == "resize":
        frame = QRectF(4.0, 4.0, 16.0, 16.0)
        painter.fillRect(frame, tint_soft)
        painter.drawRoundedRect(frame, 2.2, 2.2)
        painter.drawLine(QPointF(8.0, 16.0), QPointF(16.0, 8.0))
        _draw_arrowhead(painter, QPointF(16.5, 7.5), 1.0, -1.0, length=3.4, half_width=2.6)
        _draw_arrowhead(painter, QPointF(7.5, 16.5), -1.0, 1.0, length=3.4, half_width=2.6)

    elif canonical_name in ("rotate-ccw", "rotate_ccw", "rot-ccw", "rot_ccw", "rotate-left"):
        rect = QRectF(4.8, 4.8, 14.4, 14.4)
        painter.drawArc(rect, 130 * 16, -265 * 16)
        _draw_arrowhead(painter, QPointF(6.8, 6.2), -0.9, 0.45, length=3.6, half_width=3.0)

    elif canonical_name in ("rotate-cw", "rotate_cw", "rot-cw", "rot_cw", "rotate-right"):
        rect = QRectF(4.8, 4.8, 14.4, 14.4)
        painter.drawArc(rect, 50 * 16, 265 * 16)
        _draw_arrowhead(painter, QPointF(17.2, 6.2), 0.9, 0.45, length=3.6, half_width=3.0)

    elif canonical_name in ("rotate-180", "rotate_180", "rot-180", "rot_180"):
        rect = QRectF(4.8, 5.2, 14.4, 14.4)
        painter.drawArc(rect, 20 * 16, -200 * 16)
        _draw_arrowhead(painter, QPointF(5.0, 13.8), -0.2, -1.0, length=3.4, half_width=2.8)

    elif canonical_name in ("flip-horizontal", "flip_horizontal", "flip-h", "flip_h"):
        axis_pen = QPen(base_color)
        axis_pen.setWidthF(1.6)
        axis_pen.setStyle(Qt.DashLine)
        axis_pen.setCapStyle(Qt.RoundCap)
        painter.setPen(axis_pen)
        painter.drawLine(QPointF(12.0, 3.6), QPointF(12.0, 20.4))
        painter.setPen(pen)

        left_tri = QPainterPath()
        left_tri.moveTo(9.2, 6.0)
        left_tri.lineTo(3.8, 12.0)
        left_tri.lineTo(9.2, 18.0)
        left_tri.closeSubpath()
        painter.fillPath(left_tri, tint_mid)
        painter.drawPath(left_tri)

        right_tri = QPainterPath()
        right_tri.moveTo(14.8, 6.0)
        right_tri.lineTo(20.2, 12.0)
        right_tri.lineTo(14.8, 18.0)
        right_tri.closeSubpath()
        painter.drawPath(right_tri)

    elif canonical_name in ("flip-vertical", "flip_vertical", "flip-v", "flip_v"):
        axis_pen = QPen(base_color)
        axis_pen.setWidthF(1.6)
        axis_pen.setStyle(Qt.DashLine)
        axis_pen.setCapStyle(Qt.RoundCap)
        painter.setPen(axis_pen)
        painter.drawLine(QPointF(3.6, 12.0), QPointF(20.4, 12.0))
        painter.setPen(pen)

        top_tri = QPainterPath()
        top_tri.moveTo(6.0, 9.2)
        top_tri.lineTo(12.0, 3.8)
        top_tri.lineTo(18.0, 9.2)
        top_tri.closeSubpath()
        painter.fillPath(top_tri, tint_mid)
        painter.drawPath(top_tri)

        bot_tri = QPainterPath()
        bot_tri.moveTo(6.0, 14.8)
        bot_tri.lineTo(12.0, 20.2)
        bot_tri.lineTo(18.0, 14.8)
        bot_tri.closeSubpath()
        painter.drawPath(bot_tri)

    # 4. Adjustments & Filters
    elif canonical_name == "adjust":
        rows = [(6.2, 9.0), (12.0, 15.6), (17.8, 10.8)]
        for y, knob_x in rows:
            painter.drawLine(QPointF(4.0, y), QPointF(knob_x - 2.3, y))
            painter.drawLine(QPointF(knob_x + 2.3, y), QPointF(20.0, y))
            painter.setBrush(tint_mid)
            painter.drawEllipse(QPointF(knob_x, y), 2.3, 2.3)
        painter.setBrush(Qt.NoBrush)

    elif canonical_name == "filter":
        # Magic wand + crisp primary sparkle
        painter.drawLine(QPointF(4.4, 19.6), QPointF(14.8, 9.2))
        painter.drawLine(QPointF(12.4, 11.6), QPointF(14.8, 9.2))
        # Main 4-point star
        star = QPainterPath()
        cx, cy, r, ir = 16.5, 6.8, 3.6, 1.1
        star.moveTo(cx, cy - r)
        star.quadTo(cx + ir, cy - ir, cx + r, cy)
        star.quadTo(cx + ir, cy + ir, cx, cy + r)
        star.quadTo(cx - ir, cy + ir, cx - r, cy)
        star.quadTo(cx - ir, cy - ir, cx, cy - r)
        painter.fillPath(star, tint_mid)
        painter.drawPath(star)
        # Secondary mini sparkle
        painter.drawLine(QPointF(17.5, 14.4), QPointF(20.3, 14.4))
        painter.drawLine(QPointF(18.9, 13.0), QPointF(18.9, 15.8))

    elif canonical_name == "compare":
        outer = QRectF(4.0, 4.4, 16.0, 15.2)
        left_half = QRectF(4.0, 4.4, 8.0, 15.2)
        painter.fillRect(left_half, tint_soft)
        painter.drawRoundedRect(outer, 2.4, 2.4)
        painter.drawLine(QPointF(12.0, 3.0), QPointF(12.0, 21.0))
        painter.setBrush(QBrush(base_color))
        painter.drawEllipse(QPointF(12.0, 12.0), 1.6, 1.6)
        painter.setBrush(Qt.NoBrush)

    # 5. Zoom & View Controls
    elif canonical_name in ("zoom-in", "zoom_in"):
        cx, cy, r = 10.6, 10.6, 6.2
        painter.setBrush(tint_soft)
        painter.drawEllipse(QPointF(cx, cy), r, r)
        painter.setBrush(Qt.NoBrush)
        hx = cx + r * 0.707
        hy = cy + r * 0.707
        painter.drawLine(QPointF(hx, hy), QPointF(20.0, 20.0))
        painter.drawLine(QPointF(cx - 2.8, cy), QPointF(cx + 2.8, cy))
        painter.drawLine(QPointF(cx, cy - 2.8), QPointF(cx, cy + 2.8))

    elif canonical_name in ("zoom-out", "zoom_out"):
        cx, cy, r = 10.6, 10.6, 6.2
        painter.setBrush(tint_soft)
        painter.drawEllipse(QPointF(cx, cy), r, r)
        painter.setBrush(Qt.NoBrush)
        hx = cx + r * 0.707
        hy = cy + r * 0.707
        painter.drawLine(QPointF(hx, hy), QPointF(20.0, 20.0))
        painter.drawLine(QPointF(cx - 2.8, cy), QPointF(cx + 2.8, cy))

    elif canonical_name in ("zoom-fit", "zoom_fit", "fit"):
        d = 4.2
        # 4 corner brackets + clean inner frame
        for x0, y0, sx, sy in [(4.0, 4.0, 1, 1), (20.0, 4.0, -1, 1), (4.0, 20.0, 1, -1), (20.0, 20.0, -1, -1)]:
            painter.drawLine(QPointF(x0, y0 + sy * d), QPointF(x0, y0))
            painter.drawLine(QPointF(x0, y0), QPointF(x0 + sx * d, y0))
        inner = QRectF(8.4, 8.4, 7.2, 7.2)
        painter.fillRect(inner, tint_mid)
        painter.drawRoundedRect(inner, 1.2, 1.2)

    elif canonical_name in ("zoom-actual", "zoom_actual", "actual"):
        box = QRectF(3.6, 4.6, 16.8, 14.8)
        painter.fillRect(box, tint_soft)
        painter.drawRoundedRect(box, 2.4, 2.4)
        # Draw crisp vector "1:1" so scaling across 1x/2x/3x is always aligned & sharp
        vpen = QPen(base_color)
        vpen.setWidthF(1.75)
        vpen.setCapStyle(Qt.RoundCap)
        vpen.setJoinStyle(Qt.RoundJoin)
        painter.setPen(vpen)
        # Left "1"
        painter.drawLine(QPointF(6.8, 10.0), QPointF(8.1, 8.8))
        painter.drawLine(QPointF(8.1, 8.8), QPointF(8.1, 15.2))
        # Colon ":"
        painter.setBrush(QBrush(base_color))
        painter.setPen(Qt.NoPen)
        painter.drawEllipse(QPointF(12.0, 10.4), 1.0, 1.0)
        painter.drawEllipse(QPointF(12.0, 13.8), 1.0, 1.0)
        # Right "1"
        painter.setBrush(Qt.NoBrush)
        painter.setPen(vpen)
        painter.drawLine(QPointF(14.7, 10.0), QPointF(16.0, 8.8))
        painter.drawLine(QPointF(16.0, 8.8), QPointF(16.0, 15.2))
        painter.setPen(pen)

    # 6. Interactive Tools
    elif canonical_name == "brush":
        # Sculpted artist brush: diagonal handle, ferrule collar, and curved bristle tip
        shaft = QPainterPath()
        shaft.moveTo(9.8, 12.2)
        shaft.lineTo(17.8, 4.2)
        shaft.lineTo(19.8, 6.2)
        shaft.lineTo(11.8, 14.2)
        shaft.closeSubpath()
        painter.fillPath(shaft, tint_soft)
        painter.drawPath(shaft)

        tip = QPainterPath()
        tip.moveTo(9.8, 12.2)
        tip.lineTo(11.8, 14.2)
        tip.cubicTo(11.2, 17.6, 8.4, 19.6, 4.2, 19.8)
        tip.cubicTo(5.0, 16.0, 7.2, 13.0, 9.8, 12.2)
        tip.closeSubpath()
        painter.fillPath(tip, tint_mid)
        painter.drawPath(tip)

    elif canonical_name == "eyedropper":
        # Crisp diagonal dropper: bulb + collar + tapered pipette
        bulb = QPainterPath()
        bulb.moveTo(14.0, 7.6)
        bulb.lineTo(16.8, 4.8)
        bulb.cubicTo(18.0, 3.6, 19.6, 4.4, 19.6, 5.4)
        bulb.cubicTo(19.6, 6.4, 19.2, 7.2, 18.4, 8.0)
        bulb.lineTo(16.4, 10.0)
        bulb.closeSubpath()
        painter.fillPath(bulb, tint_mid)
        painter.drawPath(bulb)

        # Collar bar
        painter.drawLine(QPointF(12.8, 6.4), QPointF(17.6, 11.2))
        # Tapered tube
        tube = QPainterPath()
        tube.moveTo(13.8, 7.8)
        tube.lineTo(6.6, 15.0)
        tube.lineTo(4.4, 19.6)
        tube.lineTo(9.0, 17.4)
        tube.lineTo(16.2, 10.2)
        painter.fillPath(tube, tint_soft)
        painter.drawPath(tube)

    elif canonical_name == "move":
        painter.drawLine(QPointF(3.6, 12.0), QPointF(20.4, 12.0))
        painter.drawLine(QPointF(12.0, 3.6), QPointF(12.0, 20.4))
        _draw_arrowhead(painter, QPointF(3.5, 12.0), -1.0, 0.0, length=2.8, half_width=2.5)
        _draw_arrowhead(painter, QPointF(20.5, 12.0), 1.0, 0.0, length=2.8, half_width=2.5)
        _draw_arrowhead(painter, QPointF(12.0, 3.5), 0.0, -1.0, length=2.8, half_width=2.5)
        _draw_arrowhead(painter, QPointF(12.0, 20.5), 0.0, 1.0, length=2.8, half_width=2.5)

    # 7. Layer Management Icons
    elif canonical_name == "layers":
        top_poly = QPainterPath()
        top_poly.moveTo(12.0, 3.8)
        top_poly.lineTo(20.2, 8.0)
        top_poly.lineTo(12.0, 12.2)
        top_poly.lineTo(3.8, 8.0)
        top_poly.closeSubpath()
        painter.fillPath(top_poly, tint_mid)
        painter.drawPath(top_poly)

        for y_off in (4.2, 8.4):
            seg = QPainterPath()
            seg.moveTo(3.8, 8.0 + y_off)
            seg.lineTo(12.0, 12.2 + y_off)
            seg.lineTo(20.2, 8.0 + y_off)
            painter.drawPath(seg)

    elif canonical_name in ("layer-add", "add_layer"):
        sheet = QRectF(4.2, 4.2, 11.4, 11.4)
        painter.fillRect(sheet, tint_soft)
        painter.drawRoundedRect(sheet, 1.8, 1.8)
        painter.drawLine(QPointF(14.5, 17.6), QPointF(20.5, 17.6))
        painter.drawLine(QPointF(17.5, 14.6), QPointF(17.5, 20.6))

    elif canonical_name in ("layer-duplicate", "duplicate_layer"):
        back = QPainterPath()
        back.moveTo(8.5, 7.6)
        back.lineTo(8.5, 4.2)
        back.lineTo(19.8, 4.2)
        back.lineTo(19.8, 15.5)
        back.lineTo(16.4, 15.5)
        painter.drawPath(back)
        front = QRectF(4.2, 8.5, 11.3, 11.3)
        painter.fillRect(front, tint_soft)
        painter.drawRoundedRect(front, 1.8, 1.8)

    elif canonical_name in ("layer-delete", "delete_layer"):
        painter.drawLine(QPointF(4.6, 6.8), QPointF(19.4, 6.8))
        painter.drawLine(QPointF(9.4, 4.2), QPointF(14.6, 4.2))
        can = QPainterPath()
        can.moveTo(6.6, 6.8)
        can.lineTo(7.4, 19.6)
        can.lineTo(16.6, 19.6)
        can.lineTo(17.4, 6.8)
        painter.fillPath(can, tint_soft)
        painter.drawPath(can)
        painter.drawLine(QPointF(10.2, 10.2), QPointF(10.2, 16.4))
        painter.drawLine(QPointF(13.8, 10.2), QPointF(13.8, 16.4))

    elif canonical_name in ("eye", "layer-visible"):
        # Symmetrical eye almond centered strictly at (12, 12)
        eye = QPainterPath()
        eye.moveTo(3.2, 12.0)
        eye.quadTo(12.0, 4.4, 20.8, 12.0)
        eye.quadTo(12.0, 19.6, 3.2, 12.0)
        painter.fillPath(eye, tint_soft)
        painter.drawPath(eye)
        painter.setBrush(QBrush(base_color))
        painter.drawEllipse(QPointF(12.0, 12.0), 2.5, 2.5)
        painter.setBrush(Qt.NoBrush)

    elif canonical_name in ("eye-off", "layer-hidden"):
        # Identical outer eye contour centered at (12, 12) so toggle stays stationary
        eye = QPainterPath()
        eye.moveTo(3.2, 12.0)
        eye.quadTo(12.0, 4.4, 20.8, 12.0)
        eye.quadTo(12.0, 19.6, 3.2, 12.0)
        painter.drawPath(eye)
        painter.drawEllipse(QPointF(12.0, 12.0), 2.2, 2.2)
        painter.drawLine(QPointF(4.8, 19.2), QPointF(19.2, 4.8))

    elif canonical_name in ("layer-up", "move_up"):
        painter.drawLine(QPointF(12.0, 19.2), QPointF(12.0, 5.2))
        _draw_arrowhead(painter, QPointF(12.0, 4.8), 0.0, -1.0, length=4.6, half_width=4.4)

    elif canonical_name in ("layer-down", "move_down"):
        painter.drawLine(QPointF(12.0, 4.8), QPointF(12.0, 18.8))
        _draw_arrowhead(painter, QPointF(12.0, 19.2), 0.0, 1.0, length=4.6, half_width=4.4)

    elif canonical_name in ("layer-merge", "merge_down"):
        painter.drawLine(QPointF(4.6, 5.6), QPointF(19.4, 5.6))
        painter.drawLine(QPointF(4.6, 18.4), QPointF(19.4, 18.4))
        painter.drawLine(QPointF(12.0, 8.0), QPointF(12.0, 15.6))
        _draw_arrowhead(painter, QPointF(12.0, 15.6), 0.0, 1.0, length=3.2, half_width=3.0)

    # 8. Help, Info, Themes, Settings & App Icons
    elif canonical_name == "info":
        painter.setBrush(tint_soft)
        painter.drawEllipse(QPointF(12.0, 12.0), 8.2, 8.2)
        painter.setBrush(QBrush(base_color))
        painter.setPen(Qt.NoPen)
        painter.drawEllipse(QPointF(12.0, 8.0), 1.15, 1.15)
        painter.setBrush(Qt.NoBrush)
        painter.setPen(pen)
        painter.drawLine(QPointF(12.0, 11.2), QPointF(12.0, 16.4))

    elif canonical_name == "theme":
        painter.drawEllipse(QPointF(12.0, 12.0), 8.2, 8.2)
        half = QPainterPath()
        half.moveTo(12.0, 3.8)
        half.arcTo(QRectF(3.8, 3.8, 16.4, 16.4), 90, -180)
        half.closeSubpath()
        painter.fillPath(half, QBrush(base_color))

    elif canonical_name == "shortcuts":
        kbd = QRectF(3.4, 6.0, 17.2, 12.0)
        painter.fillRect(kbd, tint_soft)
        painter.drawRoundedRect(kbd, 2.4, 2.4)
        for kx in (6.6, 10.6, 14.6):
            painter.drawLine(QPointF(kx, 10.0), QPointF(kx + 2.2, 10.0))
        painter.drawLine(QPointF(7.6, 14.2), QPointF(16.4, 14.2))

    elif canonical_name == "settings":
        cx, cy = 12.0, 12.0
        painter.setBrush(tint_soft)
        painter.drawEllipse(QPointF(cx, cy), 5.2, 5.2)
        painter.setBrush(Qt.NoBrush)
        painter.drawEllipse(QPointF(cx, cy), 2.3, 2.3)
        for i in range(6):
            ang = i * (math.pi / 3.0)
            x1 = cx + 5.6 * math.cos(ang)
            y1 = cy + 5.6 * math.sin(ang)
            x2 = cx + 8.6 * math.cos(ang)
            y2 = cy + 8.6 * math.sin(ang)
            painter.drawLine(QPointF(x1, y1), QPointF(x2, y2))

    elif canonical_name == "provider":
        chip = QRectF(6.5, 6.5, 11.0, 11.0)
        painter.fillRect(chip, tint_mid)
        painter.drawRoundedRect(chip, 2.2, 2.2)
        painter.drawEllipse(QPointF(12.0, 12.0), 2.1, 2.1)
        for pos in (9.2, 14.8):
            painter.drawLine(QPointF(pos, 3.6), QPointF(pos, 6.5))
            painter.drawLine(QPointF(pos, 17.5), QPointF(pos, 20.4))
            painter.drawLine(QPointF(3.6, pos), QPointF(6.5, pos))
            painter.drawLine(QPointF(17.5, pos), QPointF(20.4, pos))

    elif canonical_name == "logo":
        cx, cy = 12.0, 12.0
        painter.setBrush(QBrush(QColor("#0284c7")))
        logo_pen = QPen(QColor("#38bdf8"))
        logo_pen.setWidthF(2.0)
        logo_pen.setCapStyle(Qt.RoundCap)
        painter.setPen(logo_pen)
        painter.drawEllipse(QPointF(cx, cy), 4.8, 4.8)
        for i in range(8):
            ang = i * (2.0 * math.pi / 8.0)
            x1 = cx + 6.8 * math.cos(ang)
            y1 = cy + 6.8 * math.sin(ang)
            x2 = cx + 10.4 * math.cos(ang)
            y2 = cy + 10.4 * math.sin(ang)
            painter.drawLine(QPointF(x1, y1), QPointF(x2, y2))

    elif canonical_name == "add":
        painter.drawLine(QPointF(5.5, 12.0), QPointF(18.5, 12.0))
        painter.drawLine(QPointF(12.0, 5.5), QPointF(12.0, 18.5))

    elif canonical_name == "rename":
        pencil = QPainterPath()
        pencil.moveTo(4.6, 19.4)
        pencil.lineTo(5.6, 14.6)
        pencil.lineTo(15.6, 4.6)
        pencil.lineTo(19.4, 8.4)
        pencil.lineTo(9.4, 18.4)
        pencil.closeSubpath()
        painter.fillPath(pencil, tint_soft)
        painter.drawPath(pencil)
        painter.drawLine(QPointF(13.8, 6.4), QPointF(17.6, 10.2))

    elif canonical_name == "clear":
        painter.drawLine(QPointF(4.2, 6.8), QPointF(17.2, 6.8))
        painter.drawLine(QPointF(4.2, 12.0), QPointF(14.0, 12.0))
        painter.drawLine(QPointF(4.2, 17.2), QPointF(11.4, 17.2))
        painter.drawLine(QPointF(14.8, 14.8), QPointF(19.8, 19.8))
        painter.drawLine(QPointF(19.8, 14.8), QPointF(14.8, 19.8))

    elif canonical_name == "help":
        cx, cy, r, ir = 11.2, 12.6, 6.8, 2.2
        star = QPainterPath()
        star.moveTo(cx, cy - r)
        star.quadTo(cx + ir, cy - ir, cx + r, cy)
        star.quadTo(cx + ir, cy + ir, cx, cy + r)
        star.quadTo(cx - ir, cy + ir, cx - r, cy)
        star.quadTo(cx - ir, cy - ir, cx, cy - r)
        painter.fillPath(star, tint_soft)
        painter.drawPath(star)
        painter.drawLine(QPointF(16.2, 5.8), QPointF(20.6, 5.8))
        painter.drawLine(QPointF(18.4, 3.6), QPointF(18.4, 8.0))

    elif canonical_name == "attach":
        clip = QPainterPath()
        clip.moveTo(15.8, 8.2)
        clip.lineTo(15.8, 15.8)
        clip.arcTo(QRectF(8.2, 12.0, 7.6, 7.6), 0, -180)
        clip.lineTo(8.2, 7.4)
        clip.arcTo(QRectF(8.2, 4.4, 5.4, 5.4), 180, -180)
        clip.lineTo(13.6, 15.0)
        painter.drawPath(clip)

    elif canonical_name == "send":
        plane = QPainterPath()
        plane.moveTo(4.0, 5.2)
        plane.lineTo(20.4, 12.0)
        plane.lineTo(4.0, 18.8)
        plane.lineTo(7.4, 12.0)
        plane.closeSubpath()
        painter.fillPath(plane, tint_mid)
        painter.drawPath(plane)
        painter.drawLine(QPointF(7.4, 12.0), QPointF(15.5, 12.0))

    elif canonical_name == "check":
        path = QPainterPath()
        path.moveTo(5.0, 12.4)
        path.lineTo(9.8, 17.4)
        path.lineTo(19.2, 7.0)
        painter.drawPath(path)

    elif canonical_name == "close":
        painter.drawLine(QPointF(6.0, 6.0), QPointF(18.0, 18.0))
        painter.drawLine(QPointF(18.0, 6.0), QPointF(6.0, 18.0))

    elif canonical_name == "reset":
        rect = QRectF(4.8, 4.8, 14.4, 14.4)
        painter.drawArc(rect, 35 * 16, 275 * 16)
        _draw_arrowhead(painter, QPointF(7.2, 7.0), -0.7, 0.7, length=3.2, half_width=2.6)

    elif canonical_name == "swap":
        painter.drawLine(QPointF(4.6, 8.4), QPointF(19.4, 8.4))
        _draw_arrowhead(painter, QPointF(19.4, 8.4), 1.0, 0.0, length=3.0, half_width=2.5)
        painter.drawLine(QPointF(4.6, 15.6), QPointF(19.4, 15.6))
        _draw_arrowhead(painter, QPointF(4.6, 15.6), -1.0, 0.0, length=3.0, half_width=2.5)

    elif canonical_name == "more-vertical":
        painter.setBrush(QBrush(base_color))
        painter.setPen(Qt.NoPen)
        for cy in (6.2, 12.0, 17.8):
            painter.drawEllipse(QPointF(12.0, cy), 1.65, 1.65)

    elif canonical_name == "chevron-down":
        path = QPainterPath()
        path.moveTo(6.2, 9.2)
        path.lineTo(12.0, 15.0)
        path.lineTo(17.8, 9.2)
        painter.drawPath(path)

    elif canonical_name == "chevron-right":
        path = QPainterPath()
        path.moveTo(9.2, 6.2)
        path.lineTo(15.0, 12.0)
        path.lineTo(9.2, 17.8)
        painter.drawPath(path)

    elif canonical_name == "chevron-left":
        path = QPainterPath()
        path.moveTo(14.8, 6.2)
        path.lineTo(9.0, 12.0)
        path.lineTo(14.8, 17.8)
        painter.drawPath(path)

    else:
        if canonical_name not in _WARNED_MISSING_ICONS:
            _WARNED_MISSING_ICONS.add(canonical_name)
            logger.warning(f"[Parto Icon Warning] Missing icon '{raw_name}' (canonical: '{canonical_name}')")
        box = QRectF(4.5, 4.5, 15.0, 15.0)
        pen.setStyle(Qt.DashLine)
        painter.setPen(pen)
        painter.drawRoundedRect(box, 2.8, 2.8)
        pen.setStyle(Qt.SolidLine)
        painter.setPen(pen)
        painter.drawEllipse(QPointF(12.0, 12.0), 1.4, 1.4)


def _render_scaled_pixmap(
    canonical_name: str,
    raw_name: str,
    size: int,
    scale: float,
    color: QColor,
) -> QPixmap:
    pixel_dim = max(1, int(round(size * scale)))
    pixmap = QPixmap(pixel_dim, pixel_dim)
    pixmap.setDevicePixelRatio(scale)
    pixmap.fill(Qt.transparent)

    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing, True)
    painter.setRenderHint(QPainter.SmoothPixmapTransform, True)
    painter.scale(float(size) / 24.0, float(size) / 24.0)
    _draw_canonical_vector(painter, canonical_name, color, raw_name)
    painter.end()
    return pixmap


def get_parto_icon(name: str, color_hex: str = "#e0e0e0", size: int = 24) -> QIcon:
    """
    Generate or retrieve cached crisp, HiDPI multi-scale vector icons.
    Populates 1x, 2x, and 3x pixmaps for both Normal and Disabled icon modes.
    """
    raw_name = name.lower().strip()
    aliased = ICON_ALIASES.get(raw_name, raw_name)
    canonical_name = aliased.replace("_", "-")
    canonical_name = ICON_ALIASES.get(canonical_name, canonical_name)

    cache_key = (canonical_name, color_hex, size)
    if cache_key in _ICON_CACHE:
        return _ICON_CACHE[cache_key]

    normal_color = QColor(color_hex)
    disabled_color = QColor(color_hex)
    disabled_color.setAlpha(max(45, int(normal_color.alpha() * 0.36)))

    icon = QIcon()
    for scale in _HIDPI_SCALES:
        icon.addPixmap(
            _render_scaled_pixmap(canonical_name, raw_name, size, scale, normal_color),
            QIcon.Mode.Normal,
            QIcon.State.Off,
        )
        icon.addPixmap(
            _render_scaled_pixmap(canonical_name, raw_name, size, scale, disabled_color),
            QIcon.Mode.Disabled,
            QIcon.State.Off,
        )

    _ICON_CACHE[cache_key] = icon
    return icon
