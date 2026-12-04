"""The composition settings and export dialogs."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (QButtonGroup, QColorDialog, QComboBox, QDialog, QFileDialog, QFrame, QGridLayout, QHBoxLayout, QLabel, QLayout, QLineEdit,
                               QMessageBox, QProgressBar, QPushButton, QSpinBox, QVBoxLayout, QWidget)

from ..export import CODECS, QUALITY, Exporter
from ..frames import align_project
from ..session import Session
from . import theme

PRESETS = [("HD 1080p (16:9)", 1920, 1080), ("HD 720p (16:9)", 1280, 720), ("4K UHD (16:9)", 3840, 2160),
           ("Vertical (9:16)", 1080, 1920), ("Square (1:1)", 1080, 1080)]
FPS_CHOICES = [24, 25, 30, 50, 60]


DIALOG_STYLE = f"""
QDialog {{ background: {theme.SURFACE}; }}
QPushButton {{ min-height: 20px; padding: 7px 16px; border-radius: 9px; }}
QComboBox {{ min-height: 20px; padding: 6px 12px; border-radius: 8px; }}
QSpinBox {{ min-height: 20px; padding: 6px 12px; border-radius: 8px; }}
QPushButton#choice {{ background: {theme.RAISED}; border: 1px solid {theme.LINE}; border-radius: 8px; color: {theme.MUTED}; min-width: 56px; }}
QPushButton#choice:checked {{ background: {theme.ACCENT_SOFT}; border-color: {theme.ACCENT}; color: white; }}
QPushButton#segment {{ background: transparent; border: none; border-radius: 7px; color: {theme.MUTED}; padding: 8px 0; }}
QPushButton#segment:checked {{ background: {theme.HOVER}; color: {theme.FG}; font-weight: 600; }}
QFrame#segments {{ background: {theme.BG}; border: 1px solid {theme.LINE}; border-radius: 9px; }}
QFrame#renderBox {{ background: {theme.BG}; border: 1px solid {theme.LINE}; border-radius: 12px; }}
QProgressBar {{ border: none; background: {theme.LINE_STRONG}; border-radius: 4px; height: 8px; max-height: 8px; }}
QProgressBar::chunk {{ border-radius: 4px; background: {theme.ACCENT}; }}
"""


def _title(text: str, sub: str) -> QVBoxLayout:
    box = QVBoxLayout()
    box.setSpacing(4)
    head = QLabel(text)
    head.setStyleSheet("font-size: 20px; font-weight: 800;")
    note = QLabel(sub)
    note.setObjectName("muted")
    note.setWordWrap(True)
    box.addWidget(head)
    box.addWidget(note)
    return box


def _field(label: str, widget: QWidget) -> QVBoxLayout:
    box = QVBoxLayout()
    box.setSpacing(8)
    name = QLabel(label.upper())
    name.setObjectName("heading")
    box.addWidget(name)
    box.addWidget(widget)
    return box


class _PresetCard(QPushButton):
    """A preset: the outline of its aspect ratio over its name."""

    def __init__(self, name: str, w: int, h: int) -> None:
        super().__init__()
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setFixedHeight(74)
        self._name = name
        k = 40 / max(w, h)
        self._box = (max(14, round(w * k)), max(14, round(h * k)))
        self.setStyleSheet("QPushButton { border-radius: 10px; padding: 0; min-height: 74px; max-height: 74px; }")

    def paintEvent(self, _event) -> None:
        on = self.isChecked()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.setBrush(QColor(124, 108, 255, 46) if on else QColor(theme.RAISED))
        p.setPen(QPen(QColor(theme.ACCENT if on else theme.LINE), 1))
        p.drawRoundedRect(r, 10, 10)
        bw, bh = self._box
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(theme.ACCENT_HOVER if on else theme.MUTED), 1.5))
        p.drawRoundedRect(QRectF(r.center().x() - bw / 2, 10 + (36 - bh) / 2, bw, bh), 3, 3)
        font = p.font()
        font.setPixelSize(11)
        p.setFont(font)
        p.setPen(QColor(theme.FG))
        p.drawText(QRectF(2, 48, r.width() - 2, 24), Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop, self._name)


class WorkerBars(QWidget):
    """One column per render process, filling from the bottom as it draws its part of the video."""

    def __init__(self) -> None:
        super().__init__()
        self._values: list[float] = []
        self.setFixedHeight(58)

    def set_values(self, values: list[float]) -> None:
        self._values = list(values)
        self.update()

    def paintEvent(self, _event) -> None:
        n = len(self._values)
        if not n:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        gap = 6
        width = (self.width() - gap * (n - 1)) / n
        for i, value in enumerate(self._values):
            x = i * (width + gap)
            box = QRectF(x, 0, width, 36)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(theme.LINE_STRONG))
            p.drawRoundedRect(box, 5, 5)
            fill = QRectF(x, 36 * (1 - value), width, 36 * value)
            clip = QPainterPath()
            clip.addRoundedRect(box, 5, 5)
            p.setClipPath(clip)
            p.setBrush(QColor(theme.OK if value >= 0.999 else theme.ACCENT))
            p.drawRect(fill)
            p.setClipping(False)
            p.setPen(QColor(theme.MUTED))
            font = QFont(theme.MONO_FONT, 7)
            p.setFont(font)
            p.drawText(QRectF(x, 40, width, 16), Qt.AlignmentFlag.AlignCenter, f"W{i + 1}")


class CompositionDialog(QDialog):
    """Size, frame rate and background of the composition. Changes apply immediately."""

    def __init__(self, session: Session, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.session = session
        self.setWindowTitle("Composition")
        self.setMinimumSize(520, 620)
        project = session.project

        self.setStyleSheet(DIALOG_STYLE)
        self.preset = QComboBox()  # kept in step with the cards; not shown
        for label, *_ in PRESETS:
            self.preset.addItem(label)
        self.preset.addItem("Custom")
        self.preset.hide()
        self.width_spin = self._spin(project.width)
        self.height_spin = self._spin(project.height)
        self.fps = QComboBox()  # kept in step with the chips; not shown
        for value in sorted({*FPS_CHOICES, project.fps}):
            self.fps.addItem(f"{value} fps", value)
        self.fps.setCurrentIndex(self.fps.findData(project.fps))
        self.fps.hide()
        self.background = QPushButton()
        self.background.setFixedSize(38, 38)
        self.background.setCursor(Qt.CursorShape.PointingHandCursor)
        self.background.clicked.connect(self._pick_background)
        self.background_name = QLabel()
        self.background_name.setObjectName("muted")
        self.background_name.setStyleSheet(f"font-family: '{theme.MONO_FONT}', Consolas;")

        names = ["HD 1080p 16:9", "HD 720p 16:9", "4K UHD 16:9", "Vertical 9:16", "Square 1:1"]
        self.cards: list[_PresetCard] = []
        cards = QGridLayout()
        cards.setSpacing(8)
        for i, ((_, w, h), name) in enumerate(zip(PRESETS, names)):
            card = _PresetCard(name, w, h)
            card.clicked.connect(lambda _=False, n=i: self._preset_chosen(n))
            self.cards.append(card)
            cards.addWidget(card, 0, i)

        self.fps_chips: dict[int, QPushButton] = {}
        chips = QHBoxLayout()
        chips.setSpacing(8)
        group = QButtonGroup(self)
        for value in sorted({*FPS_CHOICES, project.fps}):
            chip = QPushButton(f"{value} fps")
            chip.setObjectName("choice")
            chip.setCheckable(True)
            chip.setFixedHeight(34)
            chip.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            chip.setStyleSheet(f"font-family: '{theme.MONO_FONT}', Consolas;")
            chip.clicked.connect(lambda _=False, v=value: self._fps_pick(v))
            group.addButton(chip)
            chips.addWidget(chip)
            self.fps_chips[value] = chip
        chips.addStretch(1)

        sizes = QHBoxLayout()
        sizes.setSpacing(14)
        sizes.addLayout(_field("Width", self.width_spin), 1)
        sizes.addLayout(_field("Height", self.height_spin), 1)
        swatch = QHBoxLayout()
        swatch.setSpacing(12)
        swatch.addWidget(self.background)
        swatch.addWidget(self.background_name)
        swatch.addStretch(1)
        swatch_box = QWidget()
        swatch_box.setLayout(swatch)
        swatch.setContentsMargins(0, 0, 0, 0)

        note = QLabel("Changing the frame rate moves clips to the nearest frame of the new rate. Clip positions are "
                      "kept as close as possible.")
        note.setObjectName("muted")
        note.setStyleSheet("font-size: 12px;")
        note.setWordWrap(True)
        done = QPushButton("Done")
        done.setObjectName("primary")
        done.clicked.connect(self.accept)

        preset_box = QWidget()
        preset_box.setMinimumHeight(74)
        preset_box.setLayout(cards)
        cards.setContentsMargins(0, 0, 0, 0)
        chips_box = QWidget()
        chips_box.setMinimumHeight(34)
        chips_box.setLayout(chips)
        chips.setContentsMargins(0, 0, 0, 0)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 28, 28, 28)
        layout.setSpacing(22)
        layout.addLayout(_title("Composition", "Size, frame rate and background of the whole edit."))
        layout.addLayout(_field("Preset", preset_box))
        layout.addLayout(sizes)
        layout.addLayout(_field("Frame rate", chips_box))
        layout.addLayout(_field("Background", swatch_box))
        layout.addWidget(note)
        layout.addStretch(1)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(done)
        layout.addLayout(row)

        self._sync()
        self.preset.activated.connect(self._preset_chosen)
        self.width_spin.editingFinished.connect(self._size_typed)
        self.height_spin.editingFinished.connect(self._size_typed)
        self.fps.activated.connect(self._fps_chosen)

    @staticmethod
    def _spin(value: int) -> QSpinBox:
        spin = QSpinBox()
        spin.setRange(16, 8192)
        spin.setValue(value)
        return spin

    def _sync(self) -> None:
        project = self.session.project
        index = next((i for i, (_, w, h) in enumerate(PRESETS) if (w, h) == (project.width, project.height)), len(PRESETS))
        self.preset.setCurrentIndex(index)
        for i, card in enumerate(self.cards):
            card.setChecked(i == index)
        if project.fps in self.fps_chips:
            self.fps_chips[project.fps].setChecked(True)
        self.background.setStyleSheet(f"background: {project.background}; border: 1px solid {theme.LINE_STRONG}; border-radius: 9px;")
        self.background_name.setText(project.background.upper())

    def _preset_chosen(self, index: int) -> None:
        if index < len(PRESETS):
            _, w, h = PRESETS[index]
            self.width_spin.setValue(w)
            self.height_spin.setValue(h)
            self._size_typed()

    def _size_typed(self) -> None:
        project = self.session.project
        project.width, project.height = self.width_spin.value(), self.height_spin.value()
        self._sync()
        self.session.commit()

    def _fps_pick(self, value: int) -> None:
        self.fps.setCurrentIndex(self.fps.findData(value))
        self._fps_chosen()

    def _fps_chosen(self) -> None:
        project = self.session.project
        project.fps = int(self.fps.currentData())
        align_project(project)  # clips snap to the new frame grid
        self.session.player.seek(round(self.session.player.time * project.fps) / project.fps)
        self.session.commit()

    def _pick_background(self) -> None:
        color = QColorDialog.getColor(QColor(self.session.project.background), self, "Background color")
        if color.isValid():
            self.session.project.background = color.name()
            self._sync()
            self.session.commit("background")


EXPORT_STYLE = DIALOG_STYLE + f"""
QDialog {{ background: {theme.SURFACE}; }}
QFrame#exportSide {{ background: {theme.BG}; }}
QPushButton#choice {{ min-width: 0; padding: 9px 0; border-radius: 10px; color: {theme.FG}; }}
QPushButton#choice:checked {{ background: {theme.ACCENT_SOFT}; border: 1.5px solid {theme.ACCENT}; color: {theme.FG}; font-weight: 600; }}
QFrame#formatRow {{ background: transparent; border: 1px solid {theme.LINE}; border-radius: 10px; }}
QFrame#formatRow[checked="true"] {{ background: rgba(124, 108, 255, 0.10); border: 1.5px solid {theme.ACCENT}; }}
QFrame#formatRow QLabel {{ background: transparent; }}
QFrame#renderBox {{ background: transparent; border: none; }}
QProgressBar {{ border: none; background: {theme.LINE}; border-radius: 3px; height: 6px; max-height: 6px; }}
QProgressBar::chunk {{ border-radius: 3px; background: {theme.ACCENT}; }}
QPushButton#ghost {{ background: transparent; border: 1px solid {theme.LINE_STRONG}; font-weight: 600; }}
QPushButton#ghost:hover {{ background: {theme.RAISED}; }}
"""


class _Poster(QWidget):
    """The frame at the playhead, as a small poster of the video (portrait or landscape)."""

    def __init__(self, image, width: int, height: int) -> None:
        super().__init__()
        self.image = image
        box = 180 if height >= width else 240
        self.w = box if height >= width else box
        self.h = round(self.w * height / width)
        if self.h > 320:
            self.h, self.w = 320, round(320 * width / height)
        self.setFixedSize(self.w, self.h)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        path = QPainterPath()
        path.addRoundedRect(QRectF(self.rect()), 6, 6)
        p.setClipPath(path)
        p.fillRect(self.rect(), QColor("#000000"))
        if self.image is not None and not self.image.isNull():
            p.drawImage(QRectF(self.rect()), self.image)


class _FormatRow(QFrame):
    """One way to encode: a radio-like row with the name, what it is good for, and the file type."""

    def __init__(self, name: str, hint: str, ending: str, on_click) -> None:
        super().__init__()
        self.setObjectName("formatRow")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._on_click = on_click
        row = QHBoxLayout(self)
        row.setContentsMargins(12, 10, 12, 10)
        row.setSpacing(10)
        self.dot = QLabel()
        self.dot.setFixedSize(16, 16)
        text = QLabel(f'<span style="font-weight:600">{name}</span> <span style="color:{theme.MUTED}">· {hint}</span>')
        end = QLabel(ending)
        end.setObjectName("muted")
        end.setStyleSheet("font-size: 11px;")
        row.addWidget(self.dot)
        row.addWidget(text, 1)
        row.addWidget(end)
        self.set_checked(False)

    def set_checked(self, on: bool) -> None:
        self.setProperty("checked", "true" if on else "false")
        self.dot.setStyleSheet(f"border-radius: 8px; border: {'5px' if on else '1.5px'} solid {theme.ACCENT if on else theme.LINE_STRONG};"
                               f"background: {'white' if on else 'transparent'};")
        self.style().unpolish(self)
        self.style().polish(self)

    def mousePressEvent(self, e) -> None:
        if self.isEnabled():
            self._on_click()


class ExportDialog(QDialog):
    def __init__(self, session: Session, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.session = session
        self.exporter: Exporter | None = None
        self.setWindowTitle("Export video")
        project = session.project
        self.setStyleSheet(EXPORT_STYLE)

        # the settings live in these (hidden) boxes; the chips and rows below set them
        self.resolution = QComboBox()
        heights = sorted({720, 1080, 1440, 2160, project.height})
        for height in heights:
            width = round(height * project.width / project.height / 2) * 2
            self.resolution.addItem(f"{height}p  ({width} × {height})", height)
        self.resolution.setCurrentIndex(self.resolution.findData(project.height))
        self.resolution.hide()
        self.codec = QComboBox()
        formats = (("H.264", "plays everywhere", "MP4"), ("H.265", "about half the size", "MP4"),
                   ("ProRes", "master for other editors", ".mov"))
        for name, hint, _ in formats:
            self.codec.addItem(f"{name} · {hint}", name)
        self.codec.hide()
        self.quality = QComboBox()
        self.quality.addItems(QUALITY)
        self.quality.setCurrentText("Balanced")
        self.quality.hide()

        # --- left: what is exported
        side = QFrame()
        side.setObjectName("exportSide")
        side.setFixedWidth(300)
        side_col = QVBoxLayout(side)
        side_col.setContentsMargins(28, 28, 28, 28)
        side_col.setSpacing(14)
        poster = _Poster(session.player.image(), project.width, project.height)
        name = QLabel(project.name)
        name.setStyleSheet("font-weight: 700;")
        name.setAlignment(Qt.AlignmentFlag.AlignCenter)
        name.setWordWrap(True)
        seconds = round(project.duration())
        summary = QLabel(f"{project.width} × {project.height} · {seconds // 60}:{seconds % 60:02d} · {project.fps:g} fps")
        summary.setObjectName("muted")
        summary.setStyleSheet("font-size: 12px;")
        summary.setAlignment(Qt.AlignmentFlag.AlignCenter)
        side_col.addWidget(poster, 0, Qt.AlignmentFlag.AlignHCenter)
        side_col.addWidget(name)
        side_col.addWidget(summary)
        side_col.addStretch(1)

        # --- right: how
        title = QLabel("Export")
        title.setStyleSheet("font-size: 20px; font-weight: 800;")

        res_row = QGridLayout()
        res_row.setSpacing(8)
        res_group = QButtonGroup(self)
        self.resolution_buttons: list[QPushButton] = []
        names = {720: "720p", 1080: "1080p", 1440: "1440p", 2160: "4K"}
        for i, height in enumerate(heights):
            b = QPushButton(names.get(height, f"{height}p"))
            b.setObjectName("choice")
            b.setCheckable(True)
            b.setChecked(height == project.height)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            width = round(height * project.width / project.height / 2) * 2
            b.setToolTip(f"{width} × {height}")
            b.clicked.connect(lambda _=False, h=height: self.resolution.setCurrentIndex(self.resolution.findData(h)))
            res_group.addButton(b)
            res_row.addWidget(b, 0, i)
            res_row.setColumnStretch(i, 1)
            self.resolution_buttons.append(b)

        self.format_rows: list[_FormatRow] = []
        format_col = QVBoxLayout()
        format_col.setSpacing(8)
        for i, (fname, hint, ending) in enumerate(formats):
            row = _FormatRow("ProRes 422 HQ" if fname == "ProRes" else fname, hint, ending,
                             lambda n=i: self.codec.setCurrentIndex(n))
            format_col.addWidget(row)
            self.format_rows.append(row)
        self.codec.currentIndexChanged.connect(self._codec_changed)

        segments = QFrame()
        segments.setObjectName("segments")
        seg_row = QHBoxLayout(segments)
        seg_row.setContentsMargins(3, 3, 3, 3)
        seg_row.setSpacing(3)
        self.quality_buttons: list[QPushButton] = []
        seg_group = QButtonGroup(self)
        for qname in QUALITY:
            b = QPushButton(qname)
            b.setObjectName("segment")
            b.setCheckable(True)
            b.setChecked(qname == "Balanced")
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            b.clicked.connect(lambda _=False, n=qname: self.quality.setCurrentText(n))
            seg_group.addButton(b)
            seg_row.addWidget(b, 1)
            self.quality_buttons.append(b)

        default = Path.home() / "Videos" / f"{project.name}.mp4"
        self.path_edit = QLineEdit(str(default))
        self.path_edit.setStyleSheet(f"font-family: '{theme.MONO_FONT}', Consolas; font-size: 12px; padding: 7px 10px; border-radius: 8px;")
        self.browse_button = QPushButton("Browse…")
        self.browse_button.clicked.connect(self._browse)
        save_row = QHBoxLayout()
        save_row.setSpacing(8)
        save_row.setContentsMargins(0, 0, 0, 0)
        save_row.addWidget(self.path_edit, 1)
        save_row.addWidget(self.browse_button)
        save_box = QWidget()
        save_box.setLayout(save_row)

        work_in, work_out = project.work_range() if hasattr(project, "work_range") else (0.0, project.duration())
        note = QLabel()
        note.setObjectName("muted")
        note.setStyleSheet("font-size: 12px;")
        if project.work_out > project.work_in + 1e-6:
            note.setText(f"Only the work area is exported ({int(work_in // 60)}:{int(work_in % 60):02d} – "
                         f"{int(work_out // 60)}:{int(work_out % 60):02d}). Long exports render in parallel.")
        else:
            note.setText("Long exports are split into segments and rendered in parallel.")
        note.setWordWrap(True)

        # progress
        self.status = QLabel("")
        self.status.setObjectName("muted")
        self.status.setStyleSheet("font-size: 12px;")
        self.status.setWordWrap(True)
        self.phase = QLabel("Ready")
        self.phase.setStyleSheet("font-size: 12px;")
        self.percent = QLabel("")
        self.percent.setStyleSheet(f"font-family: '{theme.MONO_FONT}', Consolas; font-size: 12px; font-weight: 500; color: {theme.ACCENT_HOVER};")
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        self.bar.setTextVisible(False)
        render = QFrame()
        render.setObjectName("renderBox")
        render_layout = QVBoxLayout(render)
        render_layout.setContentsMargins(0, 0, 0, 0)
        render_layout.setSpacing(6)
        line = QHBoxLayout()
        line.addWidget(self.phase, 1)
        line.addWidget(self.percent)
        render_layout.addLayout(line)
        render_layout.addWidget(self.bar)
        render_layout.addWidget(self.status)
        self.worker_bars = WorkerBars()
        self.worker_bars.hide()
        render_layout.addWidget(self.worker_bars)
        self.render_box = render

        self.start_button = QPushButton("Export video")
        self.start_button.setObjectName("primary")
        self.start_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.start_button.setStyleSheet("QPushButton#primary { padding: 10px 22px; border-radius: 10px; }")
        self.start_button.clicked.connect(self._start)
        self.cancel_button = QPushButton("Cancel export")
        self.cancel_button.setObjectName("danger")
        self.cancel_button.clicked.connect(self._cancel)
        self.cancel_button.hide()
        self.show_button = QPushButton("Show in folder")
        self.show_button.clicked.connect(self._show)
        self.show_button.hide()
        self.close_button = QPushButton("Back to edit")
        self.close_button.setObjectName("ghost")
        self.close_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.close_button.clicked.connect(self.reject)
        buttons = QHBoxLayout()
        buttons.setSpacing(10)
        buttons.addWidget(self.cancel_button)
        buttons.addWidget(self.show_button)
        buttons.addStretch(1)
        buttons.addWidget(self.close_button)
        buttons.addWidget(self.start_button)

        res_box = QWidget()
        res_box.setLayout(res_row)
        res_row.setContentsMargins(0, 0, 0, 0)
        fmt_box = QWidget()
        fmt_box.setLayout(format_col)
        format_col.setContentsMargins(0, 0, 0, 0)

        main = QVBoxLayout()
        main.setContentsMargins(28, 28, 28, 28)
        main.setSpacing(18)
        main.addWidget(title)
        main.addLayout(_field("Resolution", res_box))
        main.addLayout(_field("Format", fmt_box))
        main.addLayout(_field("Quality", segments))
        main.addLayout(_field("Save to", save_box))
        main.addWidget(note)
        main.addWidget(render)
        main.addStretch(1)
        main.addLayout(buttons)

        layout = QHBoxLayout(self)
        layout.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(side)
        layout.addLayout(main, 1)
        self.render_box.hide()
        self._path = ""
        self._sync_formats()
        self.setMinimumWidth(880)
        self.resize(880, max(layout.minimumSize().height(), 560))

    def _sync_formats(self) -> None:
        for i, row in enumerate(self.format_rows):
            row.set_checked(i == self.codec.currentIndex())

    def _start(self) -> None:
        project = self.session.project
        if project.duration() <= 0:
            QMessageBox.information(self, "Export", "The timeline is empty.")
            return
        path = self.path_edit.text().strip()
        if not path:
            self._browse()
            path = self.path_edit.text().strip()
        if not path:
            return
        ending = CODECS[self.codec.currentData()]
        if not path.lower().endswith(ending):
            path = str(Path(path).with_suffix(ending)) if Path(path).suffix.lower() in (".mp4", ".mov") else path + ending
            self.path_edit.setText(path)
        if Path(path).exists() and QMessageBox.question(self, "Export", f"{Path(path).name} already exists. Replace it?") \
                != QMessageBox.StandardButton.Yes:
            return
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._path = path
        self.exporter = Exporter(project, path, int(self.resolution.currentData()), self.quality.currentText(),
                                 codec=self.codec.currentData())
        self.exporter.progress.connect(self._progress)
        self.exporter.workers_progress.connect(self._workers)
        self.exporter.finished_ok.connect(self._finished)
        self.exporter.failed.connect(self._failed)
        self.exporter.cancelled.connect(lambda: self._idle("Export cancelled."))
        self._busy(True)
        self.phase.setText("Rendering…")
        self.status.setText("")
        self.exporter.start()

    def _codec_changed(self) -> None:
        if not hasattr(self, "path_edit"):  # (fires while the dialog is still being built)
            return
        self._sync_formats()
        ending = CODECS[self.codec.currentData()]
        text = self.path_edit.text().strip()
        if text and Path(text).suffix.lower() in (".mp4", ".mov"):
            self.path_edit.setText(str(Path(text).with_suffix(ending)))

    def _browse(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Save video", self.path_edit.text(),
                                              "MOV video (*.mov)" if self.codec.currentData() == "ProRes" else "MP4 video (*.mp4)")
        if path:
            self.path_edit.setText(path)

    def _busy(self, busy: bool) -> None:
        self.path_edit.setEnabled(not busy)
        self.browse_button.setEnabled(not busy)
        if not busy:
            self.worker_bars.hide()
        self.render_box.setVisible(busy or bool(self.status.text()))
        self.bar.setVisible(busy)
        self.percent.setVisible(busy)
        for b in self.quality_buttons:
            b.setEnabled(not busy)
        self.cancel_button.setVisible(busy)
        self.start_button.setVisible(not busy)
        self.close_button.setEnabled(not busy)
        for w in self.resolution_buttons + self.format_rows:
            w.setEnabled(not busy)
        self.resolution.setEnabled(not busy)
        self.quality.setEnabled(not busy)
        self.show_button.hide()

    def _workers(self, values) -> None:
        self.worker_bars.setVisible(len(values) > 1)
        self.worker_bars.set_values(values)
        done = sum(1 for v in values if v >= 0.999)
        self.phase.setText(f"Rendering · segment {min(len(values), done + 1)} of {len(values)}")

    def _progress(self, fraction: float) -> None:
        self.bar.setValue(int(fraction * 1000))
        self.percent.setText(f"{round(fraction * 100)} %")

    def _idle(self, text: str) -> None:
        self.phase.setText("Done" if text.startswith("Saved") else "Stopped")
        self.status.setText(text)
        self._busy(False)

    def _cancel(self) -> None:
        if self.exporter:
            self.exporter.cancel()
            self.phase.setText("Cancelling…")

    def _finished(self, path: str) -> None:
        self._idle(f"Saved to {path}")
        self.show_button.show()

    def _failed(self, message: str) -> None:
        self._idle("The export failed.")
        QMessageBox.critical(self, "Export", message)

    def _show(self) -> None:
        from ..paths import reveal
        reveal(self._path)

    def reject(self) -> None:
        if self.exporter and self.exporter.isRunning():
            return  # cancel first
        super().reject()
