"""The look of the application: one dark theme with a violet accent.

Colors are tokens (below); everything else is built from them, so a change here changes the whole app.
"""

from __future__ import annotations

import os
from pathlib import Path

from PySide6.QtGui import QColor, QFont, QFontDatabase, QPalette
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
MUTED = "#9a9ab2"
SOFT = "#c9c9da"       # secondary text: lane names, field labels
PREVIEW_BG = "#07070b"
OK = "#34d399"
UI_FONT = "Inter"
MONO_FONT = "JetBrains Mono"
# accents
ACCENT = "#7c6cff"
ACCENT_HOVER = "#9388ff"
ACCENT_SOFT = "rgba(124, 108, 255, 0.18)"
DANGER = "#ff5c6c"
BEAT = "#fcd34d"
BEAT_SOFT = "rgba(252, 211, 77, 0.14)"
BEAT_INK = "#1a1400"
HIT = "#ff6b7a"
ACCENT_MARK = "#5ab0ff"

CLIP_COLORS = {"video": "#5b5ce6", "audio": "#0e9f77", "image": "#d98a1c", "text": "#d12f80", "adjust": "#0e93ad",
               "solid": "#64647a", "null": "#8b7cf6", "shape": "#2fa6a0"}

CHECK = (Path(__file__).parent / "check.svg").as_posix()

STYLE = f"""
* {{ font-family: "Inter", "Segoe UI", sans-serif; font-size: 13px; }}
QWidget {{ color: {FG}; }}
QMainWindow, QDialog {{ background: {BG}; }}
QToolTip {{ background: {RAISED}; color: {FG}; border: 1px solid {LINE_STRONG}; padding: 4px 8px; border-radius: 6px; }}

/* ---- buttons ---- */
QPushButton, QToolButton {{
    background: {RAISED}; border: 1px solid {LINE}; border-radius: 7px; padding: 5px 10px; color: {FG}; font-weight: 400;
    font-size: 12px;
}}
QPushButton:hover, QToolButton:hover {{ background: {HOVER}; border-color: {LINE_STRONG}; }}
QPushButton:pressed, QToolButton:pressed {{ background: {LINE}; }}
QPushButton:disabled, QToolButton:disabled {{ color: #5d5d72; background: {SURFACE}; border-color: {LINE}; }}
QPushButton#primary, QToolButton#menuButtonPrimary {{
    background: {ACCENT}; border: 1px solid {ACCENT}; color: white; font-weight: 700; border-radius: 9px; font-size: 13px;
}}
QPushButton#primary:hover, QToolButton#menuButtonPrimary:hover {{ background: {ACCENT_HOVER}; border-color: {ACCENT_HOVER}; }}
QPushButton#primary:disabled {{ background: {LINE}; border-color: {LINE}; color: #6a6a80; }}
QToolButton#menuButton, QToolButton#menuButtonPrimary {{ padding: 5px 10px 5px 10px; }}
QToolButton::menu-indicator {{ image: none; width: 0; }}
QToolButton#iconButton {{ padding: 0; font-size: 13px; }}
QToolButton#keyButton {{ border: none; background: transparent; padding: 0; color: {MUTED}; font-size: 14px; }}
QToolButton#keyButton:hover {{ color: {FG}; background: transparent; }}
QToolButton#keyButton[animated="true"] {{ color: {ACCENT}; }}
QToolButton#sectionHeader {{
    border: none; background: transparent; padding: 8px 0 2px 0; text-align: left; color: {MUTED};
    font-size: 11px; font-weight: 700; letter-spacing: 1.3px;
}}
QToolButton#sectionHeader:hover {{ color: {FG}; background: transparent; }}
QPushButton#swatch {{ padding: 0; }}
QPushButton#danger {{ color: {DANGER}; }}
QPushButton#round {{ background: {ACCENT}; border: none; border-radius: 20px; padding: 0; color: white; }}
QPushButton#round:hover {{ background: {ACCENT_HOVER}; border-color: {ACCENT_HOVER}; }}
QPushButton#round:disabled {{ background: {LINE}; border-color: {LINE}; color: #6a6a80; }}

/* ---- chips: small pills that switch something on or off ---- */
QPushButton#chip {{ background: {RAISED}; border: 1px solid {LINE}; border-radius: 13px; padding: 0 10px; min-height: 24px;
    max-height: 24px; color: {MUTED}; font-size: 12px; font-weight: 400; }}
QPushButton#chip:hover {{ border-color: {LINE_STRONG}; color: {FG}; }}
QPushButton#chip:checked {{ background: {ACCENT}; border-color: {ACCENT}; color: white; font-weight: 600; }}
QPushButton#chip:checked:hover {{ background: {ACCENT_HOVER}; border-color: {ACCENT_HOVER}; }}
QPushButton#chip[flat="true"] {{ background: {RAISED}; border-color: {LINE}; }}
QLabel#chipLabel {{ background: {RAISED}; border: 1px solid {LINE}; border-radius: 13px; padding: 3px 10px; color: {FG}; font-size: 12px; }}
QLabel#mono, QLabel#timecode {{ font-family: "{MONO_FONT}", "Consolas", monospace; }}
QLabel#timecode {{ font-size: 22px; font-weight: 500; }}

/* ---- cards ---- */
QFrame#card {{ background: {SURFACE}; border: 1px solid {LINE}; border-radius: 10px; }}
QFrame#card QLabel {{ background: transparent; }}
QFrame#segmented {{ background: {BG}; border: 1px solid {LINE}; border-radius: 8px; }}
QPushButton#seg {{ background: transparent; border: none; border-radius: 6px; padding: 5px 6px; color: {MUTED}; font-size: 12px; font-weight: 400; }}
QPushButton#seg:hover {{ color: {FG}; background: transparent; }}
QPushButton#seg:checked {{ background: {HOVER}; color: {FG}; }}
QFrame#stat {{ background: {BG}; border: 1px solid {LINE}; border-radius: 10px; }}
QFrame#stat QLabel {{ background: transparent; }}
QFrame#box {{ background: {BG}; border: 1px solid {LINE}; border-radius: 10px; }}
QFrame#box QLabel {{ background: transparent; }}
QPushButton#flat {{ background: transparent; border: none; padding: 0; }}
QFrame#section {{ background: transparent; border: none; }}
QFrame#section QLabel {{ background: transparent; }}
QFrame#dropHint {{ background: transparent; border: 1.5px dashed {LINE_STRONG}; border-radius: 10px; }}
QFrame#panelBar {{ background: {SURFACE}; border-bottom: 1px solid {LINE}; }}
QFrame#transport {{ background: {SURFACE}; border-top: 1px solid {LINE}; }}
QFrame#previewBar {{ background: {PREVIEW_BG}; }}
QWidget#previewBg {{ background: {PREVIEW_BG}; }}

/* ---- inputs ---- */
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox, QPlainTextEdit, QTextEdit {{
    background: {BG}; border: 1px solid {LINE}; border-radius: 6px; padding: 5px 8px;
    selection-background-color: {ACCENT}; selection-color: white;
}}
QLineEdit:hover, QSpinBox:hover, QDoubleSpinBox:hover, QComboBox:hover, QPlainTextEdit:hover {{ border-color: {LINE_STRONG}; }}
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus, QPlainTextEdit:focus {{ border-color: {ACCENT}; }}
QDoubleSpinBox#value {{ background: transparent; border: none; padding: 0; }}
QDoubleSpinBox, QSpinBox {{ font-family: "{MONO_FONT}", "Consolas", monospace; font-size: 12px; }}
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
QSlider::handle:horizontal {{ background: #ffffff; width: 12px; height: 12px; margin: -4px 0; border-radius: 6px; }}
QSlider::handle:horizontal:hover {{ background: {ACCENT_HOVER}; }}

/* ---- lists ---- */
QListWidget {{ background: {SURFACE}; border: 1px solid {LINE}; border-radius: 10px; outline: 0; padding: 4px; }}
QListWidget::item {{ border-radius: 6px; padding: 5px 6px; }}
QListWidget::item:selected {{ background: {ACCENT_SOFT}; border: 1px solid {ACCENT}; color: {FG}; }}
QListWidget::item:hover:!selected {{ background: {RAISED}; }}
QListWidget#effectList {{ background: transparent; border: none; padding: 0; }}
QListWidget#effectList::item {{ background: {BG}; border: 1px solid {LINE}; border-radius: 10px; padding: 7px 8px; margin: 0 0 6px 0; }}
QListWidget#effectList::item:selected {{ background: {BG}; border: 1px solid {ACCENT}; }}
QListWidget#effectList::indicator {{ width: 15px; height: 15px; border-radius: 4px; border: 1px solid {LINE_STRONG}; background: {BG}; }}
QListWidget#effectList::indicator:checked {{ background: {ACCENT}; border-color: {ACCENT}; image: url({CHECK}); }}

/* ---- tabs ---- */
QTabWidget::pane {{ border: none; border-top: 1px solid {LINE}; background: {SURFACE}; }}
QTabBar {{ background: {SURFACE}; }}
QTabBar::tab {{
    background: transparent; color: {MUTED}; padding: 8px 6px 10px 6px; margin: 10px 1px 0 1px;
    border: none; border-bottom: 2px solid transparent; font-weight: 600; font-size: 12px;
}}
QTabBar::tab:first {{ margin-left: 10px; }}
QTabBar::tab:last {{ margin-right: 10px; }}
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
QLabel#title {{ font-size: 34px; font-weight: 800; }}
QLabel#kicker {{ color: {ACCENT_HOVER}; font-size: 11px; font-weight: 700; letter-spacing: 1.8px; }}
QLabel#heading {{ color: {MUTED}; font-size: 11px; font-weight: 700; letter-spacing: 1.2px; }}
QFrame#header {{ background: {SURFACE}; border-bottom: 1px solid {LINE}; }}
QFrame#panel {{ background: {SURFACE}; }}
QLabel#panelTitle {{ font-weight: 700; font-size: 14px; }}

/* ---- the editor chrome (see the CCEditz design) ---- */
QFrame#modeSwitch {{ background: {BG}; border: 1px solid {LINE}; border-radius: 10px; }}
QPushButton#mode {{ background: transparent; border: none; border-radius: 7px; padding: 6px 16px; color: {MUTED};
    font-size: 12px; font-weight: 600; }}
QPushButton#mode:hover {{ color: {FG}; background: transparent; }}
QPushButton#mode:checked {{ background: {ACCENT}; color: white; }}
QToolButton#headerIcon {{ background: {RAISED}; border: 1px solid {LINE}; border-radius: 8px; padding: 0; }}
QToolButton#headerIcon:hover {{ background: {HOVER}; border-color: {LINE_STRONG}; }}
QToolButton#rail {{ background: transparent; border: none; border-radius: 10px; padding: 0; color: {MUTED};
    font-size: 10px; font-weight: 600; }}
QToolButton#rail:hover {{ background: {RAISED}; color: {FG}; }}
QToolButton#rail:checked {{ background: {ACCENT_SOFT}; color: {FG}; }}
QPushButton#toolChip, QToolButton#toolChip {{ background: {SURFACE}; border: 1px solid {LINE}; border-radius: 7px;
    padding: 4px 10px; font-size: 11px; color: {FG}; }}
QPushButton#toolChip:hover, QToolButton#toolChip:hover {{ border-color: {LINE_STRONG}; }}
QPushButton#toolToggle {{ background: {SURFACE}; border: 1px solid {LINE}; border-radius: 7px; padding: 4px 10px;
    font-size: 11px; color: {MUTED}; }}
QPushButton#toolToggle:hover {{ border-color: {LINE_STRONG}; color: {FG}; }}
QPushButton#toolToggle:checked {{ background: {RAISED}; border-color: {LINE_STRONG}; color: {FG}; }}
QToolButton#transport {{ background: transparent; border: none; border-radius: 8px; padding: 0; }}
QToolButton#transport:hover {{ background: {RAISED}; }}
QLabel#transportTime {{ font-family: "{MONO_FONT}", "Consolas", monospace; font-size: 12px; font-weight: 500; }}
QPushButton#beatPill {{ background: {RAISED}; border: 1px solid {LINE}; border-radius: 13px; padding: 0 10px; min-height: 24px; max-height: 24px;
    color: {MUTED}; font-size: 12px; font-weight: 600; }}
QPushButton#beatPill:checked {{ background: {BEAT_SOFT}; border-color: transparent; color: {BEAT}; }}
QPushButton#yellow {{ background: {BEAT}; border: none; border-radius: 8px; padding: 8px; color: {BEAT_INK};
    font-weight: 700; font-size: 12px; }}
QPushButton#yellow:hover {{ background: #fde08a; }}
QFrame#promo {{ background: {RAISED}; border: 1px solid {LINE_STRONG}; border-radius: 12px; }}
QFrame#promo QLabel {{ background: transparent; }}
QFrame#railFrame {{ background: {SURFACE}; border-right: 1px solid {LINE}; }}
QFrame#transportBar {{ background: {PREVIEW_BG}; border-top: 1px solid {RAISED}; }}
QFrame#previewTop {{ background: {PREVIEW_BG}; border-bottom: 1px solid {RAISED}; }}
QPushButton#linkButton {{ background: transparent; border: none; padding: 0; color: {MUTED}; font-size: 11px; text-align: left; }}
QPushButton#linkButton:hover {{ color: {FG}; }}
"""


FONTS = Path(__file__).parent / "fonts"


def load_fonts() -> None:
    """Inter and JetBrains Mono ship with the app, so it looks the same on every PC."""
    if os.environ.get("CCEDITZ_SYSTEM_FONTS"):  # (tests: compare with the fonts of the system)
        return
    for file in sorted(FONTS.glob("*.ttf")):
        QFontDatabase.addApplicationFont(str(file))


def apply_theme(app: QApplication) -> None:
    load_fonts()
    app.setStyle("Fusion")
    font = QFont(UI_FONT, 10)
    font.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
    font.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)
    app.setFont(font)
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
