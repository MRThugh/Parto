# parto/ui/widgets/welcome.py
"""
Parto v0.4.0 - Modern Welcome Screen with Drag-and-Drop and Localization
Author: Ali Kamrani (MRThugh)
"""

from __future__ import annotations
from typing import Optional
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QDragEnterEvent, QDropEvent
from PySide6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QFrame,
)
from parto.resources.icons import get_parto_icon
from parto.themes.manager import get_theme_manager
from parto.localization import t


class WelcomeScreen(QWidget):
    """
    Empty-state landing screen inviting users to open, drag-and-drop, or create new images.
    """
    open_requested = Signal()
    new_requested = Signal()
    file_dropped = Signal(str)

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setAcceptDrops(True)
        self._format_badges = []
        self._init_ui()
        self._apply_theme()
        get_theme_manager().theme_changed.connect(lambda _: self._apply_theme())

    def _init_ui(self):
        main_layout = QVBoxLayout(self)
        main_layout.setAlignment(Qt.AlignCenter)
        main_layout.setContentsMargins(24, 24, 24, 24)
        main_layout.setSpacing(20)

        # Drop Zone Card Frame
        self.card = QFrame(self)
        self.card.setObjectName("WelcomeCard")
        self.card.setMinimumSize(360, 320)
        self.card.setMaximumSize(620, 480)

        card_layout = QVBoxLayout(self.card)
        card_layout.setAlignment(Qt.AlignCenter)
        card_layout.setContentsMargins(32, 32, 32, 32)
        card_layout.setSpacing(14)

        # Parto Logo Icon
        self.logo_label = QLabel(self)
        self.logo_label.setAlignment(Qt.AlignCenter)
        card_layout.addWidget(self.logo_label)

        # App Title & Subtitle
        self.title_label = QLabel(t("welcome.title"), self)
        self.title_label.setAlignment(Qt.AlignCenter)
        self.title_label.setWordWrap(True)
        self.title_label.setStyleSheet("font-size: 24px; font-weight: 700; margin-top: 4px; background: transparent;")
        card_layout.addWidget(self.title_label)

        self.subtitle_label = QLabel(t("welcome.subtitle"), self)
        self.subtitle_label.setAlignment(Qt.AlignCenter)
        self.subtitle_label.setWordWrap(True)
        card_layout.addWidget(self.subtitle_label)

        # Drag-and-drop prompt
        self.drop_prompt = QLabel(t("welcome.drop_prompt"), self)
        self.drop_prompt.setAlignment(Qt.AlignCenter)
        self.drop_prompt.setWordWrap(True)
        self.drop_prompt.setStyleSheet("font-size: 13px; font-weight: 500; background: transparent;")
        card_layout.addWidget(self.drop_prompt)

        # Action Buttons
        btn_layout = QHBoxLayout()
        btn_layout.setSpacing(12)
        btn_layout.setAlignment(Qt.AlignCenter)

        self.open_btn = QPushButton(t("welcome.open_button"), self)
        self.open_btn.setObjectName("PrimaryAction")
        self.open_btn.setMinimumHeight(max(32, self.open_btn.fontMetrics().height() + 14))
        self.open_btn.clicked.connect(self.open_requested.emit)
        btn_layout.addWidget(self.open_btn)

        self.new_btn = QPushButton(t("welcome.new_button"), self)
        self.new_btn.setMinimumHeight(max(32, self.new_btn.fontMetrics().height() + 14))
        self.new_btn.clicked.connect(self.new_requested.emit)
        btn_layout.addWidget(self.new_btn)

        card_layout.addLayout(btn_layout)

        # Supported Format Badges
        formats_layout = QHBoxLayout()
        formats_layout.setSpacing(8)
        formats_layout.setAlignment(Qt.AlignCenter)

        for fmt in ("PNG", "JPEG", "WebP", "BMP", "TIFF", "HEIC"):
            badge = QLabel(fmt, self)
            badge.setLayoutDirection(Qt.LeftToRight)
            self._format_badges.append(badge)
            formats_layout.addWidget(badge)

        card_layout.addSpacing(6)
        card_layout.addLayout(formats_layout)

        main_layout.addWidget(self.card)

    def _apply_theme(self) -> None:
        pal = get_theme_manager().get_palette()
        primary = pal.get("primary", "#0284c7")
        primary_text = pal.get("primary_text", "#ffffff")
        text_sec = pal.get("text_secondary", pal.get("text_muted", "#a1a1aa"))
        badge_bg = pal.get("surface_raised", pal.get("surface_sunken", "#27272a"))
        border_subtle = pal.get("border_subtle", "#27272a")

        logo_icon = get_parto_icon("logo", primary, size=64)
        self.logo_label.setPixmap(logo_icon.pixmap(64, 64))
        self.subtitle_label.setStyleSheet(
            f"font-size: 13px; color: {text_sec}; margin-bottom: 6px; padding: 2px 0px; background: transparent;"
        )
        self.open_btn.setIcon(get_parto_icon("open", primary_text, 18))

        for badge in self._format_badges:
            badge.setStyleSheet(
                f"font-size: 10px; font-weight: 600; padding: 4px 8px; "
                f"border-radius: 4px; background-color: {badge_bg}; color: {text_sec}; "
                f"border: 1px solid {border_subtle};"
            )

    def retranslate_ui(self) -> None:
        """Update texts when application language changes."""
        self.title_label.setText(t("welcome.title"))
        self.subtitle_label.setText(t("welcome.subtitle"))
        self.drop_prompt.setText(t("welcome.drop_prompt"))
        self.open_btn.setText(t("welcome.open_button"))
        self.new_btn.setText(t("welcome.new_button"))

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            urls = event.mimeData().urls()
            if urls and urls[0].isLocalFile():
                event.acceptProposedAction()

    def dropEvent(self, event: QDropEvent) -> None:
        urls = event.mimeData().urls()
        if urls and urls[0].isLocalFile():
            local_path = urls[0].toLocalFile()
            self.file_dropped.emit(local_path)
            event.acceptProposedAction()
