"""The look of the application: one dark theme with a violet accent.

Colors are tokens (below); everything else is built from them, so a change here changes the whole app.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtGui import QColor, QFont, QPalette
from PySide6.QtWidgets import QApplication

# surfaces, from the deepest to the most raised
BG = "#0a0a0f"
SURFACE = "#12121a"
RAISED = "#1a1a24"
HOVER = "#232331"
LANE = "#0e0e15"
LANE_ALT = "#11111a"
# lines
LINE = "#242432"
LINE_STRONG = "#363650"
# text
FG = "#ececf4"
MUTED = "#8b8ba3"
# accents
ACCENT = "#7c6cff"
ACCENT_HOVER = "#9388ff"
ACCENT_SOFT = "rgba(124, 108, 255, 0.18)"
DANGER = "#ff5c6c"
BEAT = "#fcd34d"

CLIP_COLORS = {"video": "#5b5ce6", "audio": "#0e9f77", "image": "#d98a1c", "text": "#d12f80", "adjust": "#0e93ad",
               "solid": "#64647a"}

CHECK = (Path(__file__).parent / "check.svg").as_posix()

STYLE = f"""
* {{ font-family: "Segoe UI", "Inter", sans-serif; font-size: 13px; }}
QWidget {{ color: {FG}; }}
QMainWindow, QDialog {{ background: {BG}; }}
QToolTip {{ background: {RAISED}; color: {FG}; border: 1px solid {LINE_STRONG}; padding: 4px 8px; border-radius: 6px; }}

/* ---- buttons ---- */
QPushButton, QToolButton {{
    background: {RAISED}; border: 1px solid {LINE}; border-radius: 7px; padding: 6px 12px; color: {FG};
}}
QPushButton:hover, QToolButton:hover {{ background: {HOVER}; border-color: {LINE_STRONG}; }}
QPushButton:pressed, QToolButton:pressed {{ background: {LINE}; }}
QPushButton:disabled, QToolButton:disabled {{ color: #5d5d72; background: {SURFACE}; border-color: {LINE}; }}
QPushButton#primary, QToolButton#menuButtonPrimary {{
    background: {ACCENT}; border: 1px solid {ACCENT}; color: white; font-weight: 600;
}}
QPushButton#primary:hover, QToolButton#menuButtonPrimary:hover {{ background: {ACCENT_HOVER}; border-color: {ACCENT_HOVER}; }}
QPushButton#primary:disabled {{ background: {LINE}; border-color: {LINE}; color: #6a6a80; }}
QToolButton#menuButton, QToolButton#menuButtonPrimary {{ padding: 6px 12px 6px 12px; }}
QToolButton::menu-indicator {{ image: none; width: 0; }}
QToolButton#iconButton {{ padding: 0; font-size: 13px; }}
QToolButton#keyButton {{ border: none; background: transparent; padding: 0; color: {MUTED}; font-size: 14px; }}
QToolButton#keyButton:hover {{ color: {FG}; background: transparent; }}
QToolButton#keyButton[animated="true"] {{ color: {ACCENT}; }}
QToolButton#sectionHeader {{
    border: none; background: transparent; padding: 2px 0; text-align: left; color: {MUTED};
    font-size: 11px; font-weight: 700; letter-spacing: 1px;
}}
QToolButton#sectionHeader:hover {{ color: {FG}; background: transparent; }}
QPushButton#swatch {{ padding: 0; }}

/* ---- cards ---- */
QFrame#card {{ background: {SURFACE}; border: 1px solid {LINE}; border-radius: 10px; }}
QFrame#card QLabel {{ background: transparent; }}

/* ---- inputs ---- */
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox, QPlainTextEdit, QTextEdit {{
    background: {BG}; border: 1px solid {LINE}; border-radius: 6px; padding: 5px 8px;
    selection-background-color: {ACCENT}; selection-color: white;
}}
QLineEdit:hover, QSpinBox:hover, QDoubleSpinBox:hover, QComboBox:hover, QPlainTextEdit:hover {{ border-color: {LINE_STRONG}; }}
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus, QPlainTextEdit:focus {{ border-color: {ACCENT}; }}
QAbstractSpinBox::up-button, QAbstractSpinBox::down-button {{ width: 0; border: none; }}
QComboBox {{ padding-right: 4px; }}
QComboBox QAbstractItemView {{
    background: {RAISED}; border: 1px solid {LINE_STRONG}; selection-background-color: {ACCENT}; outline: 0; padding: 3px;
}}
QMenu {{ background: {RAISED}; border: 1px solid {LINE_STRONG}; border-radius: 8px; padding: 5px; }}
QMenu::item {{ padding: 6px 24px 6px 12px; border-radius: 5px; }}
QMenu::item:selected {{ background: {ACCENT_SOFT}; color: white; }}
QMenu::separator {{ height: 1px; background: {LINE}; margin: 5px 8px; }}

/* ---- check boxes and sliders ---- */
QCheckBox {{ spacing: 8px; background: transparent; }}
QCheckBox::indicator {{ width: 16px; height: 16px; border-radius: 4px; border: 1px solid {LINE_STRONG}; background: {BG}; }}
QCheckBox::indicator:hover {{ border-color: {ACCENT}; }}
QCheckBox::indicator:checked {{ background: {ACCENT}; border-color: {ACCENT}; image: url({CHECK}); }}
QSlider::groove:horizontal {{ background: {LINE_STRONG}; height: 4px; border-radius: 2px; }}
QSlider::sub-page:horizontal {{ background: {ACCENT}; border-radius: 2px; }}
QSlider::handle:horizontal {{ background: #ffffff; width: 14px; height: 14px; margin: -5px 0; border-radius: 7px; }}
QSlider::handle:horizontal:hover {{ background: {ACCENT_HOVER}; }}

/* ---- lists ---- */
QListWidget {{ background: {SURFACE}; border: 1px solid {LINE}; border-radius: 10px; outline: 0; padding: 4px; }}
QListWidget::item {{ border-radius: 6px; padding: 5px 6px; }}
QListWidget::item:selected {{ background: {ACCENT_SOFT}; border: 1px solid {ACCENT}; color: {FG}; }}
QListWidget::item:hover:!selected {{ background: {RAISED}; }}
QListWidget#effectList::indicator {{ width: 15px; height: 15px; border-radius: 4px; border: 1px solid {LINE_STRONG}; background: {BG}; }}
QListWidget#effectList::indicator:checked {{ background: {ACCENT}; border-color: {ACCENT}; image: url({CHECK}); }}

/* ---- tabs ---- */
QTabWidget::pane {{ border: none; border-top: 1px solid {LINE}; background: {BG}; }}
QTabBar {{ background: {BG}; }}
QTabBar::tab {{
    background: transparent; color: {MUTED}; padding: 9px 14px 8px 14px; margin-right: 2px;
    border: none; border-bottom: 2px solid transparent; font-weight: 600;
}}
QTabBar::tab:hover {{ color: {FG}; }}
QTabBar::tab:selected {{ color: {FG}; border-bottom: 2px solid {ACCENT}; }}

/* ---- scroll bars and splitters ---- */
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 0; }}
QScrollBar::handle:vertical {{ background: {LINE_STRONG}; border-radius: 4px; min-height: 28px; margin: 1px 2px; }}
QScrollBar::handle:vertical:hover {{ background: #4a4a68; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 0; }}
QScrollBar::handle:horizontal {{ background: {LINE_STRONG}; border-radius: 4px; min-width: 28px; margin: 2px 1px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
QScrollArea {{ background: transparent; border: none; }}
QScrollArea > QWidget > QWidget {{ background: transparent; }}
QSplitter::handle {{ background: {LINE}; }}
QSplitter::handle:hover {{ background: {ACCENT}; }}
QProgressBar {{ background: {BG}; border: 1px solid {LINE}; border-radius: 6px; text-align: center; height: 14px; }}
QProgressBar::chunk {{ background: {ACCENT}; border-radius: 5px; }}

/* ---- labels ---- */
QLabel {{ background: transparent; }}
QLabel#muted {{ color: {MUTED}; }}
QLabel#title {{ font-size: 24px; font-weight: 700; }}
QLabel#heading {{ color: {MUTED}; font-size: 11px; font-weight: 700; letter-spacing: 1.2px; }}
QFrame#header {{ background: {SURFACE}; border-bottom: 1px solid {LINE}; }}
QFrame#transport {{ background: transparent; }}
"""


def apply_theme(app: QApplication) -> None:
    app.setStyle("Fusion")
    app.setFont(QFont("Segoe UI", 10))
    palette = QPalette()
    palette.setColor(QPalette.ColorRole.Window, QColor(BG))
    palette.setColor(QPalette.ColorRole.WindowText, QColor(FG))
    palette.setColor(QPalette.ColorRole.Base, QColor(SURFACE))
    palette.setColor(QPalette.ColorRole.AlternateBase, QColor(RAISED))
    palette.setColor(QPalette.ColorRole.Text, QColor(FG))
    palette.setColor(QPalette.ColorRole.Button, QColor(RAISED))
    palette.setColor(QPalette.ColorRole.ButtonText, QColor(FG))
    palette.setColor(QPalette.ColorRole.Highlight, QColor(ACCENT))
    palette.setColor(QPalette.ColorRole.HighlightedText, QColor("white"))
    palette.setColor(QPalette.ColorRole.PlaceholderText, QColor(MUTED))
    palette.setColor(QPalette.ColorRole.ToolTipBase, QColor(RAISED))
    palette.setColor(QPalette.ColorRole.ToolTipText, QColor(FG))
    app.setPalette(palette)
    app.setStyleSheet(STYLE)
