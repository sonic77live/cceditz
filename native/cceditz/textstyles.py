"""Ready-made looks for text: colors, 3D, glow, letter animation and effects, in one click."""

from __future__ import annotations

import copy
from dataclasses import dataclass, field

from . import effects
from .model import Clip, Effect, Project, TextStyle, new_id


@dataclass
class Look:
    style: TextStyle
    effects: list[Effect] = field(default_factory=list)


def _s(project: Project, size: float = 0.125, **kw) -> TextStyle:
    px = min(project.width, project.height) * size * (1.0 if project.width >= project.height else 1.45)
    stroke = kw.pop("stroke", 0.07)
    return TextStyle(size=px, stroke_width=px * stroke, **kw)


def looks(project: Project) -> dict[str, Look]:
    """All looks, sized for the composition. Names are what the user sees."""
    h = min(project.width, project.height) * (1.0 if project.width >= project.height else 1.45)  # (a vertical video is narrow: text may be bigger)
    clean = {
        # --- the clean looks real edits use: light weights, wide tracking, rules and plates instead of outlines and glow
        "Minimal": Look(_s(project, 0.05, font="Segoe UI", weight=300, uppercase=True, color="#ffffff", stroke=0.0, shadow=False,
                           letter_spacing=h * 0.028, anim="Track in", anim_by="line", anim_time=1.1, anim_stagger=0.0)),
        "Editorial": Look(_s(project, 0.085, font="Georgia", italic=True, uppercase=False, color="#f4efe6", stroke=0.0, shadow=True,
                             anim="Line reveal", anim_by="line", anim_time=0.7, anim_stagger=0.12)),
        "Title card": Look(_s(project, 0.11, font="Bahnschrift", weight=600, uppercase=True, color="#ffffff", stroke=0.0, shadow=False,
                              letter_spacing=h * 0.008, rule="both", anim="Wipe", anim_time=0.8)),
        "Lower third": Look(_s(project, 0.045, font="Segoe UI", weight=600, uppercase=False, align="left", color="#ffffff", stroke=0.0,
                               shadow=False, rule="above", anim="Line reveal", anim_by="line", anim_time=0.6, anim_stagger=0.1)),
        "Subtitle": Look(_s(project, 0.048, font="Segoe UI", weight=600, uppercase=False, color="#ffffff", stroke=0.0, shadow=False,
                            bg_color="#000000", bg_opacity=55.0, bg_pad=h * 0.018, bg_radius=h * 0.012, anim="Fade", anim_time=0.2,
                            anim_by="line", anim_stagger=0.0)),
        "Mono tag": Look(_s(project, 0.032, font="Consolas", weight=400, uppercase=True, color="#ffffff", stroke=0.0, shadow=False,
                            letter_spacing=h * 0.012, bg_color="#000000", bg_opacity=70.0, bg_pad=h * 0.014, bg_radius=h * 0.004,
                            anim="Typewriter", anim_stagger=0.03)),
        "Hollow": Look(_s(project, 0.14, font="Bahnschrift", weight=700, uppercase=True, color="#ffffff", stroke=0.012,
                          stroke_color="#ffffff", shadow=False, fill_opacity=0.0, letter_spacing=h * 0.006, anim="Wipe", anim_time=0.9)),
        "Big light": Look(_s(project, 0.2, font="Segoe UI", weight=200, uppercase=False, color="#ffffff", stroke=0.0, shadow=False,
                             letter_spacing=-h * 0.006, anim="Fade", anim_time=1.0)),
        "Documentary": Look(_s(project, 0.048, font="Georgia", uppercase=True, color="#e8e0d0", stroke=0.0, shadow=True,
                               letter_spacing=h * 0.02, rule="below", anim="Fade", anim_time=0.9, anim_by="line", anim_stagger=0.0)),
    }
    return {
        **clean,
        "Phonk": Look(_s(project, font="Impact", anim="Pop", beat="beats", shadow=True)),
        "Red alert": Look(_s(project, font="Impact", color="#ff2b2b", stroke_color="#ffffff", glow_radius=h * 0.03,
                             glow_color="#ff0000", anim="Zoom out", beat="beats")),
        "Neon glow": Look(_s(project, 0.11, font="Arial Black", color="#ffffff", stroke_color="#ff2bd6", stroke=0.035,
                             glow_radius=h * 0.05, glow_color="#ff2bd6", glow_strength=100, shadow=False, anim="Fade",
                             loop="Flicker", loop_amount=35)),
        "Chrome 3D": Look(_s(project, 0.13, font="Impact", fill_mode="chrome", color="#d8f1ff", color2="#4a63a8",
                             stroke_color="#0b1230", stroke=0.035, depth=h * 0.022, depth_color="#0e1a4a", extrude_angle=70,
                             skew=-8, anim="Drop", shadow=True, beat="beats")),
        "Gold 3D": Look(_s(project, 0.13, font="Impact", fill_mode="chrome", color="#fff3b0", color2="#c27a12",
                           stroke_color="#4a2a00", stroke=0.03, depth=h * 0.02, depth_color="#5a3200", extrude_angle=70,
                           glow_radius=h * 0.02, glow_color="#ffb400", glow_strength=45, anim="Pop")),
        "Fire": Look(_s(project, 0.13, font="Impact", fill_mode="gradient", color="#fff200", color2="#ff2d00",
                        gradient_angle=90, stroke_color="#2a0000", stroke=0.05, glow_radius=h * 0.04, glow_color="#ff6a00",
                        loop="Float", loop_amount=40, anim="Rise")),
        "Ice": Look(_s(project, 0.13, font="Impact", fill_mode="gradient", color="#ffffff", color2="#52c8ff",
                       gradient_angle=90, stroke_color="#0a2a66", stroke=0.05, glow_radius=h * 0.035, glow_color="#4dd0ff",
                       anim="Pop", beat="beats")),
        "Glitch RGB": Look(_s(project, 0.12, font="Impact", color="#ffffff", stroke_color="#000000", stroke=0.04,
                              loop="Glitch", loop_amount=60, anim="Glitch"),
                           [effects.new_effect("RGB split", amount=22, window="always")]),
        "Comic": Look(_s(project, 0.12, font="Comic Sans MS", bold=True, color="#ffe600", stroke_color="#111111", stroke=0.06,
                         outline2_width=h * 0.012, outline2_color="#ffffff", skew=-6, depth=h * 0.01, depth_color="#111111",
                         extrude_angle=60, anim="Bounce")),
        "Sticker": Look(_s(project, 0.12, font="Arial Black", color="#ffffff", stroke_color="#111111", stroke=0.05,
                           outline2_width=h * 0.014, outline2_color="#ffffff", shadow=True, anim="Pop")),
        "Hyper": Look(_s(project, 0.13, font="Impact", fill_mode="gradient", color="#ff3df2", color2="#2df3ff",
                         gradient_angle=0, stroke_color="#150033", stroke=0.05, depth=h * 0.014, depth_color="#2a0066",
                         loop="Wave", loop_amount=50, anim="Spin", beat="beats")),
        "Retro 80s": Look(_s(project, 0.12, font="Impact", fill_mode="chrome", color="#ff9ad5", color2="#6a2cff",
                             stroke_color="#ffffff", stroke=0.018, depth=h * 0.012, depth_color="#2b0b66", extrude_angle=45,
                             glow_radius=h * 0.035, glow_color="#ff2bd6", anim="Slide", skew=-10)),
        "Blood": Look(_s(project, 0.13, font="Impact", color="#b30000", stroke_color="#000000", stroke=0.06,
                         glow_radius=h * 0.02, glow_color="#ff0000", glow_strength=50, loop="Shake", loop_amount=25,
                         anim="Drop")),
        "Cinematic": Look(_s(project, 0.07, font="Segoe UI Light", color="#f4efe6", stroke=0.0, letter_spacing=h * 0.03,
                             shadow=True, anim="Fade", anim_time=0.8, anim_stagger=0.06, glow_radius=h * 0.012,
                             glow_strength=35)),
        "Clean": Look(_s(project, 0.065, font="Segoe UI Semibold", uppercase=False, color="#ffffff", stroke=0.0, shadow=True,
                         anim="Rise", anim_by="word", anim_stagger=0.06)),
    }


def style_presets(project: Project) -> dict[str, TextStyle]:
    return {name: look.style for name, look in looks(project).items()}


def apply(clip: Clip, look: Look) -> None:
    """Gives a text clip a look. (The position and the keyframes of the clip are kept.)"""
    clip.style = TextStyle(**vars(look.style))
    clip.effects = []
    for effect in look.effects:
        copied = copy.deepcopy(effect)
        copied.id = new_id()
        clip.effects.append(copied)
