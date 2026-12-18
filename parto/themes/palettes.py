# parto/themes/palettes.py
"""
Parto v0.3.0 - Theme Palettes and Dynamic QSS Generator
Author: Ali Kamrani (MRThugh)
"""

from typing import Dict, Any, Optional
import os
import sys
import tempfile

_ASSET_CACHE_DIR: Optional[str] = None


def _ensure_svg_file(path: str, svg_content: str) -> bool:
    if os.path.exists(path):
        return True
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(svg_content)
        return True
    except OSError:
        return False


def _get_fallback_asset_dir() -> str:
    """Return a writable per-user temporary directory for fallback SVG theme assets."""
    if hasattr(os, "getuid"):
        folder_name = f"parto_assets_{os.getuid()}"
    else:
        folder_name = "parto_assets"
    return os.path.join(tempfile.gettempdir(), folder_name)


def _get_asset_cache_dir() -> str:
    global _ASSET_CACHE_DIR
    if _ASSET_CACHE_DIR is None:
        candidates = []
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            candidates.append(os.path.join(meipass, "parto", "resources", "assets"))
            candidates.append(os.path.join(meipass, "resources", "assets"))
        if getattr(sys, "frozen", False):
            exe_dir = os.path.dirname(os.path.abspath(sys.executable))
            candidates.append(os.path.join(exe_dir, "parto", "resources", "assets"))
        source_base = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "resources", "assets"))
        candidates.append(source_base)

        for candidate in candidates:
            if os.path.isdir(candidate):
                _ASSET_CACHE_DIR = os.path.abspath(candidate)
                return _ASSET_CACHE_DIR

        if not getattr(sys, "frozen", False):
            try:
                os.makedirs(source_base, exist_ok=True)
                _ASSET_CACHE_DIR = source_base
                return _ASSET_CACHE_DIR
            except OSError:
                pass

        _ASSET_CACHE_DIR = _get_fallback_asset_dir()
        os.makedirs(_ASSET_CACHE_DIR, exist_ok=True)
    return _ASSET_CACHE_DIR


def _resolve_svg_specs(specs: Dict[str, tuple[str, str]]) -> Dict[str, str]:
    cache_dir = _get_asset_cache_dir()
    result: Dict[str, str] = {}
    fallback_dir = _get_fallback_asset_dir()
    for key, (filename, svg) in specs.items():
        candidate = os.path.join(cache_dir, filename)
        if not _ensure_svg_file(candidate, svg):
            candidate = os.path.join(fallback_dir, filename)
            _ensure_svg_file(candidate, svg)
        result[key] = candidate.replace("\\", "/")
    return result


def get_spinbox_arrow_icons(theme_key: str, palette: Dict[str, str]) -> Dict[str, str]:
    """
    Ensure resolution-independent SVG arrow icons for QSpinBox / QDoubleSpinBox exist and return paths.
    Falls back to user temp cache if package assets directory is read-only.
    """
    text_color = palette.get("text", "#f4f4f5")
    muted_color = palette.get("text_muted", "#71717a")

    specs = {
        "up": (f"spin_up_{theme_key}.svg", f'<svg xmlns="http://www.w3.org/2000/svg" width="8" height="5" viewBox="0 0 8 5"><polygon points="4,0 0,5 8,5" fill="{text_color}"/></svg>'),
        "down": (f"spin_down_{theme_key}.svg", f'<svg xmlns="http://www.w3.org/2000/svg" width="8" height="5" viewBox="0 0 8 5"><polygon points="4,5 0,0 8,0" fill="{text_color}"/></svg>'),
        "up_disabled": (f"spin_up_disabled_{theme_key}.svg", f'<svg xmlns="http://www.w3.org/2000/svg" width="8" height="5" viewBox="0 0 8 5"><polygon points="4,0 0,5 8,5" fill="{muted_color}"/></svg>'),
        "down_disabled": (f"spin_down_disabled_{theme_key}.svg", f'<svg xmlns="http://www.w3.org/2000/svg" width="8" height="5" viewBox="0 0 8 5"><polygon points="4,5 0,0 8,0" fill="{muted_color}"/></svg>'),
    }
    return _resolve_svg_specs(specs)


def get_dock_chrome_icons(theme_key: str, palette: Dict[str, str]) -> Dict[str, str]:
    """
    Ensure themed SVG close/float icons for QDockWidget titlebar buttons exist and return paths.
    """
    sec_color = palette.get("text_secondary", palette.get("text_muted", "#a1a1aa"))
    specs = {
        "dock_close": (
            f"dock_close_{theme_key}.svg",
            f'<svg xmlns="http://www.w3.org/2000/svg" width="12" height="12" viewBox="0 0 12 12">'
            f'<line x1="3" y1="3" x2="9" y2="9" stroke="{sec_color}" stroke-width="1.5" stroke-linecap="round"/>'
            f'<line x1="9" y1="3" x2="3" y2="9" stroke="{sec_color}" stroke-width="1.5" stroke-linecap="round"/>'
            f'</svg>',
        ),
        "dock_float": (
            f"dock_float_{theme_key}.svg",
            f'<svg xmlns="http://www.w3.org/2000/svg" width="12" height="12" viewBox="0 0 12 12">'
            f'<rect x="2.5" y="4" width="5.5" height="5.5" rx="1" fill="none" stroke="{sec_color}" stroke-width="1.2"/>'
            f'<path d="M4.5 4V2.5h5v5H8" fill="none" stroke="{sec_color}" stroke-width="1.2" stroke-linecap="round"/>'
            f'</svg>',
        ),
    }
    return _resolve_svg_specs(specs)

THEME_PALETTES: Dict[str, Dict[str, str]] = {
    "dark": {
        "name": "Dark",
        "bg": "#18181b",
        "surface": "#27272a",
        "surface_raised": "#3f3f46",
        "surface_sunken": "#141416",
        "border": "#3f3f46",
        "border_subtle": "#2e2e33",
        "border_focus": "#0284c7",
        "text": "#f4f4f5",
        "text_secondary": "#a1a1aa",
        "text_muted": "#71717a",
        "primary": "#0284c7",
        "primary_hover": "#0369a1",
        "primary_pressed": "#075985",
        "primary_text": "#ffffff",
        "accent": "#38bdf8",
        "success": "#16a34a",
        "success_hover": "#15803d",
        "warning": "#d97706",
        "danger": "#ef4444",
        "danger_hover": "#dc2626",
        "icon_color": "#e4e4e7",
        "icon_dim": "#a1a1aa",
        "canvas_bg": "#121214",
        "canvas_checker_1": "#1a1a1c",
        "canvas_checker_2": "#222226",
        "border_color": "#3f3f46",
    },
    "light": {
        "name": "Light",
        "bg": "#f4f4f6",
        "surface": "#ffffff",
        "surface_raised": "#e4e4e8",
        "surface_sunken": "#ebebef",
        "border": "#d4d4d8",
        "border_subtle": "#e4e4e7",
        "border_focus": "#0284c7",
        "text": "#18181b",
        "text_secondary": "#52525b",
        "text_muted": "#71717a",
        "primary": "#0284c7",
        "primary_hover": "#0369a1",
        "primary_pressed": "#075985",
        "primary_text": "#ffffff",
        "accent": "#0ea5e9",
        "success": "#16a34a",
        "success_hover": "#15803d",
        "warning": "#d97706",
        "danger": "#ef4444",
        "danger_hover": "#dc2626",
        "icon_color": "#27272a",
        "icon_dim": "#71717a",
        "canvas_bg": "#e4e4e8",
        "canvas_checker_1": "#f4f4f6",
        "canvas_checker_2": "#e2e2e6",
        "border_color": "#d4d4d8",
    },
    "graphite": {
        "name": "Graphite",
        "bg": "#24272c",
        "surface": "#2d3139",
        "surface_raised": "#3a3f4a",
        "surface_sunken": "#1e2125",
        "border": "#434956",
        "border_subtle": "#353a44",
        "border_focus": "#3b82f6",
        "text": "#eef1f6",
        "text_secondary": "#a6b0c2",
        "text_muted": "#7a8599",
        "primary": "#3b82f6",
        "primary_hover": "#2563eb",
        "primary_pressed": "#1d4ed8",
        "primary_text": "#ffffff",
        "accent": "#60a5fa",
        "success": "#22c55e",
        "success_hover": "#16a34a",
        "warning": "#f59e0b",
        "danger": "#f87171",
        "danger_hover": "#ef4444",
        "icon_color": "#dce3ee",
        "icon_dim": "#9aa5b8",
        "canvas_bg": "#1c1f24",
        "canvas_checker_1": "#25282e",
        "canvas_checker_2": "#2e323a",
        "border_color": "#434956",
    },
    "midnight": {
        "name": "Midnight",
        "bg": "#0b0f19",
        "surface": "#111827",
        "surface_raised": "#1f2937",
        "surface_sunken": "#080c14",
        "border": "#1e293b",
        "border_subtle": "#172033",
        "border_focus": "#6366f1",
        "text": "#f8fafc",
        "text_secondary": "#94a3b8",
        "text_muted": "#64748b",
        "primary": "#6366f1",
        "primary_hover": "#4f46e5",
        "primary_pressed": "#4338ca",
        "primary_text": "#ffffff",
        "accent": "#818cf8",
        "success": "#10b981",
        "success_hover": "#059669",
        "warning": "#f59e0b",
        "danger": "#f43f5e",
        "danger_hover": "#e11d48",
        "icon_color": "#e2e8f0",
        "icon_dim": "#94a3b8",
        "canvas_bg": "#070a12",
        "canvas_checker_1": "#0d1322",
        "canvas_checker_2": "#131b2e",
        "border_color": "#1e293b",
    },
    "nord": {
        "name": "Nord",
        "bg": "#2e3440",
        "surface": "#3b4252",
        "surface_raised": "#434c5e",
        "surface_sunken": "#242933",
        "border": "#4c566a",
        "border_subtle": "#434c5e",
        "border_focus": "#88c0d0",
        "text": "#eceff4",
        "text_secondary": "#d8dee9",
        "text_muted": "#8893a7",
        "primary": "#88c0d0",
        "primary_hover": "#81a1c1",
        "primary_pressed": "#5e81ac",
        "primary_text": "#2e3440",
        "accent": "#8fbcbb",
        "success": "#a3be8c",
        "success_hover": "#8fae76",
        "warning": "#ebcb8b",
        "danger": "#bf616a",
        "danger_hover": "#d08770",
        "icon_color": "#eceff4",
        "icon_dim": "#d8dee9",
        "canvas_bg": "#242933",
        "canvas_checker_1": "#2e3440",
        "canvas_checker_2": "#3b4252",
        "border_color": "#4c566a",
    },
}


def get_theme_stylesheet(theme_key: str = "dark") -> str:
    """
    Generate a complete, modern Qt stylesheet tailored to the selected theme palette.
    """
    p = THEME_PALETTES.get(theme_key, THEME_PALETTES["dark"])
    arrows = get_spinbox_arrow_icons(theme_key, p)
    dock_icons = get_dock_chrome_icons(theme_key, p)

    return f"""
    /* === BASE WINDOW & DIALOGS === */
    QMainWindow, QDialog, QWidget {{
        background-color: {p["bg"]};
        color: {p["text"]};
        font-family: "Vazirmatn", "Noto Sans Arabic", -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Tahoma", Helvetica, Arial, sans-serif;
    }}
    QMainWindow::separator {{
        background-color: {p["border_subtle"]};
        width: 3px;
        height: 3px;
    }}
    QMainWindow::separator:hover {{
        background-color: {p["primary"]};
    }}

    /* === MENU BAR & MENUS === */
    QMenuBar {{
        background-color: {p["surface"]};
        color: {p["text"]};
        border-bottom: 1px solid {p["border"]};
        padding: 3px 6px;
    }}
    QMenuBar::item {{
        background-color: transparent;
        padding: 6px 10px;
        border-radius: 4px;
        margin: 1px;
    }}
    QMenuBar::item:selected {{
        background-color: {p["surface_raised"]};
        color: {p["text"]};
    }}
    QMenuBar::item:pressed {{
        background-color: {p["primary"]};
        color: {p["primary_text"]};
    }}
    QMenu {{
        background-color: {p["surface"]};
        color: {p["text"]};
        border: 1px solid {p["border"]};
        border-radius: 6px;
        padding: 4px;
    }}
    QMenu::item {{
        padding: 6px 16px;
        border-radius: 4px;
        margin: 1px;
    }}
    QMenu::item:selected {{
        background-color: {p["primary"]};
        color: {p["primary_text"]};
    }}
    QMenu::item:disabled {{
        color: {p["text_muted"]};
        background-color: transparent;
    }}
    QMenu::separator {{
        height: 1px;
        background-color: {p["border"]};
        margin: 4px 8px;
    }}

    /* === PRIMARY TOOLBAR === */
    QToolBar {{
        background-color: {p["surface"]};
        border-bottom: 1px solid {p["border"]};
        padding: 4px 8px;
        spacing: 4px;
    }}
    QToolBar::separator {{
        width: 1px;
        background-color: {p["border_subtle"]};
        margin: 6px 6px;
    }}
    QToolButton {{
        background-color: transparent;
        color: {p["text"]};
        border: 1px solid transparent;
        border-radius: 5px;
        padding: 4px;
        margin: 1px;
    }}
    QToolBar#MainToolBar QToolButton {{
        min-width: 30px;
        min-height: 30px;
        padding: 5px;
        border-radius: 6px;
    }}
    QToolButton:hover {{
        background-color: {p["surface_raised"]};
        border: 1px solid {p["border"]};
    }}
    QToolButton:pressed {{
        background-color: {p["primary_pressed"]};
        color: {p["primary_text"]};
        border: 1px solid {p["primary_hover"]};
    }}
    QToolButton:checked {{
        background-color: {p["primary"]};
        color: {p["primary_text"]};
        border: 1px solid {p["primary_hover"]};
    }}
    QToolButton:checked:hover {{
        background-color: {p["primary_hover"]};
        border: 1px solid {p["accent"]};
    }}
    QToolButton:disabled {{
        color: {p["text_muted"]};
        background-color: transparent;
        border-color: transparent;
    }}

    /* === STATUS BAR === */
    QStatusBar {{
        background-color: {p["surface"]};
        color: {p["text_secondary"]};
        border-top: 1px solid {p["border"]};
        min-height: 28px;
        padding: 3px 8px;
    }}
    QStatusBar::item {{
        border: none;
        padding: 0 2px;
    }}
    QStatusBar QLabel {{
        color: {p["text_secondary"]};
        font-size: 11px;
        background-color: transparent;
        padding: 1px 0px;
    }}

    /* === BUTTONS === */
    QPushButton {{
        background-color: {p["surface_raised"]};
        color: {p["text"]};
        border: 1px solid {p["border"]};
        border-radius: 5px;
        padding: 6px 12px;
        font-weight: 500;
        min-height: 24px;
    }}
    QPushButton:hover {{
        background-color: {p["border"]};
        border-color: {p["border_focus"]};
    }}
    QPushButton:pressed {{
        background-color: {p["primary"]};
        color: {p["primary_text"]};
        border-color: {p["primary_hover"]};
    }}
    QPushButton:disabled {{
        background-color: {p["surface_sunken"]};
        color: {p["text_muted"]};
        border-color: {p["border_subtle"]};
    }}
    QPushButton#PrimaryAction {{
        background-color: {p["primary"]};
        color: {p["primary_text"]};
        border: 1px solid {p["primary_hover"]};
        font-weight: 600;
    }}
    QPushButton#PrimaryAction:hover {{
        background-color: {p["primary_hover"]};
    }}
    QPushButton#PrimaryAction:pressed {{
        background-color: {p["primary_pressed"]};
    }}
    QPushButton#SuccessAction {{
        background-color: {p["success"]};
        color: #ffffff;
        border: 1px solid {p["success_hover"]};
        font-weight: 600;
    }}
    QPushButton#SuccessAction:hover {{
        background-color: {p["success_hover"]};
    }}
    QPushButton#DangerAction {{
        background-color: {p["danger"]};
        color: #ffffff;
        border: 1px solid {p["danger_hover"]};
    }}
    QPushButton#DangerAction:hover {{
        background-color: {p["danger_hover"]};
    }}

    /* === INPUTS & CONTROLS === */
    QLineEdit, QComboBox {{
        background-color: {p["surface"]};
        color: {p["text"]};
        border: 1px solid {p["border"]};
        border-radius: 5px;
        padding: 5px 8px;
        min-height: 22px;
        selection-background-color: {p["primary"]};
        selection-color: {p["primary_text"]};
    }}
    QPlainTextEdit, QTextEdit {{
        background-color: {p["surface"]};
        color: {p["text"]};
        border: 1px solid {p["border"]};
        border-radius: 5px;
        padding: 6px 8px;
        selection-background-color: {p["primary"]};
        selection-color: {p["primary_text"]};
    }}
    QLineEdit:focus, QComboBox:focus, QPlainTextEdit:focus, QTextEdit:focus {{
        border: 1px solid {p["border_focus"]};
    }}
    QLineEdit:disabled, QComboBox:disabled, QPlainTextEdit:disabled, QTextEdit:disabled {{
        background-color: {p["surface_sunken"]};
        color: {p["text_muted"]};
        border-color: {p["border_subtle"]};
    }}
    QComboBox::drop-down {{
        border: none;
        width: 20px;
    }}
    QComboBox QAbstractItemView {{
        background-color: {p["surface"]};
        color: {p["text"]};
        border: 1px solid {p["border"]};
        selection-background-color: {p["primary"]};
        selection-color: {p["primary_text"]};
        padding: 4px;
        border-radius: 4px;
    }}
    QCheckBox, QRadioButton {{
        color: {p["text"]};
        spacing: 7px;
        padding: 2px 0px;
        background-color: transparent;
    }}
    QCheckBox:disabled, QRadioButton:disabled {{
        color: {p["text_muted"]};
    }}

    /* === GLOBAL NUMERIC SPINNERS (QSpinBox & QDoubleSpinBox) === */
    QSpinBox, QDoubleSpinBox {{
        background-color: {p["surface"]};
        color: {p["text"]};
        border: 1px solid {p["border"]};
        border-radius: 4px;
        padding-top: 3px;
        padding-bottom: 3px;
        padding-left: 6px;
        padding-right: 22px;
        min-height: 24px;
        selection-background-color: {p["primary"]};
        selection-color: {p["primary_text"]};
    }}
    QSpinBox:focus, QDoubleSpinBox:focus {{
        border: 1px solid {p["border_focus"]};
    }}
    QSpinBox:disabled, QDoubleSpinBox:disabled {{
        background-color: {p["surface_sunken"]};
        color: {p["text_muted"]};
        border-color: {p["border_subtle"]};
    }}

    /* Spinner Up Button */
    QSpinBox::up-button, QDoubleSpinBox::up-button {{
        subcontrol-origin: border;
        subcontrol-position: top right;
        width: 17px;
        border-left: 1px solid {p["border_subtle"]};
        border-bottom: 1px solid {p["border_subtle"]};
        border-top-right-radius: 3px;
        background-color: {p["surface_raised"]};
        margin: 1px 1px 0 0;
    }}
    QSpinBox::up-button:hover, QDoubleSpinBox::up-button:hover {{
        background-color: {p["border"]};
    }}
    QSpinBox::up-button:pressed, QDoubleSpinBox::up-button:pressed {{
        background-color: {p["primary"]};
    }}
    QSpinBox::up-button:disabled, QDoubleSpinBox::up-button:disabled {{
        background-color: transparent;
        border-color: transparent;
    }}
    QSpinBox::up-arrow, QDoubleSpinBox::up-arrow {{
        image: url("{arrows["up"]}");
        width: 8px;
        height: 5px;
    }}
    QSpinBox::up-arrow:disabled, QDoubleSpinBox::up-arrow:disabled {{
        image: url("{arrows["up_disabled"]}");
        width: 8px;
        height: 5px;
    }}

    /* Spinner Down Button */
    QSpinBox::down-button, QDoubleSpinBox::down-button {{
        subcontrol-origin: border;
        subcontrol-position: bottom right;
        width: 17px;
        border-left: 1px solid {p["border_subtle"]};
        border-bottom-right-radius: 3px;
        background-color: {p["surface_raised"]};
        margin: 0 1px 1px 0;
    }}
    QSpinBox::down-button:hover, QDoubleSpinBox::down-button:hover {{
        background-color: {p["border"]};
    }}
    QSpinBox::down-button:pressed, QDoubleSpinBox::down-button:pressed {{
        background-color: {p["primary"]};
    }}
    QSpinBox::down-button:disabled, QDoubleSpinBox::down-button:disabled {{
        background-color: transparent;
        border-color: transparent;
    }}
    QSpinBox::down-arrow, QDoubleSpinBox::down-arrow {{
        image: url("{arrows["down"]}");
        width: 8px;
        height: 5px;
    }}
    QSpinBox::down-arrow:disabled, QDoubleSpinBox::down-arrow:disabled {{
        image: url("{arrows["down_disabled"]}");
        width: 8px;
        height: 5px;
    }}

    /* === SLIDERS === */
    QSlider::groove:horizontal {{
        height: 4px;
        background: {p["border"]};
        border-radius: 2px;
    }}
    QSlider::sub-page:horizontal {{
        background: {p["primary"]};
        border-radius: 2px;
    }}
    QSlider::handle:horizontal {{
        background: {p["accent"]};
        width: 14px;
        margin: -5px 0;
        border-radius: 7px;
        border: 1px solid {p["surface"]};
    }}
    QSlider::handle:horizontal:hover {{
        background: {p["text"]};
        border: 1px solid {p["primary"]};
    }}

    /* === DOCK WIDGETS & TABBED PANELS === */
    QDockWidget {{
        color: {p["text"]};
        titlebar-close-icon: url("{dock_icons["dock_close"]}");
        titlebar-normal-icon: url("{dock_icons["dock_float"]}");
    }}
    QDockWidget::title {{
        background-color: {p["surface"]};
        border-bottom: 1px solid {p["border"]};
        padding: 8px 10px;
        font-weight: 600;
        font-size: 12px;
    }}
    QDockWidget::close-button, QDockWidget::float-button {{
        border: 1px solid transparent;
        border-radius: 4px;
        padding: 2px;
        background-color: transparent;
    }}
    QDockWidget::close-button:hover, QDockWidget::float-button:hover {{
        background-color: {p["surface_raised"]};
        border-color: {p["border"]};
    }}
    QTabWidget::pane {{
        border: 1px solid {p["border"]};
        border-radius: 6px;
        background-color: {p["bg"]};
        top: -1px;
    }}
    QTabBar {{
        background-color: transparent;
    }}
    QTabBar::tab {{
        background-color: {p["surface_sunken"]};
        color: {p["text_secondary"]};
        border: 1px solid {p["border_subtle"]};
        padding: 7px 12px;
        margin: 0px 1px;
        border-top-left-radius: 5px;
        border-top-right-radius: 5px;
        font-size: 11px;
        font-weight: 500;
        min-width: 54px;
    }}
    QTabBar::tab:hover {{
        background-color: {p["surface_raised"]};
        color: {p["text"]};
    }}
    QTabBar::tab:selected {{
        background-color: {p["surface"]};
        color: {p["text"]};
        border: 1px solid {p["border"]};
        border-bottom: 2px solid {p["primary"]};
        font-weight: 600;
    }}
    QMainWindow QTabBar::tab {{
        padding: 6px 12px;
        min-width: 48px;
    }}

    /* === SCROLL AREAS & SCROLL BARS === */
    QScrollArea {{
        background-color: transparent;
        border: none;
    }}
    QScrollBar:vertical {{
        background-color: {p["bg"]};
        width: 10px;
        margin: 0px;
    }}
    QScrollBar::handle:vertical {{
        background-color: {p["surface_raised"]};
        min-height: 20px;
        border-radius: 5px;
        margin: 2px;
    }}
    QScrollBar::handle:vertical:hover {{
        background-color: {p["border"]};
    }}
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
        height: 0px;
    }}
    QScrollBar:horizontal {{
        background-color: {p["bg"]};
        height: 10px;
        margin: 0px;
    }}
    QScrollBar::handle:horizontal {{
        background-color: {p["surface_raised"]};
        min-width: 20px;
        border-radius: 5px;
        margin: 2px;
    }}
    QScrollBar::handle:horizontal:hover {{
        background-color: {p["border"]};
    }}
    QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{
        width: 0px;
    }}

    /* === PROGRESS BAR === */
    QProgressBar {{
        background-color: {p["surface_sunken"]};
        border: 1px solid {p["border_subtle"]};
        border-radius: 3px;
        text-align: center;
    }}
    QProgressBar::chunk {{
        background-color: {p["primary"]};
        border-radius: 2px;
    }}

    /* === LISTS & TABLES === */
    QListWidget, QListView, QTableView, QTableWidget {{
        background-color: {p["surface"]};
        color: {p["text"]};
        border: 1px solid {p["border"]};
        border-radius: 5px;
        outline: none;
        padding: 2px;
        gridline-color: {p["border_subtle"]};
    }}
    QHeaderView::section {{
        background-color: {p["surface_sunken"]};
        color: {p["text_secondary"]};
        border: none;
        border-right: 1px solid {p["border_subtle"]};
        border-bottom: 1px solid {p["border"]};
        padding: 6px 8px;
        font-weight: 600;
        font-size: 11px;
    }}
    QListWidget::item {{
        padding: 5px 8px;
        border-radius: 4px;
        margin: 1px;
    }}
    QListWidget::item:selected {{
        background-color: {p["surface_raised"]};
        color: {p["text"]};
        border: 1px solid {p["border_focus"]};
    }}
    QListWidget::item:hover {{
        background-color: {p["surface_sunken"]};
    }}

    /* === WELCOME CARD & TOAST WIDGET === */
    QFrame#WelcomeCard {{
        background-color: {p["surface"]};
        border: 1px solid {p["border"]};
        border-radius: 12px;
    }}
    QWidget#ToastWidget {{
        background-color: {p["surface"]};
        color: {p["text"]};
        border: 1px solid {p["border"]};
        border-radius: 8px;
        padding: 10px 18px;
    }}

    /* === CROP BAR & BRUSH BAR === */
    QWidget#CropBar, QWidget#BrushBar {{
        background-color: {p["surface"]};
        border: 1px solid {p["border"]};
        border-radius: 8px;
        padding: 4px 10px;
    }}
    QWidget#CropBar QLabel, QWidget#BrushBar QLabel {{
        color: {p["text"]};
        font-weight: 500;
        background-color: transparent;
    }}

    /* === TOOLTIPS === */
    QToolTip {{
        background-color: {p["surface"]};
        color: {p["text"]};
        border: 1px solid {p["border"]};
        border-radius: 4px;
        padding: 5px 8px;
        font-size: 11px;
    }}

    /* === GROUP BOX === */
    QGroupBox {{
        font-weight: 600;
        border: 1px solid {p["border"]};
        border-radius: 6px;
        margin-top: 15px;
        padding-top: 16px;
    }}
    QGroupBox::title {{
        subcontrol-origin: margin;
        margin: 0 8px;
        padding: 0 6px;
        color: {p["text_secondary"]};
    }}
    """


def get_semantic_color(theme_or_palette: Any, key: str, default: str = "#ffffff") -> str:
    """
    Retrieve semantic color with support for theme name, palette dict, and key aliases.
    """
    if isinstance(theme_or_palette, str):
        pal = THEME_PALETTES.get(theme_or_palette, THEME_PALETTES["dark"])
    elif isinstance(theme_or_palette, dict):
        pal = theme_or_palette
    else:
        pal = THEME_PALETTES["dark"]

    aliases = {
        "border_color": "border",
        "border": "border_color",
        "bg_color": "bg",
        "background": "bg",
        "text_color": "text",
        "foreground": "text",
    }

    if key in pal:
        return pal[key]
    alt_key = aliases.get(key)
    if alt_key and alt_key in pal:
        return pal[alt_key]
    return default


THEMES = THEME_PALETTES

