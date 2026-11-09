"""Transition overlays, animated colors / shape and text settings, and keyframes of effects on the timeline."""

import os
import unittest

import numpy as np

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from cceditz import animation as an
from cceditz import edit_ops as ops
from cceditz import effects as fx
from cceditz import overlays
from cceditz.compositor import compose
from cceditz.model import Clip, Key, Project, Prop

app = QApplication.instance() or QApplication([])


def picture(project, t, w=160, h=90):
    image = compose(project, t, w, h, lambda c, l: None)
    ptr = image.constBits()
    return np.frombuffer(ptr, dtype=np.uint8).reshape(h, image.bytesPerLine() // 4, 4)[:, :w, :3].astype(int)


def two_clips() -> Project:
    p = Project(name="o", width=160, height=90, fps=30)
    a = Clip("solid", 0.0, 2.0, color="#3050a0", color2="#e0e0ff", gradient="linear")
    b = Clip("solid", 2.0, 2.0, color="#a05030", color2="#201010", gradient="radial")
    p.tracks[1].clips += [a, b]
    return p


class OverlayTests(unittest.TestCase):
    def test_every_overlay_is_valid_and_changes_the_picture(self):
        for name in overlays.NAMES:
            with self.subTest(name):
                project = two_clips()
                before = picture(project, 2.1)
                clip = overlays.place(project, name, 2.0)
                self.assertIsNotNone(clip, name)
                self.assertEqual(clip.type, "adjust")
                self.assertTrue(clip.effects)
                for effect in clip.effects:
                    self.assertIn(effect.type, fx.SPECS)
                # somewhere during the overlay the picture differs from the plain cut
                moments = [clip.start + clip.duration * f for f in (0.05, 0.15, 0.3, 0.5, 0.7)]
                moments = [m for m in moments if 0 < m < 3.9]
                diff = max(int(np.abs(picture(project, m) - picture(two_clips(), m)).sum()) for m in moments)
                self.assertGreater(diff, 0, name)

    def test_overlay_sits_on_the_cut(self):
        project = two_clips()
        clip = overlays.place(project, "Flash", 1.8)  # near the cut at 2.0
        self.assertAlmostEqual(clip.start + clip.duration / 2, 2.0, delta=0.04)
        far = overlays.place(two_clips(), "Flash", 3.0)  # no cut near: it is centered on the playhead
        self.assertAlmostEqual(far.start + far.duration / 2, 3.0, delta=0.04)

    def test_overlay_fades_in_and_out(self):
        project = two_clips()
        clip = overlays.place(project, "Dip to black", 2.0)
        mid = picture(project, clip.start + clip.duration / 2).mean()
        edge = picture(project, clip.start + 1 / 30).mean()
        self.assertLess(mid, 8)         # the middle is black
        self.assertGreater(edge, 40)    # the start is still the picture

    def test_blend_as_overlay(self):
        clip = Clip("media", 0, 2)
        overlays.blend_as_overlay(clip)
        self.assertEqual((clip.blend, clip.fit), ("screen", "fill"))


class AnimatedSettingsTests(unittest.TestCase):
    def test_color_parameter_animates(self):
        e = fx.new_effect("Flash", color="#ff0000")
        e.pkeys["color"] = [Key(0, float(an.pack_color("#ff0000"))), Key(2, float(an.pack_color("#0000ff")))]
        self.assertEqual(fx.at_time(e, 0).params["color"], "#ff0000")
        self.assertEqual(fx.at_time(e, 2).params["color"], "#0000ff")
        self.assertEqual(fx.at_time(e, 1).params["color"], "#800080")

    def test_shape_size_animates_in_the_picture(self):
        p = Project(name="s", width=160, height=90, fps=30)
        shape = Clip("shape", 0, 2, sh_kind="rect", sh_w=20, sh_h=20, color="#ffffff")
        p.tracks[1].clips.append(shape)
        an.edit_prop(shape, "sh_w", an.toggle_animated, 0.0)
        an.edit_prop(shape, "sh_w", lambda prop, t: an.set_value(prop, t, 120), 1.0)

        def width(t):
            row = picture(p, t)[45, :, 0]
            return int((row > 128).sum())

        self.assertLess(width(0.0), 30)
        self.assertGreater(width(1.0), 100)
        self.assertEqual(shape.sh_w, 20)  # the stored setting is the value it had when animation started

    def test_text_size_animates(self):
        clip = Clip("text", 0, 2, text="A")
        clip.style.size = 50
        an.edit_prop(clip, "text_size", an.toggle_animated, 0.0)
        an.edit_prop(clip, "text_size", lambda prop, t: an.set_value(prop, t, 150), 2.0)
        self.assertEqual(an.resolve(clip, 0.0).style.size, 50)
        self.assertEqual(an.resolve(clip, 2.0).style.size, 150)
        self.assertEqual(an.resolve(clip, 1.0).style.size, 100)
        self.assertEqual(clip.style.size, 50)

    def test_turning_animation_off_keeps_the_current_value(self):
        clip = Clip("shape", 0, 2, sh_w=100)
        an.edit_prop(clip, "sh_w", an.toggle_animated, 0.0)
        an.edit_prop(clip, "sh_w", lambda prop, t: an.set_value(prop, t, 300), 2.0)
        an.edit_prop(clip, "sh_w", an.toggle_animated, 1.0)
        self.assertEqual(clip.sh_w, 200)
        self.assertFalse(clip.transform.sh_w.keys)

    def test_saved_and_loaded(self):
        p = Project(name="s", width=160, height=90)
        shape = Clip("shape", 0, 2, sh_w=20)
        an.edit_prop(shape, "sh_w", an.toggle_animated, 0.0)
        an.edit_prop(shape, "sh_w", lambda prop, t: an.set_value(prop, t, 90), 1.0)
        p.tracks[1].clips.append(shape)
        back = Project.from_dict(p.to_dict()).tracks[1].clips[0]
        self.assertEqual([k.value for k in back.transform.sh_w.keys], [20, 90])


class ClipKeysTests(unittest.TestCase):
    def clip(self) -> Clip:
        clip = Clip("solid", 0, 4)
        clip.transform.x = Prop(0, [Key(0, 0), Key(2, 50)])
        glow = fx.new_effect("Glow")
        glow.keys = [Key(0.5, 10), Key(1.5, 80)]
        flash = fx.new_effect("Flash", color="#ff0000")
        flash.pkeys["color"] = [Key(1, float(an.pack_color("#ff0000"))), Key(3, float(an.pack_color("#00ff00")))]
        flash.pkeys["amount_unknown"] = []
        clip.effects = [glow, flash]
        return clip

    def test_all_animated_properties_are_listed(self):
        labels = [r.label for r in an.clip_refs(self.clip())]
        self.assertEqual(labels, ["Position X", "Glow · Amount", "Flash · Color"])

    def test_delete_effect_keys_keeps_value(self):
        clip = self.clip()
        ids = {k.id for k in clip.effects[0].keys}
        an.clip_remove_keys(clip, ids, 1.0)
        self.assertEqual(clip.effects[0].keys, [])
        self.assertAlmostEqual(clip.effects[0].amount, 45.0)  # the value at 1 s

    def test_delete_all_color_keys_keeps_color(self):
        clip = self.clip()
        ids = {k.id for k in clip.effects[1].pkeys["color"]}
        an.clip_remove_keys(clip, ids, 2.0)
        self.assertNotIn("color", clip.effects[1].pkeys)
        self.assertEqual(clip.effects[1].params["color"], "#808000")

    def test_trim_shifts_effect_keys(self):
        clip = self.clip()
        an.clip_shift(clip, -0.5)
        self.assertEqual([k.time for k in clip.effects[0].keys], [0.0, 1.0])
        self.assertEqual([k.time for k in clip.transform.x.keys], [-0.5, 1.5])

    def test_split_cuts_effect_keys(self):
        p = Project(name="x", width=160, height=90)
        clip = self.clip()
        p.tracks[1].clips.append(clip)
        right = ops.split_clip(p, clip, 1.0)
        self.assertEqual([round(k.time, 3) for k in clip.effects[0].keys], [0.5, 1.0])
        self.assertEqual([round(k.time, 3) for k in right.effects[0].keys], [0.0, 0.5])
        self.assertAlmostEqual(clip.effects[0].keys[-1].value, right.effects[0].keys[0].value)
        colors = right.effects[1].pkeys["color"]
        self.assertEqual(an.unpack_color(colors[0].value), an.color_at([Key(0, float(an.pack_color("#ff0000"))), Key(2, float(an.pack_color("#00ff00")))], 0.0, "")[:0] or "#ff0000")

    def test_set_ease_on_effect_keys(self):
        clip = self.clip()
        ids = {clip.effects[0].keys[0].id}
        an.clip_set_ease(clip, ids, "hold")
        self.assertEqual(clip.effects[0].keys[0].ease, "hold")


class TimelineKeysTests(unittest.TestCase):
    def setUp(self):
        from cceditz.session import Session
        from cceditz.ui.timeline import TimelineCanvas

        self.project = Project(name="t", width=160, height=90, fps=30)
        self.clip = Clip("solid", 0, 4)
        self.project.tracks[1].clips.append(self.clip)
        glow = fx.new_effect("Glow")
        glow.keys = [Key(0.5, 10), Key(1.5, 80)]
        self.clip.effects = [glow]
        self.session = Session(self.project) if "project" in Session.__init__.__code__.co_varnames else Session()
        self.session.project = self.project
        self.canvas = TimelineCanvas(self.session)
        self.session.select(self.clip.id)

    def test_copy_and_paste_keyframes_onto_another_property(self):
        refs = {r.label: r for r in an.clip_refs(self.clip)}
        self.canvas.selected_keys = {k.id for k in refs["Glow · Amount"].prop.keys}
        self.assertTrue(self.canvas.copy_keys())
        self.session.player.time = 2.0
        self.canvas.selected_keys = set()
        self.assertTrue(self.canvas.paste_keys())
        times = [round(k.time, 3) for k in self.clip.effects[0].keys]
        self.assertEqual(times, [0.5, 1.5, 2.0, 3.0])

    def test_nudge_and_ease_shortcuts(self):
        keys = self.clip.effects[0].keys
        self.canvas.selected_keys = {keys[0].id}
        self.canvas.nudge_keys(3)
        self.assertAlmostEqual(keys[0].time, 0.6)
        self.canvas.set_ease("ease_in")
        self.assertEqual(keys[0].ease, "ease_in")


if __name__ == "__main__":
    unittest.main()
