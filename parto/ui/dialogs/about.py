# parto/ui/dialogs/about.py
"""
Parto - About Dialog
Author & Maintainer: Ali Kamrani (علی کامرانی)
"""

from __future__ import annotations
from typing import Optional
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QWidget,
)
from parto import __version__, __author__
from parto.resources.icons import get_parto_icon
from parto.themes.manager import get_theme_manager
from parto.localization import get_localization_manager, t


class AboutDialog(QDialog):
    """About Parto modal dialog with dynamic version and maintainer metadata."""

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setWindowTitle(t("dialog.about.title", default="About Parto"))
        self.setModal(True)
        self.setMinimumSize(440, 380)
        self.resize(460, 400)
        self.setLayoutDirection(Qt.RightToLeft if get_localization_manager().is_rtl else Qt.LeftToRight)

        self._init_ui()
        self._apply_theme()
        self._tm = get_theme_manager()
        self._tm.theme_changed.connect(self._on_theme_changed)

        try:
            self._lm = get_localization_manager()
            if hasattr(self._lm, "locale_changed"):
                self._lm.locale_changed.connect(self.retranslate_ui)
            self.finished.connect(self._on_finished)
        except Exception:
            pass

    def _on_finished(self, *_) -> None:
        try:
            if hasattr(self, "_lm") and hasattr(self._lm, "locale_changed"):
                self._lm.locale_changed.disconnect(self.retranslate_ui)
        except Exception:
            pass
        try:
            if hasattr(self, "_tm"):
                self._tm.theme_changed.disconnect(self._on_theme_changed)
        except Exception:
            pass

    def _on_theme_changed(self, *_) -> None:
        self._apply_theme()

    def _init_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(14)
        layout.setAlignment(Qt.AlignCenter)

        # Logo
        self.logo_label = QLabel(self)
        self.logo_label.setAlignment(Qt.AlignCenter)
        layout.addWidget(self.logo_label)

        # Title & Version
        title_label = QLabel(f"Parto (پرتو) v{__version__}", self)
        title_label.setAlignment(Qt.AlignCenter)
        title_label.setStyleSheet("font-size: 20px; font-weight: 700; margin-top: 4px;")
        layout.addWidget(title_label)

        tagline = t(
            "app.tagline",
            default="A fast, modern, and lightweight desktop image editor\nbuilt with Python, PySide6, and Pillow.",
        )
        self.desc_label = QLabel(tagline, self)
        self.desc_label.setAlignment(Qt.AlignCenter)
        layout.addWidget(self.desc_label)

        # Author & Repo info
        self.author_label = QLabel(self)
        self.author_label.setOpenExternalLinks(True)
        self.author_label.setAlignment(Qt.AlignCenter)
        self.author_label.setStyleSheet("font-size: 12px; margin-top: 6px;")
        layout.addWidget(self.author_label)

        layout.addSpacing(10)

        # Close
        self.close_btn = QPushButton(t("dialog.common.close", default="Close"), self)
        self.close_btn.setObjectName("PrimaryAction")
        self.close_btn.setMinimumHeight(max(28, self.fontMetrics().height() + 10))
        self.close_btn.clicked.connect(self.accept)
        layout.addWidget(self.close_btn, alignment=Qt.AlignCenter)

    def _apply_theme(self) -> None:
        pal = get_theme_manager().get_palette()
        primary = pal.get("primary", "#0284c7")
        text_sec = pal.get("text_secondary", pal.get("text_muted", "#a1a1aa"))
        self.logo_label.setPixmap(get_parto_icon("logo", primary, size=56).pixmap(56, 56))
        self.desc_label.setStyleSheet(f"font-size: 12px; color: {text_sec}; line-height: 1.4;")
        lbl_author = t("app.author", default="Author & Maintainer")
        lbl_license = t("app.license", default="License")
        lbl_repo = t("app.repository", default="Repository")
        self.author_label.setText(
            f"<b>{lbl_author}:</b> {__author__}<br>"
            f"<b>{lbl_license}:</b> MIT Open Source<br>"
            f"<b>{lbl_repo}:</b> <a style='color: {primary};' href='https://github.com/MRThugh/Parto'>github.com/MRThugh/Parto</a>"
        )

    def retranslate_ui(self):
        from parto.localization import t, get_localization_manager
        lm = get_localization_manager()
        self.setWindowTitle(t("dialog.about.title", default="About Parto"))
        self.setLayoutDirection(Qt.RightToLeft if lm.is_rtl else Qt.LeftToRight)
        if hasattr(self, "desc_label"):
            self.desc_label.setText(t(
                "app.tagline",
                default="A fast, modern, and lightweight desktop image editor\nbuilt with Python, PySide6, and Pillow.",
            ))
        if hasattr(self, "author_label"):
            self._apply_theme()
        if hasattr(self, "close_btn"):
            self.close_btn.setText(t("dialog.common.close", default="Close"))
