"""Transition overlays: the light leaks, flashes, film burns, glitches and whips that editors lay over a cut.

An overlay is an adjustment layer (it applies its effects to everything below it) that is a fraction of a second long and
animates itself with keyframes: the amount of its effects rises to a peak and falls again, a lens flare travels across the
picture, a flash changes its color. Everything is ordinary keyframes and effects, so an overlay can be edited afterwards on the
timeline and in the FX tab like anything else.

`place()` puts one on the timeline, centered on the nearest cut (or on the playhead).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from . import animation as an
from . import edit_ops as ops
from .effects import new_effect
from .model import Clip, Effect, Key, Project

E = new_effect


def _pulse(effect: Effect, peak: float, length: float, at: float = 0.5, rise: str = "ease", fall: str = "ease") -> Effect:
    """Animates the amount: 0 at the start, `peak` at `at` (a fraction of the layer), 0 at the end."""
    effect.keys = [Key(0.0, 0.0, rise), Key(length * at, peak, fall), Key(length, 0.0)]
    effect.amount = peak
    return effect


def _sweep(effect: Effect, name: str, start: float, end: float, length: float, ease: str = "ease") -> Effect:
    effect.pkeys[name] = [Key(0.0, start, ease), Key(length, end)]
    effect.params[name] = start
    return effect


def _color_fade(effect: Effect, name: str, colors: list[str], length: float) -> Effect:
    """A color parameter that moves through `colors` over the layer."""
    n = len(colors)
    effect.pkeys[name] = [Key(length * i / (n - 1), float(an.pack_color(c)), "linear") for i, c in enumerate(colors)]
    effect.params[name] = colors[0]
    return effect


def _burst(effect: Effect, length: float) -> Effect:
    """A burst effect (shake, glitch, shockwave ...) that fires when the layer starts."""
    effect.window, effect.length = "start", length
    return effect


@dataclass(frozen=True)
class Overlay:
    duration: float
    anchor: str  # center: peaks in the middle, so it sits on the cut | start: fires at its start, so it starts on the cut
    info: str
    build: Callable[[float], list[Effect]]


def _light_leak(d: float) -> list[Effect]:
    return [_pulse(_color_fade(E("Light leak"), "color", ["#ff7a1a", "#ff3e7a", "#ffd25a"], d), 95, d),
            _pulse(E("Film burn"), 70, d), _pulse(E("Bloom", radius=60), 40, d)]


def _film_burn(d: float) -> list[Effect]:
    return [_pulse(E("Film burn"), 100, d, 0.45), _pulse(E("Dust & scratches", amount_dust=90), 70, d), _pulse(E("Flash", color="#ffb060"), 28, d, 0.45)]


def _flash(d: float) -> list[Effect]:
    return [_pulse(E("Fill", color="#ffffff"), 100, d, 0.3, "ease", "ease")]


def _warm_flash(d: float) -> list[Effect]:
    return [_pulse(_color_fade(E("Fill"), "color", ["#fff1d0", "#ffb36b"], d), 100, d, 0.3), _pulse(E("Bloom", radius=70), 50, d, 0.3)]


def _dip_black(d: float) -> list[Effect]:
    return [_pulse(E("Fill", color="#000000"), 100, d, 0.5)]


def _dip_white(d: float) -> list[Effect]:
    return [_pulse(E("Fill", color="#ffffff"), 100, d, 0.5)]


def _glitch(d: float) -> list[Effect]:
    return [_burst(E("Glitch", amount=95), d), _burst(E("RGB split", amount=85), d), _burst(E("Twitch", amount=55), d),
            _burst(E("Flash", amount=20, color="#ffffff"), d * 0.4)]


def _zoom_whip(d: float) -> list[Effect]:
    return [_pulse(E("Zoom blur"), 95, d, 0.45), _burst(E("Zoom", amount=70), d), _pulse(E("Flash"), 35, d, 0.45)]


def _spin_whip(d: float) -> list[Effect]:
    return [_burst(E("Spin", amount=60), d), _pulse(E("Motion blur", angle=0), 80, d, 0.35), _pulse(E("Zoom blur"), 50, d, 0.35)]


def _shockwave(d: float) -> list[Effect]:
    return [_burst(E("Shockwave", amount=90), d), _burst(E("Flash", amount=30), d * 0.3), _burst(E("Shake", amount=35), d * 0.6)]


def _strobe(d: float) -> list[Effect]:
    return [_pulse(E("Strobe", color="#ffffff", rate=14), 85, d, 0.5)]


def _pixel_burst(d: float) -> list[Effect]:
    return [_burst(E("Pixelate", amount=85), d), _burst(E("RGB split", amount=50), d), _burst(E("Flash", amount=22), d * 0.4)]


def _lens_flare(d: float) -> list[Effect]:
    flare = _sweep(_sweep(_pulse(E("Lens flare", size=26), 100, d, 0.5), "x", 8, 92, d), "y", 24, 36, d)
    return [flare, _pulse(E("Anamorphic streaks"), 70, d, 0.5), _pulse(E("Bloom", radius=45), 35, d, 0.5)]


def _bokeh(d: float) -> list[Effect]:
    return [_pulse(E("Bokeh", count=26, speed=3), 90, d), _pulse(E("Bloom", radius=55), 40, d), _pulse(E("Light leak", color="#ffd9a0"), 40, d)]


def _dust(d: float) -> list[Effect]:
    return [_pulse(E("Dust & scratches", amount_dust=120), 90, d), _pulse(E("Film grain"), 40, d)]


def _blur_dip(d: float) -> list[Effect]:
    return [_pulse(_sweep(E("Gaussian blur", size=55), "size", 8, 70, d * 0.5), 100, d), _pulse(E("Vignette"), 40, d)]


def _hue_pulse(d: float) -> list[Effect]:
    return [_pulse(_sweep(E("Hue shift"), "hue", 0, 300, d), 100, d, 0.5),
            _pulse(_color_fade(E("Flash"), "color", ["#ff2bd6", "#27e0ff"], d), 45, d, 0.5)]


def _vhs_rewind(d: float) -> list[Effect]:
    return [_pulse(E("VHS"), 100, d, 0.5), _pulse(E("Scanlines"), 70, d, 0.5), _pulse(E("RGB split", angle=0), 55, d, 0.5),
            _pulse(E("Flicker"), 40, d, 0.5)]


def _vignette_pulse(d: float) -> list[Effect]:
    return [_pulse(E("Vignette", softness=70), 100, d, 0.5), _pulse(E("Color grade", brightness=-20, contrast=25, saturation=-20), 60, d)]


OVERLAYS: dict[str, Overlay] = {
    "Light leak": Overlay(1.0, "center", "A warm light washes over the cut.", _light_leak),
    "Film burn": Overlay(0.9, "center", "Burnt film with dust and scratches.", _film_burn),
    "Lens flare pass": Overlay(1.1, "center", "A flare travels across the picture.", _lens_flare),
    "Bokeh drift": Overlay(1.2, "center", "Soft lights drift through.", _bokeh),
    "Dust": Overlay(1.0, "center", "Dust and scratches pass over the cut.", _dust),
    "Flash": Overlay(0.35, "center", "A white flash.", _flash),
    "Warm flash": Overlay(0.5, "center", "A flash that fades from cream to amber.", _warm_flash),
    "Dip to black": Overlay(0.8, "center", "Down to black and back.", _dip_black),
    "Dip to white": Overlay(0.8, "center", "Up to white and back.", _dip_white),
    "Strobe": Overlay(0.5, "center", "Fast blinking.", _strobe),
    "Blur dip": Overlay(0.7, "center", "The picture blurs out and in.", _blur_dip),
    "Hue pulse": Overlay(0.6, "center", "Colors spin and a pink-to-cyan flash.", _hue_pulse),
    "Vignette pulse": Overlay(0.8, "center", "The corners close in and open again.", _vignette_pulse),
    "Zoom whip": Overlay(0.45, "start", "Speed lines and a zoom punch.", _zoom_whip),
    "Spin whip": Overlay(0.5, "start", "A spinning whip with motion blur.", _spin_whip),
    "Shockwave": Overlay(0.6, "start", "A ring ripples out from the middle.", _shockwave),
    "Glitch": Overlay(0.4, "start", "Torn slices, color splits and twitches.", _glitch),
    "Pixel burst": Overlay(0.4, "start", "Big pixels for a moment.", _pixel_burst),
    "VHS rewind": Overlay(0.9, "center", "Tape noise and tracking lines.", _vhs_rewind),
}
NAMES = list(OVERLAYS)


def nearest_cut(project: Project, at: float, reach: float = 0.6) -> float | None:
    """The start or end of a picture clip closest to `at` (within `reach` seconds), where an overlay belongs."""
    edges = [t for c in project.clips() if c.type in ("media", "solid", "text", "shape") for t in (c.start, c.end) if t > 1e-6]
    near = [t for t in edges if abs(t - at) <= reach]
    return min(near, key=lambda t: abs(t - at)) if near else None


def build(name: str) -> tuple[Overlay, list[Effect]]:
    overlay = OVERLAYS[name]
    effects = overlay.build(overlay.duration)
    for effect in effects:
        effect.params["_overlay"] = name
    return overlay, effects


def place(project: Project, name: str, at: float) -> Clip | None:
    """Adds the overlay as an adjustment layer on the cut nearest to `at` (or at `at` itself). Returns None if there is no room."""
    overlay, effects = build(name)
    cut = nearest_cut(project, at)
    center = at if cut is None else cut
    start = center - overlay.duration / 2 if overlay.anchor == "center" else center
    start = max(0.0, round(start * project.fps) / project.fps)
    lane = _free_lane(project, start, overlay.duration)
    if lane is None:
        return None
    clip = Clip(type="adjust", start=start, duration=overlay.duration, name=f"{name} overlay")
    clip.effects = effects
    project.tracks[lane].clips.append(clip)
    project.fit_lanes()
    return clip


def _free_lane(project: Project, start: float, duration: float) -> int | None:
    for lane in range(len(project.tracks)):
        fitted = ops.fit(project, lane, start, duration)
        if fitted is not None and abs(fitted - start) < 1e-6:
            return lane
    return None


def blend_as_overlay(clip: Clip, mode: str = "screen") -> None:
    """Makes a clip (a footage overlay: light leaks, grain, dust ...) lie over what is below it, dropping its black."""
    clip.blend = mode
    if clip.type == "media":
        clip.fit = "fill"
