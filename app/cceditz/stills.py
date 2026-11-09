"""Still frames: a picture of a video at one moment, as an image you can put on the timeline.

A still is an ordinary image asset (a PNG in the `stills` folder next to the projects), so it can be moved, trimmed,
animated, given effects, and its background can be removed (see cutout.py).
"""

from __future__ import annotations

import subprocess
from pathlib import Path

from . import edit_ops as ops
from . import ffmpeg, remap
from .frames import snap_to_frame, timecode
from .model import Asset, Clip, Project, new_id
from .storage import data_dir

STILL_SECONDS = 2.0  # how long a still frame put on top of the edit lasts at first


def stills_dir() -> Path:
    folder = data_dir().parent / "stills"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def can_freeze(project: Project, clip: Clip | None) -> bool:
    """A still can be made from a video clip (not from music, text, solids or images)."""
    asset = project.asset(clip.asset_id) if clip is not None and clip.type == "media" else None
    return asset is not None and asset.kind == "video"


def make_still(project: Project, clip: Clip, at: float) -> Asset:
    """Saves the picture of a video clip at timeline time `at` as a PNG (full size of the video) and adds it to the media."""
    if not can_freeze(project, clip):
        raise ValueError("Select a video clip first: a still frame is made from the picture of a video.")
    if not clip.start <= at <= clip.end:
        raise ValueError("Put the playhead on the clip.")
    asset = project.asset(clip.asset_id)
    local = min(max(at - clip.start, 0.0), max(0.0, clip.duration - 1 / project.fps))
    source_time = float(remap.source_time(clip, local))
    path = stills_dir() / f"{new_id()}.png"
    ffmpeg.grab_png(asset.path, source_time, str(path))
    if not path.exists() or path.stat().st_size == 0:
        raise ValueError("The picture could not be read from the file.")
    name = f"{Path(asset.name).stem} · still {timecode(source_time, project.fps)}"
    still = Asset(new_id(), "image", name, str(path), None, asset.width, asset.height, False)
    project.assets.append(still)
    return still


def _place(project: Project, asset: Asset, start: float, duration: float, prefer_lane: int) -> Clip | None:
    """Puts an image clip on the lane above `prefer_lane` if it has room, otherwise on the nearest lane that has."""
    lanes = sorted(range(len(project.tracks)), key=lambda lane: (lane >= prefer_lane, abs(lane - (prefer_lane - 1))))
    for lane in lanes:
        spot = ops.fit(project, lane, start, duration)
        if spot is not None and abs(spot - start) < 1e-6:
            clip = Clip(type="media", start=spot, duration=duration, asset_id=asset.id)
            project.tracks[lane].clips.append(clip)
            return clip
    return None


def still_on_top(project: Project, clip: Clip, at: float, duration: float = STILL_SECONDS) -> Clip:
    """A still of the video at `at`, placed above it from `at` on (a pop-in, a cut-out, a hold over the moving picture)."""
    at = snap_to_frame(at, project.fps)
    length = snap_to_frame(duration, project.fps)
    still = make_still(project, clip, at)
    placed = _place(project, still, at, length, project.lane_of(clip.id))
    if placed is None:
        project.assets.remove(still)
        Path(still.path).unlink(missing_ok=True)
        raise ValueError("There is no free lane at the playhead for the still frame. Make room on the timeline first.")
    return placed


def freeze_rest(project: Project, clip: Clip, at: float) -> Clip:
    """Freezes the video at `at`: the rest of the clip is replaced by a still of that moment (same lane, same length)."""
    at = snap_to_frame(at, project.fps)
    if not clip.start + 1 / project.fps <= at < clip.end - 1 / project.fps + 1e-9:
        raise ValueError("Put the playhead inside the clip (not at its very start or end) to freeze it there.")
    still = make_still(project, clip, at)
    lane = project.lane_of(clip.id)
    right = ops.split_clip(project, clip, at)
    if right is None:
        project.assets.remove(still)
        raise ValueError("The clip could not be cut at the playhead.")
    ops.remove_clip(project, right.id)  # (the part after the freeze is replaced by the still)
    frozen = Clip(type="media", start=at, duration=right.duration, asset_id=still.id)
    project.tracks[lane].clips.append(frozen)
    return frozen
