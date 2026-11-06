"""Editing rules that do not depend on the user interface: snapping, keeping clips from overlapping,
splitting, adding clips. The timeline widget calls these."""

from __future__ import annotations

import copy

import numpy as np

from . import remap
from .animation import split_keys
from .frames import floor_to_frame, snap_to_frame
from .model import Asset, Clip, Project, TextStyle, new_id

EPS = 1e-6
STILL_LENGTH = 5.0  # seconds a still image gets when it is added to the timeline


def clip_label(project: Project, clip: Clip) -> str:
    """The name of a layer as shown in lists: its own name, or what it is (a file name, the text, Solid, ...)."""
    if clip.name:
        return clip.name
    if clip.type == "text":
        return (clip.text.replace("\n", " ") or "Text")[:24]
    if clip.type == "media":
        asset = project.asset(clip.asset_id)
        return asset.name if asset else "Missing media"
    return {"solid": "Solid", "adjust": "Adjustment layer", "null": "Null"}.get(clip.type, clip.type.title())


def layer_choices(project: Project, exclude: str = "") -> list[tuple[str, str]]:
    """(id, "lane. name") for every layer, top lane first; used by the parent and track matte lists."""
    found = []
    for lane, track in enumerate(project.tracks):
        for clip in sorted(track.clips, key=lambda c: c.start):
            if clip.id != exclude:
                found.append((clip.id, f"{lane + 1}. {clip_label(project, clip)}"))
    return found


def min_length(project: Project) -> float:
    return 1 / project.fps  # one frame


# --- Beats of the music on the timeline -------------------------------------------------------------

_beat_cache: dict[tuple, np.ndarray] = {}


def clip_beat_times(project: Project, clip: Clip, kind: str = "beats") -> np.ndarray:
    """Timeline times of the beats (or `hits`) of the file a clip plays, for the part of the file the clip shows.
    The speed of the clip and the manual beat offset are taken into account."""
    asset = project.asset(clip.asset_id) if clip.type == "media" else None
    marks = getattr(asset, kind, None) if asset else None
    if not marks:
        return np.empty(0)
    speed, mapping = clip.transform.speed, clip.transform.time_map
    key = (clip.id, kind, clip.start, clip.duration, clip.source_in, asset.beat_offset, len(marks), marks[0], marks[-1],
           speed.value, tuple((k.time, k.value, k.ease) for k in speed.keys),
           tuple((k.time, k.value, k.ease) for k in mapping.keys))
    cached = _beat_cache.get(key)
    if cached is None:
        rel = np.asarray(marks, dtype=float) + asset.beat_offset - clip.source_in
        local = remap.local_times(clip, rel)
        cached = clip.start + local[~np.isnan(local)]
        if len(_beat_cache) > 64:
            _beat_cache.clear()
        _beat_cache[key] = cached
    return cached


def beat_source_ids(project: Project) -> set[str] | None:
    """The assets whose beats the timeline uses: the song that was chosen in the Beats tab (`project.beat_asset`). If none was
    chosen (older projects), the analyzed music files, or if there are none, every analyzed file. None: all of them."""
    chosen = project.asset(project.beat_asset) if project.beat_asset else None
    if chosen is not None:
        return {chosen.id}
    analyzed = [a for a in project.assets if a.beats]
    music = [a for a in analyzed if a.kind == "audio"]
    return {a.id for a in (music or analyzed)} if analyzed else None


def project_beats(project: Project, kind: str = "beats") -> np.ndarray:
    """The beat times of the project: those of the clips that play the chosen song (see `beat_source_ids`). Other clips,
    such as videos with their own sound, have no say in the beats."""
    sources = beat_source_ids(project)
    found = [clip_beat_times(project, clip, kind) for clip in project.clips() if sources is None or clip.asset_id in sources]
    found = [f for f in found if len(f)]
    return np.unique(np.concatenate(found)) if found else np.empty(0)


# --- Snapping: to 0, the playhead, the edges of other clips and the beats ------------------------------------


def _ignored(ignore) -> set[str]:
    if not ignore:
        return set()
    return {ignore} if isinstance(ignore, str) else set(ignore)


def snap_points(project: Project, playhead: float, ignore_id=None) -> list[float]:
    """Where things snap to. `ignore_id` is a clip id or several (the clips being moved)."""
    points = [0.0, playhead]
    skip = _ignored(ignore_id)
    for clip in project.clips():
        if clip.id not in skip:
            points += [clip.start, clip.end]
    points += project.markers
    if project.snap_beats:
        points += project_beats(project).tolist()
    return points


def nearest(project: Project, sec: float, playhead: float, tolerance: float, ignore_id=None) -> float | None:
    best = min(snap_points(project, playhead, ignore_id), key=lambda p: abs(p - sec))
    return best if abs(best - sec) <= tolerance else None


def snap_clip(project: Project, start: float, duration: float, playhead: float, tolerance: float, ignore_id=None) -> float:
    """Snaps the start or the end of a clip, whichever is closer to a snap point."""
    a = nearest(project, start, playhead, tolerance, ignore_id)
    if a is not None:
        return a
    b = nearest(project, start + duration, playhead, tolerance, ignore_id)
    return b - duration if b is not None else start


def touching(project: Project, start: float, duration: float, playhead: float, ignore_id=None) -> float | None:
    """The snap point a clip at `start` is touching, if any (for the guide line)."""
    for p in snap_points(project, playhead, ignore_id):
        if abs(p - start) < EPS or abs(p - (start + duration)) < EPS:
            return p
    return None


# --- No overlapping: clips in a lane never share time ----------------------------------------------


def fit(project: Project, lane: int, start: float, duration: float, ignore_id: str | None = None) -> float | None:
    """The free start closest to `start` where a clip of `duration` fits in `lane`, or None."""
    others = sorted((c for c in project.tracks[lane].clips if c.id != ignore_id), key=lambda c: c.start)
    gaps: list[tuple[float, float]] = []
    gap_start = 0.0
    for c in others:
        gaps.append((gap_start, c.start))
        gap_start = c.end
    gaps.append((gap_start, float("inf")))

    best: float | None = None
    for lo, hi in gaps:
        if hi - lo < duration - EPS:
            continue
        s = min(max(start, lo), hi - duration)
        if best is None or abs(s - start) < abs(best - start):
            best = s
    return best


def group_fits(project: Project, placements: list[tuple[Clip, int, float]]) -> bool:
    """Can all these clips go to (lane, start) at once? They may only overlap each other's old places, never the
    clips that stay."""
    moving = {c.id for c, _, _ in placements}
    spans: dict[int, list[tuple[float, float]]] = {}
    for clip, lane, start in placements:
        if not 0 <= lane < len(project.tracks) or start < -EPS:
            return False
        spans.setdefault(lane, []).append((start, start + clip.duration))
    for lane, taken in spans.items():
        staying = [(c.start, c.end) for c in project.tracks[lane].clips if c.id not in moving]
        for a0, a1 in taken:
            if any(a0 < b1 - EPS and b0 < a1 - EPS for b0, b1 in staying):
                return False
    return True


def neighbours(project: Project, clip: Clip) -> tuple[float, float]:
    """(end of the previous clip, start of the next clip) in the same lane, so trimming cannot run into them."""
    prev_end, next_start = 0.0, float("inf")
    lane = project.lane_of(clip.id)
    for c in project.tracks[lane].clips if lane >= 0 else []:
        if c.id == clip.id:
            continue
        if c.start >= clip.start:
            next_start = min(next_start, c.start)
        else:
            prev_end = max(prev_end, c.end)
    return prev_end, next_start


# --- Lengths ---------------------------------------------------------------------------------------


def asset_length(project: Project, asset: Asset) -> float:
    if asset.kind == "image" or not asset.duration:
        return STILL_LENGTH
    return max(min_length(project), floor_to_frame(asset.duration, project.fps))


def max_length(project: Project, clip: Clip) -> float:
    """How long a clip may get: video and audio cannot run past the end of their file.
    With a speed change the clip uses the file faster or slower, so it gets shorter or longer accordingly."""
    asset = project.asset(clip.asset_id) if clip.type == "media" else None
    if asset is None or asset.kind == "image":
        return float("inf")
    if remap.has_map(clip):
        return float("inf")  # the curve says where in the file we are; past its last key the picture just holds
    available = asset_length(project, asset) - clip.source_in
    if remap.is_plain(clip):
        return available
    speed = clip.transform.speed
    if not speed.keys:
        return available / (speed.value / 100) if speed.value > 1e-9 else float("inf")
    hi = max(clip.duration, 1.0)
    while remap.integral(speed, hi) < available:
        hi *= 2
        if hi > 1e5:
            return float("inf")  # the speed drops to zero: the file never runs out
    lo = 0.0
    for _ in range(40):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if remap.integral(speed, mid) < available else (lo, mid)
    return lo


def clamp_map(project: Project, clip: Clip) -> None:
    """Keeps the time-remap keys inside the file (a key cannot point before its start or after its end)."""
    asset = project.asset(clip.asset_id) if clip.type == "media" else None
    if asset is None or not asset.duration:
        return
    for key in clip.transform.time_map.keys:
        key.value = min(max(0.0, key.value), asset.duration)


def clamp_to_source(project: Project, clip: Clip) -> None:
    """Shortens a clip that would run past the end of its file (after its speed was changed)."""
    limit = max_length(project, clip)
    if clip.duration > limit:
        clip.duration = max(min_length(project), floor_to_frame(limit, project.fps))


# --- Changing the project ----------------------------------------------------------------------------


def make_media_clip(project: Project, asset: Asset, start: float) -> Clip:
    return Clip(type="media", start=start, duration=asset_length(project, asset), asset_id=asset.id)


def split_clip(project: Project, clip: Clip, at: float) -> Clip | None:
    """Cuts one clip at the timeline time `at`. Returns the new right part (None if the cut is too close to an end)."""
    margin = min_length(project)
    cut = at - clip.start
    if cut <= margin or cut >= clip.duration - margin:
        return None
    track = project.tracks[project.lane_of(clip.id)]
    right = copy.deepcopy(clip)
    right.id = new_id()
    right.start = at
    right.duration = clip.duration - cut
    if right.type == "media":
        right.source_in += float(remap.source_offset(clip, cut))  # (a speed change moves through the file faster or slower)
    split_keys(clip.transform, right.transform, cut)
    clip.duration = cut
    track.clips.append(right)
    return right


def split(project: Project, playhead: float, selected_id=None) -> bool:
    """Cuts the selected clip(s) at the playhead (or every clip under the playhead if none is selected)."""
    changed = False
    only = _ignored(selected_id)
    for clip in list(project.clips()):
        if (only and clip.id not in only) or clip.locked:
            continue
        changed |= split_clip(project, clip, playhead) is not None
    return changed


def split_at_times(project: Project, clip: Clip, times) -> int:
    """Cuts a clip at all the given timeline times (snapped to frames). Returns the number of cuts."""
    cuts, current = 0, clip
    for t in sorted({snap_to_frame(float(t), project.fps) for t in times}):
        if not (current.start < t < current.end):
            continue
        right = split_clip(project, current, t)
        if right is not None:
            current, cuts = right, cuts + 1
    return cuts


def cut_to_beats(project: Project, clip: Clip, every: int = 1, kind: str = "beats") -> int:
    """Cuts a clip on every `every`-th beat of the music on the timeline."""
    beats = project_beats(project, kind)
    if every > 1 and len(beats):
        beats = beats[::every]
    return split_at_times(project, clip, [b for b in beats if clip.start < b < clip.end])


def snap_start_to_beat(project: Project, clip: Clip, kind: str = "beats") -> bool:
    """Moves a clip so that its start is on the nearest beat (if it fits there)."""
    beats = project_beats(project, kind)
    if not len(beats):
        return False
    target = snap_to_frame(float(beats[np.argmin(np.abs(beats - clip.start))]), project.fps)
    start = fit(project, project.lane_of(clip.id), target, clip.duration, clip.id)
    if start is None or abs(start - target) > 1e-6:
        return False
    clip.start = start
    return True


def add_solid(project: Project, playhead: float, duration: float = 5.0) -> Clip | None:
    """Adds a solid at the playhead, in the top lane that has room for it there."""
    options = []
    for lane in range(len(project.tracks)):
        start = fit(project, lane, playhead, duration)
        if start is not None:
            options.append((abs(start - playhead), lane, start))
    if not options:
        return None
    _, lane, start = min(options)
    clip = Clip(type="solid", start=start, duration=duration)
    project.tracks[lane].clips.append(clip)
    return clip


def add_text(project: Project, playhead: float, text: str = "TEXT", duration: float = 2.0) -> Clip | None:
    """Adds a text clip at the playhead, in the top lane that has room for it there."""
    options = []
    for lane in range(len(project.tracks)):
        start = fit(project, lane, playhead, duration)
        if start is not None:
            options.append((abs(start - playhead), lane, start))
    if not options:
        return None
    _, lane, start = min(options)
    # a clean default (not Impact with a fat outline): pick a look in the Text tab for anything louder
    style = TextStyle(font="Segoe UI", weight=600, size=project.height / 11, uppercase=False, stroke_width=0.0, shadow=False)
    clip = Clip(type="text", start=start, duration=duration, text=text, style=style)
    project.tracks[lane].clips.append(clip)
    return clip


def add_shape(project: Project, playhead: float, kind: str = "rect", duration: float = 5.0) -> Clip | None:
    """Adds a shape layer (rectangle, ellipse, line, polygon, star) at the playhead."""
    clip = add_solid(project, playhead, duration)
    if clip is None:
        return None
    clip.type, clip.sh_kind = "shape", kind
    side = min(project.width, project.height)
    clip.color = "#ffffff"
    if kind == "line":
        clip.sh_w, clip.sh_h, clip.sh_stroke_w, clip.sh_fill, clip.sh_cap = project.width * 0.5, 0.0, max(4.0, side / 90), False, "round"
    elif kind == "rect":
        clip.sh_w, clip.sh_h = project.width * 0.4, side * 0.3
    else:
        clip.sh_w = clip.sh_h = side * 0.35
    return clip


def add_null(project: Project, playhead: float, duration: float = 5.0) -> Clip | None:
    """Adds a null layer (invisible; other layers can be parented to it) at the playhead."""
    clip = add_solid(project, playhead, duration)
    if clip is not None:
        clip.type = "null"
    return clip


def remove_clip(project: Project, clip_id: str) -> None:
    for track in project.tracks:
        track.clips = [c for c in track.clips if c.id != clip_id]
    for c in project.clips():  # layers that followed or were cut out by it let go
        if c.parent == clip_id:
            c.parent = ""
        if c.matte_id == clip_id:
            c.matte_id, c.matte = "", "none"


# --- markers ------------------------------------------------------------------------------------------


def toggle_marker(project: Project, sec: float, fps: float) -> None:
    """Adds a marker at `sec`, or removes the one that is within two frames of it."""
    near = [m for m in project.markers if abs(m - sec) <= 2 / fps]
    if near:
        project.markers = [m for m in project.markers if m not in near]
    else:
        project.markers = sorted([*project.markers, round(sec, 4)])


# --- copy, paste, duplicate -------------------------------------------------------------------------------


def copy_clips(project: Project, ids: list[str]) -> list[Clip]:
    """Independent copies of the clips (a clipboard). Parent and matte links to clips that are not copied are cut."""
    chosen = [c for c in project.clips() if c.id in set(ids)]
    lanes = {c.id: project.lane_of(c.id) for c in chosen}
    copies = []
    for clip in chosen:
        c = copy.deepcopy(clip)
        c.lane_hint = lanes[clip.id]  # (a plain attribute: only used by paste)
        copies.append(c)
    keep = {c.id for c in copies}
    for c in copies:
        if c.parent not in keep:
            c.parent = ""
        if c.matte_id not in keep:
            c.matte_id, c.matte = "", "none"
    return copies


def _renew(clip: Clip) -> Clip:
    for e in clip.effects:
        e.id = new_id()
        for k in e.keys:
            k.id = new_id()
    for prop in clip.transform.props():
        for k in prop.keys:
            k.id = new_id()
    return clip


def paste_clips(project: Project, clipboard: list[Clip], at: float) -> list[Clip]:
    """Puts copies of the clipboard on the timeline, the earliest starting at `at`. Each keeps its lane if it is free there,
    otherwise it goes to the nearest lane with room. Links between the pasted clips are kept (to the new copies)."""
    if not clipboard:
        return []
    first = min(c.start for c in clipboard)
    ids: dict[str, str] = {}
    made: list[tuple[Clip, int]] = []
    for original in sorted(clipboard, key=lambda c: (c.start, getattr(c, "lane_hint", 0))):
        clip = _renew(copy.deepcopy(original))
        ids[original.id] = clip.id = new_id()
        clip.start = max(0.0, at + original.start - first)
        made.append((clip, getattr(original, "lane_hint", 0)))
    for clip, _ in made:
        clip.parent = ids.get(clip.parent, "")
        if clip.matte_id in ids:
            clip.matte_id = ids[clip.matte_id]
        else:
            clip.matte_id, clip.matte = "", "none"
    placed = []
    for clip, hint in made:
        project.fit_lanes()
        lanes = sorted(range(len(project.tracks)), key=lambda i: (abs(i - hint), i))
        for lane in lanes:
            spot = fit(project, lane, clip.start, clip.duration)
            if spot is not None and abs(spot - clip.start) < EPS:
                project.tracks[lane].clips.append(clip)
                break
        else:  # no lane has the room at this moment: the nearest free spot of the lowest lane
            lane = len(project.tracks) - 1
            clip.start = fit(project, lane, clip.start, clip.duration) or clip.start
            project.tracks[lane].clips.append(clip)
        placed.append(clip)
    project.fit_lanes()
    return placed


def paste_effects(source: Clip, targets: list[Clip]) -> None:
    """Gives copies of the effects of `source` (with their keyframes) to the targets, after the ones they already have."""
    for target in targets:
        if target is source:
            continue
        for effect in source.effects:
            e = copy.deepcopy(effect)
            e.id = new_id()
            for k in [*e.keys, *(k for ks in e.pkeys.values() for k in ks)]:
                k.id = new_id()
            target.effects.append(e)


def move_to_lane(project: Project, clip: Clip, lane: int) -> None:
    current = project.lane_of(clip.id)
    if current == lane or current < 0:
        return
    project.tracks[current].clips = [c for c in project.tracks[current].clips if c.id != clip.id]
    project.tracks[lane].clips.append(clip)
