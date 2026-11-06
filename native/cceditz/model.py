"""The project data model. Plain dataclasses that convert to and from JSON.

All times are in seconds. A project stores references (file paths) to the media files, not copies.
"""

from __future__ import annotations

import time
import uuid
from dataclasses import asdict, dataclass, field


def new_id() -> str:
    return str(uuid.uuid4())


@dataclass
class Key:
    time: float  # seconds from the start of the clip
    value: float
    ease: str = "linear"  # how the value moves to the next key: linear | ease | hold
    id: str = field(default_factory=new_id)


@dataclass
class Prop:
    """A number that is either constant (`value`) or animated (`keys`).

    Two "expressions" can sit on top of it, as in After Effects: `wiggle_amp` / `wiggle_freq` add smooth random movement
    (amplitude in the unit of the property, frequency in wiggles per second), and `loop` repeats the keyframes after the last
    key (cycle | pingpong | offset; "none" = off)."""

    value: float
    keys: list[Key] = field(default_factory=list)
    wiggle_amp: float = 0.0
    wiggle_freq: float = 0.0
    loop: str = "none"
    seed: int = 0


@dataclass
class Transform:
    """x, y: pixels from the center of the composition. scale, opacity: percent. rotation: degrees.
    speed: playback speed of a media clip in percent (time remapping; animate it for speed ramps)."""

    x: Prop = field(default_factory=lambda: Prop(0))
    y: Prop = field(default_factory=lambda: Prop(0))
    scale: Prop = field(default_factory=lambda: Prop(100))
    rotation: Prop = field(default_factory=lambda: Prop(0))
    opacity: Prop = field(default_factory=lambda: Prop(100))
    speed: Prop = field(default_factory=lambda: Prop(100))
    rot_x: Prop = field(default_factory=lambda: Prop(0))  # 3D tilt around the horizontal axis, degrees
    rot_y: Prop = field(default_factory=lambda: Prop(0))  # 3D turn around the vertical axis, degrees
    # Time remap, as in After Effects: the moment of the FILE (seconds from its start) that is shown at each moment of the
    # clip. Active as soon as it has keys (then `speed` is ignored); the curve may run backwards or stand still.
    time_map: Prop = field(default_factory=lambda: Prop(0))
    # Anchor point (pixels, in the layer's own picture, from its center): the point that position, scale and rotation act on.
    anchor_x: Prop = field(default_factory=lambda: Prop(0))
    anchor_y: Prop = field(default_factory=lambda: Prop(0))
    # Trim paths of a shape layer (percent of the outline): animate them for lines that draw themselves on.
    trim_start: Prop = field(default_factory=lambda: Prop(0))
    trim_end: Prop = field(default_factory=lambda: Prop(100))
    gain: Prop = field(default_factory=lambda: Prop(100))  # audio level in percent (keyframe it to duck music under a hit)
    # Settings of a clip that can be animated too (shape size, text look, motion blur). Without keys the clip's own setting is
    # used (`Clip.sh_w`, `TextStyle.size`, ...); with keys the animation replaces it (see animation.CLIP_ATTRS). The `value` of these is unused.
    sh_w: Prop = field(default_factory=lambda: Prop(0))
    sh_h: Prop = field(default_factory=lambda: Prop(0))
    sh_radius: Prop = field(default_factory=lambda: Prop(0))
    sh_inner: Prop = field(default_factory=lambda: Prop(0))
    sh_stroke_w: Prop = field(default_factory=lambda: Prop(0))
    motion_blur: Prop = field(default_factory=lambda: Prop(0))
    text_size: Prop = field(default_factory=lambda: Prop(0))
    text_spacing: Prop = field(default_factory=lambda: Prop(0))
    text_stroke: Prop = field(default_factory=lambda: Prop(0))
    text_skew: Prop = field(default_factory=lambda: Prop(0))
    text_glow: Prop = field(default_factory=lambda: Prop(0))

    def props(self) -> list[Prop]:
        return [getattr(self, name) for name in PROP_NAMES]


PROP_NAMES = ["x", "y", "scale", "rotation", "opacity", "speed", "rot_x", "rot_y", "time_map", "anchor_x", "anchor_y", "trim_start", "trim_end", "gain",
              "sh_w", "sh_h", "sh_radius", "sh_inner", "sh_stroke_w", "motion_blur", "text_size", "text_spacing", "text_stroke", "text_skew", "text_glow"]


@dataclass
class TextStyle:
    font: str = "Impact"
    size: float = 120.0  # pixels, in composition pixels
    bold: bool = False
    italic: bool = False
    uppercase: bool = True
    color: str = "#ffffff"
    stroke_color: str = "#000000"
    stroke_width: float = 8.0  # pixels around the letters
    shadow: bool = True
    # --- fill
    fill_mode: str = "solid"  # solid | gradient
    color2: str = "#ff2bd6"  # the gradient runs from `color` to `color2`
    gradient_angle: float = 90.0  # degrees; 90 = top to bottom
    # --- outlines, glow, 3D
    outline2_width: float = 0.0  # a second outline around the first
    outline2_color: str = "#ffffff"
    glow_radius: float = 0.0  # pixels
    glow_color: str = "#ffffff"
    glow_strength: float = 80.0  # percent
    depth: float = 0.0  # 3D extrusion in pixels
    depth_color: str = ""  # empty = a darker shade of the text color
    extrude_angle: float = 60.0  # degrees; 90 = straight down
    # --- layout
    letter_spacing: float = 0.0  # pixels
    line_height: float = 1.0
    skew: float = 0.0  # degrees
    weight: int = 0  # font weight 100 (thin) .. 900 (black); 0 = regular, or bold when `bold` is on
    align: str = "center"  # left | center | right (of several lines)
    word_spacing: float = 0.0  # extra pixels between words
    box_width: float = 0.0  # lines wrap at this width in pixels (0 = most of the frame)
    fill_opacity: float = 100.0  # percent: 0 with an outline gives hollow letters
    # --- clean extras: a thin rule above / below the text, and a box behind it (subtitles, lower thirds)
    rule: str = "none"  # none | above | below | both
    rule_color: str = ""  # "" = the text color
    bg_color: str = ""  # "" = no box
    bg_opacity: float = 60.0
    bg_pad: float = 24.0  # pixels
    bg_radius: float = 12.0
    # --- animation of the letters (no keyframes needed)
    anim: str = "None"  # how the letters appear, see textfx.INTROS
    anim_by: str = "char"  # char | word | line
    anim_time: float = 0.35  # seconds each letter takes
    anim_stagger: float = 0.04  # seconds between letters
    anim_out: bool = False  # play the animation backwards at the end of the clip
    loop: str = "None"  # a continuous motion, see textfx.LOOPS
    loop_amount: float = 50.0
    beat: str = "off"  # off | beats | hits: the text kicks on every beat of the music
    beat_amount: float = 50.0


@dataclass
class Effect:
    """A visual effect on a clip (see effects.py). It is on all the time, or only at the start / end of the
    clip, or on every beat / hit of the music (`window`; `length` is how long it lasts each time)."""

    type: str
    amount: float = 50.0
    window: str = "always"  # always | start | end | beats | hits
    length: float = 0.25  # seconds
    params: dict = field(default_factory=dict)
    enabled: bool = True
    id: str = field(default_factory=new_id)
    keys: list[Key] = field(default_factory=list)  # keyframes of the amount (seconds from the clip start); empty = `amount`
    pkeys: dict = field(default_factory=dict)  # keyframes of number parameters: {name: [Key, ...]}; the value in `params` is used without keys


MASK_PROPS = ["x", "y", "width", "height", "rotation", "feather", "expansion", "opacity"]


@dataclass
class Mask:
    """A mask on a layer (see masks.py). Position and size are in pixels of the layer, from its center; every number can be animated."""

    shape: str = "rect"  # rect | ellipse | polygon
    mode: str = "add"  # add | subtract | intersect | difference
    invert: bool = False
    enabled: bool = True
    name: str = ""
    roundness: float = 0.0  # rectangle corner radius in pixels
    points: list = field(default_factory=list)  # polygon vertices as fractions (-1..1) of half the width and height
    x: Prop = field(default_factory=lambda: Prop(0))
    y: Prop = field(default_factory=lambda: Prop(0))
    width: Prop = field(default_factory=lambda: Prop(400))
    height: Prop = field(default_factory=lambda: Prop(300))
    rotation: Prop = field(default_factory=lambda: Prop(0))
    feather: Prop = field(default_factory=lambda: Prop(0))  # soft edge, pixels
    expansion: Prop = field(default_factory=lambda: Prop(0))  # grows (+) or shrinks (-) the shape, pixels
    opacity: Prop = field(default_factory=lambda: Prop(100))
    id: str = field(default_factory=new_id)


@dataclass
class Asset:
    id: str
    kind: str  # video | audio | image
    name: str
    path: str
    duration: float | None = None  # seconds; None for still images
    width: int = 0
    height: int = 0
    has_audio: bool = False
    fps: float = 0.0  # frame rate of a video file (0 = unknown)
    # Beat analysis (see beats.py). Times are in seconds of the file.
    bpm: float = 0.0
    beats: list[float] = field(default_factory=list)
    hits: list[float] = field(default_factory=list)  # strong sound onsets (kicks, cowbells, ...)
    accents: list[float] = field(default_factory=list)  # the big hits only
    bars: list[float] = field(default_factory=list)     # the first beat of every bar
    parts: list[float] = field(default_factory=list)    # where the music changes (drops, breakdowns, new verses)
    breaks: list[float] = field(default_factory=list)   # where the music stops for a moment, and where it comes back
    beat_offset: float = 0.0  # manual shift of all beats and hits
    # Cut-outs (see cutout.py): `origin` is the asset this picture was cut out of, `matte` the settings that were used.
    origin: str = ""
    matte: dict = field(default_factory=dict)

    @property
    def everything(self) -> list[float]:
        """Every point where an edit could cut: the beats, the big hits, the bars, the parts and the breaks."""
        merged: list[float] = []
        for t in sorted(self.beats + self.accents + self.bars + self.parts + self.breaks):
            if not merged or t - merged[-1] >= 0.06:
                merged.append(t)
        return merged


@dataclass
class Clip:
    type: str  # media | solid | shape | text | adjust (an adjustment layer: its effects apply to everything below it) | null (an invisible
    #            layer that other layers can be parented to)
    start: float
    duration: float
    transform: Transform = field(default_factory=Transform)
    asset_id: str = ""  # media clips
    source_in: float = 0.0  # media clips: where in the file the clip starts
    volume: float = 1.0  # media clips
    color: str = "#7c6cff"  # solid clips; the fill of a shape
    color2: str = "#000000"  # solids: the second color of a gradient
    gradient: str = "none"  # solids: none | linear | radial
    gradient_angle: float = 90.0  # solids: degrees; 90 = top to bottom
    # --- shape layers (type "shape")
    sh_kind: str = "rect"  # rect | ellipse | line | polygon | star
    sh_w: float = 400.0
    sh_h: float = 300.0
    sh_radius: float = 0.0  # rounded corners of a rectangle
    sh_sides: int = 5  # points of a polygon or star
    sh_inner: float = 45.0  # star: inner radius in percent
    sh_fill: bool = True
    sh_stroke: str = "#ffffff"
    sh_stroke_w: float = 0.0
    sh_cap: str = "flat"  # flat | round: the ends of a stroked line
    text: str = ""  # text clips
    style: TextStyle = field(default_factory=TextStyle)  # text clips
    effects: list[Effect] = field(default_factory=list)
    masks: list[Mask] = field(default_factory=list)  # applied before the effects, in order
    blend: str = "normal"  # normal | add | screen | multiply | overlay | lighten | darken | difference
    fit: str = "fit"  # fit | fill | stretch | blur (a blurred copy fills the space around the picture)
    fade_in: float = 0.0  # seconds of sound fade
    fade_out: float = 0.0
    group: str = ""  # clips made together (generated captions) share a group, so they can be restyled at once
    id: str = field(default_factory=new_id)
    # --- layer switches and relations, as in After Effects
    name: str = ""  # a name of your own ("" = the default one)
    visible: bool = True  # the eye: a hidden layer is not drawn
    solo: bool = False  # while any layer is soloed, only soloed layers are drawn
    motion_blur: float = 0.0  # shutter angle in degrees (0 = off, 180 = the usual film look, 360 = a full frame)
    parent: str = ""  # id of the layer whose position, rotation and scale this layer follows
    matte: str = "none"  # none | alpha | alpha_inv | luma | luma_inv: cut this layer out with the layer `matte_id`
    matte_id: str = ""
    locked: bool = False  # a locked layer cannot be moved, trimmed, split or deleted (it can still be selected and edited)
    muted: bool = False  # the speaker: a muted layer plays no sound (and is not exported with sound)
    lane_hint: int = field(default=0, repr=False, compare=False)  # (only used by copy / paste; not saved)

    @property
    def end(self) -> float:
        return self.start + self.duration


@dataclass
class Track:
    clips: list[Clip] = field(default_factory=list)
    id: str = field(default_factory=new_id)


@dataclass
class Project:
    name: str
    id: str = field(default_factory=new_id)
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    width: int = 1920
    height: int = 1080
    fps: int = 30
    background: str = "#000000"
    snap_beats: bool = True  # the timeline snaps to the beats of music clips
    beat_asset: str = ""  # the song whose beats the timeline uses ("" = the analyzed music, whatever it is)
    assets: list[Asset] = field(default_factory=list)
    markers: list[float] = field(default_factory=list)  # seconds; the timeline snaps to them
    work_in: float = 0.0   # the work area: what is looped in the preview and what is exported (work_out 0 = the whole edit)
    work_out: float = 0.0
    # The first track is the top lane of the timeline and is drawn on top of the others.
    tracks: list[Track] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.fit_lanes()

    def fit_lanes(self) -> None:
        """Unlimited lanes, like After Effects: always one empty lane below the last used one (and at least LANES)."""
        used = max((i + 1 for i, t in enumerate(self.tracks) if t.clips), default=0)
        want = max(LANES, used + 1)
        while len(self.tracks) < want:
            self.tracks.append(Track())
        while len(self.tracks) > want and not self.tracks[-1].clips:
            self.tracks.pop()

    def asset(self, asset_id: str) -> Asset | None:
        return next((a for a in self.assets if a.id == asset_id), None)

    def clips(self) -> list[Clip]:
        return [c for t in self.tracks for c in t.clips]

    def lane_of(self, clip_id: str) -> int:
        for i, track in enumerate(self.tracks):
            if any(c.id == clip_id for c in track.clips):
                return i
        return -1

    def find_clip(self, clip_id: str | None) -> Clip | None:
        return next((c for c in self.clips() if c.id == clip_id), None) if clip_id else None

    def duration(self) -> float:
        return max((c.end for c in self.clips()), default=0.0)

    def work_range(self) -> tuple[float, float]:
        """(start, end) of the work area, or the whole edit when none is set."""
        end = self.duration()
        lo, hi = max(0.0, self.work_in), min(end, self.work_out)
        if self.work_out > self.work_in + 1e-6 and hi > lo + 1e-6:
            return lo, hi
        return 0.0, end

    def layers_bottom_up(self) -> list[Clip]:
        """All clips in drawing order: the bottom lane first, so higher lanes are drawn on top."""
        return [c for t in reversed(self.tracks) for c in t.clips]

    # --- JSON -------------------------------------------------------------------------------

    def to_dict(self) -> dict:
        data = asdict(self)
        for track in data["tracks"]:
            for clip in track["clips"]:
                clip.pop("lane_hint", None)
        return data

    @staticmethod
    def from_dict(data: dict) -> "Project":
        def prop(d: dict) -> Prop:
            return Prop(d["value"], [Key(**k) for k in d.get("keys", [])], d.get("wiggle_amp", 0.0), d.get("wiggle_freq", 0.0),
                        d.get("loop", "none"), d.get("seed", 0))

        def transform(d: dict) -> Transform:
            return Transform(**{name: prop(d[name]) for name in PROP_NAMES if name in d})

        def clip(d: dict) -> Clip:
            d = dict(d)
            d["transform"] = transform(d.get("transform", {}))
            d["style"] = TextStyle(**d["style"]) if "style" in d else TextStyle()
            d["masks"] = [Mask(**{**m, **{n: prop(m[n]) for n in MASK_PROPS if n in m}}) for m in d.get("masks", [])]
            d["effects"] = [Effect(**{**e, "keys": [Key(**k) for k in e.get("keys", [])],
                                      "pkeys": {n: [Key(**k) for k in ks] for n, ks in e.get("pkeys", {}).items()}})
                            for e in d.get("effects", [])]
            return Clip(**d)

        project = Project(
            name=data["name"],
            id=data["id"],
            created_at=data.get("created_at", time.time()),
            updated_at=data.get("updated_at", time.time()),
            width=data.get("width", 1920),
            height=data.get("height", 1080),
            fps=data.get("fps", 30),
            background=data.get("background", "#000000"),
            snap_beats=data.get("snap_beats", True),
            beat_asset=data.get("beat_asset", ""),
            markers=list(data.get("markers", [])),
            work_in=data.get("work_in", 0.0),
            work_out=data.get("work_out", 0.0),
            assets=[Asset(**{k: v for k, v in a.items() if k in Asset.__dataclass_fields__}) for a in data.get("assets", [])],
            tracks=[Track(id=t["id"], clips=[clip(c) for c in t.get("clips", [])]) for t in data.get("tracks", [])],
        )
        return project

    def copy_state_from(self, other: "Project") -> None:
        """Replaces all content with that of `other` (used by undo/redo)."""
        self.__dict__.update(other.__dict__)


LANES = 5
