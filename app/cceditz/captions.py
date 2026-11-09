"""Automatic captions: speech to text with word timestamps (faster-whisper, running on this computer),
and turning the words into text clips on the timeline.

The words are placed with the speed of the clip they came from taken into account, so captions made from a
sped-up or slowed-down clip still match what is heard.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass

import numpy as np
from PySide6.QtCore import QThread, Signal

from . import edit_ops as ops
from . import ffmpeg, fx, remap
from .frames import snap_to_frame
from . import textstyles
from .model import Clip, Project, TextStyle

MODELS = ["tiny", "base", "small", "medium"]
LANGUAGES = [("Detect automatically", None), ("English", "en"), ("German", "de"), ("Spanish", "es"), ("French", "fr"),
             ("Portuguese", "pt"), ("Russian", "ru"), ("Italian", "it"), ("Japanese", "ja"), ("Korean", "ko")]


@dataclass
class Word:
    text: str
    start: float  # seconds from the start of the part of the file that was transcribed
    end: float


@dataclass
class Caption:
    text: str
    start: float
    end: float


# --- looks ------------------------------------------------------------------------------------------------------------------


def style_presets(project: Project) -> dict[str, TextStyle]:
    """The text styles of all looks (see textstyles.py)."""
    return textstyles.style_presets(project)


# --- words to captions --------------------------------------------------------------------------------------------------------


def group_words(words: list[Word], per_caption: int = 1, strip_punctuation: bool = True) -> list[Caption]:
    """Words into captions of `per_caption` words (a long pause also starts a new caption).
    The end of a caption is stretched to the start of the next one if they follow each other closely, so the
    screen does not flicker between words."""
    words = [w for w in words if w.text.strip()]
    groups: list[list[Word]] = []
    for word in words:
        if groups and len(groups[-1]) < per_caption and word.start - groups[-1][-1].end < 0.8:
            groups[-1].append(word)
        else:
            groups.append([word])
    captions = []
    for group in groups:
        text = " ".join(w.text.strip() for w in group)
        if strip_punctuation:
            text = re.sub(r"[^\w\s'’-]", "", text, flags=re.UNICODE).strip() or text
        captions.append(Caption(text, group[0].start, group[-1].end))
    for current, following in zip(captions, captions[1:]):
        gap = following.start - current.end
        current.end = following.start if gap < 0.35 else current.end + 0.12
    if captions:
        captions[-1].end += 0.12
    return captions


def make_clips(project: Project, parent: Clip, captions: list[Caption], style: "TextStyle | textstyles.Look",
               y_fraction: float = 0.28) -> list[Clip]:
    """Text clips for the captions, placed on the timeline where the words are heard.
    Captions before or after the visible part of the parent clip are left out."""
    if not captions:
        return []
    look = style if isinstance(style, textstyles.Look) else textstyles.Look(style)
    starts = remap.local_times(parent, [c.start for c in captions])
    ends = remap.local_times(parent, [min(c.end, remap.source_span(parent)) for c in captions])
    fps, minimum = project.fps, ops.min_length(project)
    clips: list[Clip] = []
    for caption, start, end in zip(captions, starts, ends):
        if np.isnan(start):
            continue
        end = parent.duration if np.isnan(end) else end
        a = snap_to_frame(parent.start + start, fps)
        b = snap_to_frame(parent.start + end, fps)
        if clips and a < clips[-1].end:
            a = clips[-1].end  # never overlap the caption before
        b = min(max(b, a + minimum), parent.end)
        if b - a < minimum / 2:
            continue
        clip = Clip(type="text", start=a, duration=b - a, text=caption.text, group=f"captions:{parent.id}")
        textstyles.apply(clip, look)
        clip.transform.y.value = project.height * y_fraction
        clips.append(clip)
    return clips


def place(project: Project, clips: list[Clip]) -> bool:
    """Puts clips on the topmost lane where all of them fit. False if no lane has room."""
    def free(lane: int, clip: Clip) -> bool:
        start = ops.fit(project, lane, clip.start, clip.duration)
        return start is not None and abs(start - clip.start) < 1e-6

    for lane, track in enumerate(project.tracks):
        if all(free(lane, c) for c in clips):
            track.clips.extend(clips)
            return True
    return False


def remove_group(project: Project, group: str) -> int:
    count = 0
    for track in project.tracks:
        keep = [c for c in track.clips if c.group != group]
        count += len(track.clips) - len(keep)
        track.clips = keep
    return count


def add_captions(project: Project, parent: Clip, captions: list[Caption], style: "TextStyle | textstyles.Look", intro: str | None,
                 on_beats: str | None, strength: float = 50.0) -> list[Clip]:
    """Replaces earlier captions of `parent` by new ones. Raises ValueError if they do not fit on the timeline."""
    group = f"captions:{parent.id}"
    backup = [(track, list(track.clips)) for track in project.tracks]
    remove_group(project, group)
    clips = make_clips(project, parent, captions, style)
    if not clips:
        raise ValueError("No words were found in the part of the clip that is on the timeline.")
    if not place(project, clips):
        for track, original in backup:
            track.clips = original
        raise ValueError("There is no lane with enough free space for the captions. Free a lane (or move clips) and try again.")
    for clip in clips:
        if intro:
            fx.apply_intro(project, clip, intro)
        if on_beats:
            times = fx.beats_in_clip(project, clip)
            if times:
                fx.apply_beat_effect(project, clip, on_beats, times, strength)
    return clips


def restyle_group(project: Project, group: str, look: "textstyles.Look") -> None:
    for clip in project.clips():
        if clip.group == group and clip.type == "text":
            textstyles.apply(clip, look)


# --- speech recognition ---------------------------------------------------------------------------------------------------------

_models: dict[str, object] = {}


class TranscribeWorker(QThread):
    status = Signal(str)
    progress = Signal(float)       # 0..1
    finished_ok = Signal(list)     # list[Word]
    failed = Signal(str)

    def __init__(self, path: str, start: float, length: float, model: str, language: str | None, voice_filter: bool) -> None:
        super().__init__()
        self.path, self.start_at, self.length = path, start, length
        self.model_name, self.language, self.voice_filter = model, language, voice_filter
        self._cancel = False

    def cancel(self) -> None:
        self._cancel = True

    def run(self) -> None:
        try:
            self.finished_ok.emit(self._transcribe())
        except _Cancelled:
            self.failed.emit("")
        except ImportError:
            self.failed.emit("The speech recognition library is not installed. Run setup.bat again, or:  pip install faster-whisper")
        except Exception as error:
            self.failed.emit(f"Speech recognition failed: {error}")

    def _transcribe(self) -> list[Word]:
        os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
        self.status.emit("Reading the sound…")
        audio = ffmpeg.decode_mono(self.path, 16000, self.start_at, self.length)
        if len(audio) < 1600:
            raise ValueError("The clip has no sound.")
        if self.model_name not in _models:
            self.status.emit(f"Loading the “{self.model_name}” speech model… (it is downloaded the first time)")
            from faster_whisper import WhisperModel

            _models[self.model_name] = WhisperModel(self.model_name, device="cpu", compute_type="int8")
        model = _models[self.model_name]
        self.status.emit("Listening…")
        segments, _info = model.transcribe(audio, language=self.language, word_timestamps=True, vad_filter=self.voice_filter,
                                           condition_on_previous_text=False, beam_size=1)
        total, words = len(audio) / 16000, []
        for segment in segments:
            if self._cancel:
                raise _Cancelled
            words += [Word(w.word.strip(), float(w.start), float(w.end)) for w in (segment.words or []) if w.word.strip()]
            self.progress.emit(min(1.0, segment.end / total))
        return words


class _Cancelled(Exception):
    pass
