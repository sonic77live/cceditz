"""Automatic editing to the beat: a montage of your footage with a cut on every beat."""

from __future__ import annotations

import random

from . import edit_ops as ops
from .frames import snap_to_frame
from .model import Asset, Clip, Project


def cut_times(project: Project, every: int, start: float, end: float, kind: str = "beats") -> list[float]:
    """Frame-aligned times from `start` to `end`, one on every `every`-th beat of the music on the timeline."""
    beats = [float(b) for b in ops.project_beats(project, kind) if start - 1e-6 <= b <= end + 1e-6]
    chosen = beats[::max(1, every)]
    times = [snap_to_frame(t, project.fps) for t in chosen]
    out: list[float] = []
    for t in times:
        if not out or t - out[-1] >= ops.min_length(project) * 2 - 1e-9:
            out.append(t)
    return out


def montage(project: Project, assets: list[Asset], every: int = 2, start: float = 0.0, end: float | None = None,
            shuffle: bool = True, seed: int = 1, kind: str = "beats") -> list[Clip]:
    """Fills the time from `start` to `end` with clips of the given videos, a new cut on every `every`-th beat.
    The clips go into the topmost lane that is free for the whole stretch. Each video is used one scene after the
    other (continuing where the last piece ended), so scenes do not repeat until the file is used up.
    Returns the new clips (and adds them to the project)."""
    usable = [a for a in assets if a.kind in ("video", "image") and (a.kind == "image" or (a.duration or 0) > 0.2)]
    if not usable:
        raise ValueError("Select at least one video in the media list.")
    if end is None:
        end = max((c.end for c in project.clips() if c.type == "media" and (project.asset(c.asset_id) or Asset("", "", "", "")).kind == "audio"), default=0.0)
    cuts = cut_times(project, every, start, end, kind)
    if len(cuts) < 2:
        raise ValueError("There are no beats in that time. Analyze the music and put it on the timeline first.")
    rng = random.Random(seed)
    order = list(usable)
    cursor = {a.id: 0.0 for a in usable}
    clips: list[Clip] = []
    turn = 0
    for a, b in zip(cuts, cuts[1:] + [end]):
        length = snap_to_frame(b, project.fps) - a
        if length < ops.min_length(project) - 1e-9:
            continue
        if turn % len(order) == 0 and shuffle:
            rng.shuffle(order)
        asset = order[turn % len(order)]
        turn += 1
        clip = ops.make_media_clip(project, asset, a)
        clip.duration = length
        if asset.kind == "video":
            room = max(0.0, ops.asset_length(project, asset) - length)
            position = cursor[asset.id]
            if position > room:
                position = rng.uniform(0, room) if shuffle else 0.0
            clip.source_in = position
            cursor[asset.id] = position + length + rng.uniform(0.2, 1.5)
        clips.append(clip)
    if not clips:
        raise ValueError("Nothing to place.")
    for lane, track in enumerate(project.tracks):
        if all(ops.fit(project, lane, c.start, c.duration) is not None and abs(ops.fit(project, lane, c.start, c.duration) - c.start) < 1e-6 for c in clips):
            track.clips.extend(clips)
            return clips
    raise ValueError("No lane has enough free space for the montage. Free a lane and try again.")
