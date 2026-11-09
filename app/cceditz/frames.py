"""Everything on the timeline lives on the frame grid of the composition: a multiple of 1 / fps."""

from __future__ import annotations

import math

from .model import Project


def snap_to_frame(sec: float, fps: int) -> float:
    return round(sec * fps) / fps


def floor_to_frame(sec: float, fps: int) -> float:
    """The frame boundary at or before `sec` (a tiny tolerance avoids float errors like 29.999999 -> 29)."""
    return math.floor(sec * fps + 1e-6) / fps


def timecode(sec: float, fps: int) -> str:
    """m:ss:ff, where ff is the frame within the second."""
    total = round(sec * fps)
    seconds = total // fps
    return f"{seconds // 60}:{seconds % 60:02d}:{total % fps:02d}"


def align_project(project: Project) -> None:
    """Moves the start and length of every clip onto the frame grid (a clip is at least one frame long)."""
    for clip in project.clips():
        clip.start = snap_to_frame(clip.start, project.fps)
        clip.duration = max(1 / project.fps, snap_to_frame(clip.duration, project.fps))
