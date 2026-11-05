"""The Beats tab: find the beats of a song and edit to them."""

from __future__ import annotations

from typing import Callable

import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QLabel, QMessageBox, QSpinBox, QVBoxLayout, QWidget

from .. import autoedit
from .. import beats as beat_tools
from .. import edit_ops as ops
from .. import fxlooks
from ..frames import snap_to_frame
from ..model import Asset
from ..session import Session
from .job import Job
from .widgets import Section, button, muted, panel_layout, scroll_area


def _pair(*widgets: QWidget) -> QWidget:
    holder = QWidget()
    row = QHBoxLayout(holder)
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(6)
    for w in widgets:
        row.addWidget(w, 1)
    return holder


class BeatsPanel(QWidget):
    def __init__(self, session: Session, selected_assets: Callable[[], list[Asset]] | None = None) -> None:
        super().__init__()
        self.session = session
        self._selected_assets = selected_assets or (lambda: [])
        self._job: Job | None = None
        self._listed = None

        outer = panel_layout(self, "Beat sync")
        body = QWidget()
        column = QVBoxLayout(body)
        column.setContentsMargins(0, 0, 8, 0)
        column.setSpacing(10)

        # --- the music
        music = Section("1 · The music")
        self.source = QComboBox()
        self.source.currentIndexChanged.connect(self._update)
        music.body.addWidget(self.source)
        self.analyze_button = button("Analyze beats", self.analyze, primary=True)
        music.body.addWidget(self.analyze_button)
        self.status = muted("", wrap=True)
        music.body.addWidget(self.status)
        self.half_button = button("÷ 2", lambda: self._rework(beat_tools.half_time), "Wrong tempo? Use every second beat")
        self.double_button = button("× 2", lambda: self._rework(beat_tools.double_time), "Wrong tempo? Add a beat between every two beats")
        self.earlier_button = button("◀ 1 frame", lambda: self._nudge(-1), "Shift all beats one frame earlier")
        self.later_button = button("1 frame ▶", lambda: self._nudge(1), "Shift all beats one frame later")
        music.body.addWidget(_pair(self.half_button, self.double_button, self.earlier_button, self.later_button))
        self.align_button = button("Put the nearest beat at the playhead", self._align_to_playhead,
                                   "Fine tuning: move the playhead to where you hear a beat, then click")
        music.body.addWidget(self.align_button)
        column.addWidget(music)

        # --- cut to the beat
        cut = Section("2 · Cut to the beat")
        self.kind = QComboBox()
        self.kind.addItem("beats", "beats")
        self.kind.addItem("hits (kicks, snares, …)", "hits")
        self.every = QSpinBox()
        self.every.setRange(1, 16)
        self.every.setValue(1)
        self.every.setPrefix("every ")
        self.every.setSuffix(" beat(s)")
        cut.body.addWidget(_pair(self.kind, self.every))
        self.cut_button = button("Cut selected clip to the beat", self._cut_selected,
                                 "Splits the selected clip on the beats of the music on the timeline")
        self.snap_button = button("Move selected clip's start to a beat", self._snap_selected)
        cut.body.addWidget(self.cut_button)
        cut.body.addWidget(self.snap_button)
        column.addWidget(cut)

        # --- automatic
        auto = Section("3 · Auto edit")
        auto.body.addWidget(muted("Select one or more videos in the Media tab (Ctrl-click for several), then build a "
                                  "montage with a new scene on every beat.", wrap=True))
        self.shuffle = QComboBox()
        self.shuffle.addItem("Scenes in random order", True)
        self.shuffle.addItem("Scenes in order", False)
        auto.body.addWidget(_pair(self.shuffle))
        self.montage_button = button("Build montage on the beat", self._montage, "Uses the Cut settings above for the beat spacing")
        auto.body.addWidget(self.montage_button)
        self.transition_box = QComboBox()
        self.transition_box.addItems(fxlooks.TRANSITIONS)
        auto.body.addWidget(muted("Transition on every cut"))
        auto.body.addWidget(_pair(self.transition_box, button("Add", self._transitions, "Puts the transition on both sides of every cut")))
        self.pack_box = QComboBox()
        self.pack_box.addItems(fxlooks.LOOKS)
        auto.body.addWidget(muted("Beat pack: a look over the whole edit"))
        auto.body.addWidget(_pair(self.pack_box, button("Add", self._beat_pack, "Adds an adjustment layer with the look over everything")))
        column.addWidget(auto)

        # --- fine tuning
        tune = Section("Frame lock", expanded=False)
        self.lock_button = button("Lock music tempo to the frame grid", self._lock_tempo,
                                  "Changes the speed of the selected music clip by a tiny amount, so that every beat falls exactly on a frame")
        tune.body.addWidget(self.lock_button)
        self.lock_info = muted("", wrap=True)
        tune.body.addWidget(self.lock_info)
        column.addWidget(tune)

        column.addWidget(muted("Beats show as yellow lines on the timeline and clips snap to them. Effects set to "
                               "“On every beat” (FX tab) fire exactly on those frames.", wrap=True))
        column.addStretch(1)
        outer.addWidget(scroll_area(body), 1)

        session.changed.connect(self._rebuild_sources)
        session.selection_changed.connect(self._select_from_clip)
        self._rebuild_sources()

    # --- the song ------------------------------------------------------------------------------------------

    def _assets(self) -> list[Asset]:
        found = [a for a in self.session.project.assets if a.kind == "audio" or (a.kind == "video" and a.has_audio)]
        return sorted(found, key=lambda a: a.kind != "audio")  # songs first

    def _current(self) -> Asset | None:
        return self.session.project.asset(self.source.currentData()) if self.source.currentData() else None

    def _rebuild_sources(self) -> None:
        assets = self._assets()
        wanted = [(a.id, a.name, a.bpm) for a in assets]
        if wanted == self._listed:
            self._update()
            return
        self._listed = wanted
        current = self.source.currentData()
        self.source.blockSignals(True)
        self.source.clear()
        for a in assets:
            self.source.addItem(f"{a.name}   ({a.bpm:g} BPM)" if a.beats else a.name, a.id)
        self.source.setCurrentIndex(max(0, self.source.findData(current)))
        self.source.blockSignals(False)
        self._update()

    def _select_from_clip(self) -> None:
        clip = self.session.selected_clip
        if clip is not None and clip.type == "media":
            index = self.source.findData(clip.asset_id)
            if index >= 0:
                self.source.setCurrentIndex(index)
        self._update()

    def _update(self) -> None:
        asset = self._current()
        has = asset is not None
        analyzed = has and bool(asset.beats)
        busy = self._job is not None and self._job.isRunning()
        self.analyze_button.setEnabled(has and not busy)
        self.analyze_button.setText("Analyze again" if analyzed else "Analyze beats")
        for b in (self.half_button, self.double_button, self.earlier_button, self.later_button, self.align_button):
            b.setEnabled(analyzed)
        if not busy:
            if not has:
                self.status.setText("Import a song or a video with music first.")
            elif analyzed:
                shift = f", shifted {asset.beat_offset * 1000:+.0f} ms" if abs(asset.beat_offset) > 1e-6 else ""
                self.status.setText(f"{asset.bpm:g} BPM · {len(asset.beats)} beats · {len(asset.hits)} hits{shift}")
            else:
                self.status.setText("Not analyzed yet.")
        project = self.session.project
        music_on_timeline = len(ops.project_beats(project)) > 0
        clip = self.session.selected_clip
        for b in (self.cut_button, self.snap_button):
            b.setEnabled(music_on_timeline and clip is not None)
        for b in (self.montage_button,):
            b.setEnabled(music_on_timeline)
        selected_asset = project.asset(clip.asset_id) if clip is not None and clip.type == "media" else None
        self.lock_button.setEnabled(bool(selected_asset and selected_asset.beats))
        self._update_lock_info(selected_asset)

    def _update_lock_info(self, asset: Asset | None) -> None:
        if not asset or not asset.beats:
            self.lock_info.setText("Select the music clip on the timeline (after analyzing it).")
            return
        fps = self.session.project.fps
        percent = beat_tools.lock_to_frames(asset, fps)
        period_frames = np.median(np.diff(asset.beats)) * fps
        self.lock_info.setText(
            f"Beats are {period_frames:.2f} frames apart, so they drift against the frame grid (up to half a frame). "
            f"Locking sets the clip's speed to {percent:.2f} % so each beat is exactly {round(period_frames)} frames from the last.")

    # --- analyzing -------------------------------------------------------------------------------------------

    def analyze(self) -> None:
        asset = self._current()
        if asset is None or (self._job and self._job.isRunning()):
            return
        self.analyze_button.setEnabled(False)
        self.status.setText("Analyzing…")
        job = self._job = Job(lambda report: beat_tools.analyze(asset.path, report))
        job.progress.connect(lambda text: self.status.setText(str(text)))
        job.done.connect(lambda info: self._analyzed(asset.id, info))
        job.failed.connect(self._failed)
        job.finished.connect(self._update)
        job.start()

    def _analyzed(self, asset_id: str, info) -> None:
        asset = self.session.project.asset(asset_id)
        if asset is None:
            return
        beat_tools.apply(asset, info)
        self._listed = None
        self.session.commit()
        kind = "an even grid" if info.regular else "following the tempo changes"
        self.status.setText(f"{info.bpm:g} BPM, {len(info.beats)} beats ({kind}). Wrong tempo? Try ÷ 2 or × 2.")

    def _failed(self, message: str) -> None:
        self.status.setText("")
        QMessageBox.warning(self, "Beat analysis", message)

    # --- changing the beats ---------------------------------------------------------------------------------------

    def _rework(self, change) -> None:
        asset = self._current()
        if asset is not None and asset.beats:
            change(asset)
            self._listed = None
            self.session.commit()

    def _nudge(self, frames: int) -> None:
        asset = self._current()
        if asset is not None:
            asset.beat_offset += frames / self.session.project.fps
            self.session.commit(f"{asset.id}:beat_offset")

    def _align_to_playhead(self) -> None:
        asset = self._current()
        if asset is None:
            return
        project, playhead = self.session.project, self.session.player.time
        times = [(abs(t - playhead), t) for clip in project.clips() if clip.asset_id == asset.id
                 for t in ops.clip_beat_times(project, clip)]
        if not times:
            QMessageBox.information(self, "Beats", "Put the song on the timeline first.")
            return
        asset.beat_offset += playhead - min(times)[1]
        self.session.commit()

    # --- editing to the beat ------------------------------------------------------------------------------------------

    def _cut_selected(self) -> None:
        clip, project = self.session.selected_clip, self.session.project
        if clip is None:
            return
        cuts = ops.cut_to_beats(project, clip, self.every.value(), self.kind.currentData())
        if cuts:
            self.session.commit()
        else:
            QMessageBox.information(self, "Beats", "There is no beat inside the selected clip. Is the music under it on the timeline?")

    def _snap_selected(self) -> None:
        clip, project = self.session.selected_clip, self.session.project
        if clip is not None and ops.snap_start_to_beat(project, clip, self.kind.currentData()):
            self.session.commit()
        else:
            QMessageBox.information(self, "Beats", "The clip cannot move to the nearest beat (no room, or no music on the timeline).")

    def _montage(self) -> None:
        project = self.session.project
        assets = self._selected_assets()
        music = [c for c in project.clips() if c.type == "media" and (project.asset(c.asset_id) or Asset("", "", "", "")).beats]
        start = min((c.start for c in music), default=0.0)
        end = max((c.end for c in music), default=0.0)
        try:
            clips = autoedit.montage(project, assets, self.every.value(), start, end, bool(self.shuffle.currentData()),
                                     kind=self.kind.currentData())
        except ValueError as error:
            QMessageBox.information(self, "Auto edit", str(error))
            return
        self.session.select(clips[0].id)
        self.session.commit()

    def _transitions(self) -> None:
        count = fxlooks.transition_all_cuts(self.session.project, self.transition_box.currentText())
        if count:
            self.session.commit()
        else:
            QMessageBox.information(self, "Transitions", "No two clips touch each other in a lane, so there is no cut to put a transition on.")

    def _beat_pack(self) -> None:
        clip = fxlooks.beat_pack(self.session.project, self.pack_box.currentText())
        if clip is None:
            QMessageBox.information(self, "Beat pack", "There is nothing on the timeline yet, or no lane is free for the whole length.")
            return
        self.session.select(clip.id)
        self.session.commit()

    def _lock_tempo(self) -> None:
        clip, project = self.session.selected_clip, self.session.project
        asset = project.asset(clip.asset_id) if clip is not None and clip.type == "media" else None
        if clip is None or asset is None or not asset.beats:
            return
        percent = beat_tools.lock_to_frames(asset, project.fps)
        clip.transform.speed.keys = []
        clip.transform.speed.value = percent
        # Move the file so that the first beat in the clip falls exactly on a frame boundary.
        beats = ops.clip_beat_times(project, clip)
        if len(beats):
            shift = snap_to_frame(float(beats[0]), project.fps) - float(beats[0])
            clip.source_in -= shift * percent / 100
            period_source = float(np.median(np.diff(asset.beats)))
            while clip.source_in < 0:
                clip.source_in += period_source
        ops.clamp_to_source(project, clip)
        self.session.commit()
        self.status.setText("Locked: every beat of this clip is on a frame boundary.")
