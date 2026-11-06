"""One-click effect stacks: whole looks (for a clip or an adjustment layer), transitions for the start or end of a
clip, and a "beat pack" that puts a full set of beat-reactive effects over a stretch of the timeline."""

from __future__ import annotations

from . import edit_ops as ops
from .effects import new_effect
from .model import Clip, Effect, Project

E = new_effect


def _look(name: str) -> list[Effect]:
    return {
        # --- grades and finishing, built from the pro effects (Levels, Curves, Color balance, Bloom, Dust, ...)
        "Teal & orange": [E("Color balance", shadows="#2f8a9c", midtones="#808080", highlights="#f0a468"),
                          E("Curves", shadows=-10, highlights=10), E("Vibrance", amount=35), E("Vignette", amount=30),
                          E("Film grain", amount=12)],
        "Clean grade": [E("Curves", shadows=-6, highlights=6), E("Vibrance", amount=28), E("Sharpen", amount=22), E("Bloom", amount=14, radius=35)],
        "Film emulation": [E("Levels", in_black=4, out_black=14, gamma=1.05), E("Color balance", shadows="#5e7a86", midtones="#808080",
                                                                                 highlights="#f4c690"),
                           E("Bloom", amount=28, radius=55, color="#ffb070"), E("Dust & scratches", amount=45, amount_dust=40),
                           E("Film grain", amount=26), E("Vignette", amount=30)],
        "Moody": [E("Curves", blacks=-10, shadows=-22, highlights=-6), E("Color balance", shadows="#27506a", midtones="#808080",
                                                                          highlights="#c9b79a"),
                  E("Vignette", amount=65), E("Film grain", amount=14)],
        "Bleach bypass": [E("Color grade", saturation=-48, contrast=36, brightness=-3), E("Curves", shadows=-14, highlights=14),
                          E("Film grain", amount=22)],
        "Soft diffusion": [E("Bloom", amount=60, radius=70), E("Curves", blacks=14, shadows=0, highlights=-4), E("Vibrance", amount=20)],
        "Fog": [E("Fractal noise", amount=26, scale=3, contrast=30, evolution=0.6, mode="Screen"), E("Bloom", amount=24, radius=50),
                E("Color grade", saturation=-10, contrast=-8)],
        "Lens glow": [E("Lens flare", amount=55, x=76, y=24), E("Anamorphic streaks", amount=40), E("Bloom", amount=30, radius=45)],
        "Light leaks": [E("Film burn", amount=55, window="beats", length=0.5), E("Light leak", amount=30), E("Dust & scratches", amount=35)],
        "Camcorder 2004": [E("Camcorder"), E("VHS", amount=30), E("Lens aberration", amount=35), E("Scanlines", amount=30)],
        "Halftone print": [E("Halftone", amount=100, dot_size=12)],
        "Soft frame": [E("Border", inset=4, thickness=3), E("Vignette", amount=25)],
        "Phonk drift": [E("Zoom", amount=45, window="beats", length=0.22), E("Shake", amount=35, window="beats", length=0.3),
                        E("RGB split", amount=55, window="hits", length=0.18), E("Flash", amount=16, window="beats", length=0.08),
                        E("Color grade", contrast=30, saturation=-25, temperature=10, brightness=-4),
                        E("Vignette", amount=55), E("Film grain", amount=22)],
        "Ronaldo / sports": [E("Zoom", amount=35, window="beats", length=0.2), E("RGB split", amount=30, window="hits", length=0.15),
                             E("Color grade", contrast=28, saturation=32, brightness=4), E("Glow", amount=28, threshold=62, radius=9),
                             E("Sharpen", amount=35), E("Vignette", amount=35)],
        "Movie trailer": [E("Letterbox"), E("Color grade", contrast=22, saturation=-12, temperature=-22, tint=8),
                          E("Vignette", amount=45), E("Film grain", amount=20), E("Glow", amount=18, threshold=70, radius=12)],
        "Warm cinematic": [E("Letterbox"), E("Color grade", contrast=18, saturation=12, temperature=32),
                           E("Light leak", amount=28), E("Vignette", amount=40), E("Film grain", amount=15)],
        "VHS tape": [E("VHS", amount=65), E("RGB split", amount=20, window="always"), E("Film grain", amount=25), E("Flicker", amount=14)],
        "Glitch hits": [E("Glitch", amount=70, window="hits", length=0.25), E("RGB split", amount=60, window="hits", length=0.2),
                        E("Twitch", amount=40, window="hits", length=0.2), E("Flash", amount=20, window="hits", length=0.08)],
        "Neon night": [E("Color grade", contrast=25, saturation=45, temperature=-30), E("Glow", amount=60, threshold=50, radius=12),
                       E("RGB split", amount=12, window="always"), E("Vignette", amount=40)],
        "Black & white drama": [E("Black & white"), E("Color grade", contrast=45), E("Vignette", amount=60), E("Film grain", amount=30),
                                E("Zoom", amount=30, window="beats", length=0.25)],
        "Dream": [E("Glow", amount=70, threshold=35, radius=18), E("Blur", amount=8), E("Color grade", brightness=8, saturation=20, contrast=0),
                  E("Light leak", amount=30)],
        "Bass drop": [E("Zoom", amount=60, window="beats", length=0.25), E("Shockwave", amount=70, window="beats", length=0.5),
                      E("Shake", amount=55, window="beats", length=0.3), E("Flash", amount=25, window="beats", length=0.1)],
    }[name]


LOOKS = ["Teal & orange", "Clean grade", "Film emulation", "Moody", "Bleach bypass", "Soft diffusion", "Fog", "Lens glow",
         "Light leaks", "Camcorder 2004", "Halftone print", "Soft frame", "Phonk drift", "Ronaldo / sports", "Movie trailer", "Warm cinematic", "VHS tape", "Glitch hits", "Neon night",
         "Black & white drama", "Dream", "Bass drop"]


def look(name: str) -> list[Effect]:
    return _look(name)


def _transition(name: str) -> list[Effect]:
    return {
        # --- clean transitions: wipes (they animate the Amount), blur and light
        "Wipe right": [E("Linear wipe", amount=100, length=0.5, angle=0, feather=14)],
        "Wipe down": [E("Linear wipe", amount=100, length=0.5, angle=90, feather=14)],
        "Iris": [E("Iris wipe", amount=100, length=0.55, shape="Circle", feather=6)],
        "Clock": [E("Radial wipe", amount=100, length=0.6, start_angle=270, feather=6)],
        "Blur in": [E("Gaussian blur", amount=90, length=0.4, size=40)],
        "Film burn": [E("Film burn", amount=100, length=0.6), E("Flash", amount=25, length=0.15)],
        "Zoom whip": [E("Zoom blur", amount=90, length=0.3), E("Zoom", amount=70, length=0.3), E("Flash", amount=35, length=0.12)],
        "Spin whip": [E("Spin", amount=55, length=0.3), E("Motion blur", amount=70, length=0.3), E("Zoom", amount=25, length=0.3)],
        "Glitch": [E("Glitch", amount=90, length=0.3), E("RGB split", amount=80, length=0.3), E("Twitch", amount=50, length=0.3)],
        "Shake": [E("Shake", amount=90, length=0.4), E("RGB split", amount=60, length=0.3), E("Flash", amount=25, length=0.1)],
        "Slide": [E("Slide", amount=80, length=0.25, angle=0), E("Motion blur", amount=80, length=0.25, angle=0)],
        "Flash cut": [E("Flash", amount=100, length=0.25)],
        "Blur": [E("Blur", amount=90, length=0.35)],
        "Pixelate": [E("Pixelate", amount=80, length=0.3), E("Flash", amount=20, length=0.15)],
        "Shockwave": [E("Shockwave", amount=90, length=0.5), E("Flash", amount=20, length=0.12)],
    }[name]


TRANSITIONS = ["Wipe right", "Wipe down", "Iris", "Clock", "Blur in", "Film burn", "Zoom whip", "Spin whip", "Glitch", "Shake", "Slide", "Flash cut", "Blur", "Pixelate", "Shockwave"]


def apply_look(clip: Clip, name: str, replace: bool = True) -> None:
    """Gives a clip (usually an adjustment layer) the effects of a look."""
    if replace:
        clip.effects = [e for e in clip.effects if "_transition" in e.params]
    clip.effects += look(name)


def apply_transition(clip: Clip, name: str, where: str) -> None:
    """Puts a transition on the start (`where` = "start") or the end ("end") of a clip."""
    clip.effects = [e for e in clip.effects if not (e.params.get("_transition") and e.window == where)]
    for effect in _transition(name):
        effect.window = where
        effect.params["_transition"] = name
        clip.effects.append(effect)


def clear_transitions(clip: Clip) -> None:
    clip.effects = [e for e in clip.effects if "_transition" not in e.params]


def transition_all_cuts(project: Project, name: str, both_sides: bool = True) -> int:
    """A transition on every cut between two clips that touch each other in a lane."""
    count = 0
    gap = 1.5 / project.fps
    for track in project.tracks:
        clips = sorted((c for c in track.clips if c.type in ("media", "solid")), key=lambda c: c.start)
        for a, b in zip(clips, clips[1:]):
            if abs(b.start - a.end) <= gap:
                apply_transition(b, name, "start")
                if both_sides:
                    apply_transition(a, name, "end")
                count += 1
    return count


def add_adjustment(project: Project, start: float, duration: float) -> Clip | None:
    """An adjustment layer in the top lane that is free for that time."""
    for lane in range(len(project.tracks)):
        if ops.fit(project, lane, start, duration) is not None and abs(ops.fit(project, lane, start, duration) - start) < 1e-6:
            clip = Clip(type="adjust", start=start, duration=duration)
            project.tracks[lane].clips.append(clip)
            return clip
    return None


def beat_pack(project: Project, look_name: str = "Phonk drift") -> Clip | None:
    """An adjustment layer over all the picture on the timeline, with a look. Needs room in one lane."""
    end = max((c.end for c in project.clips() if c.type != "adjust"), default=0.0)
    if end <= 0:
        return None
    clip = add_adjustment(project, 0.0, end)
    if clip is not None:
        apply_look(clip, look_name)
    return clip
