"""After-Effects style control: anchor point, parenting and null layers, track mattes, motion blur, layer switches,
easing curves, wiggle / loop, effect-amount keyframes, markers."""

import os
import unittest

import numpy as np

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from cceditz import animation as an
from cceditz import edit_ops as ops
from cceditz import effects
from cceditz.compositor import compose, would_loop
from cceditz.model import Clip, Effect, Key, Project, Prop

app = QApplication.instance() or QApplication([])
NO_FRAMES = lambda c, l: None
W, H = 320, 180


def project(**kw):
    return Project(name="ae", width=W, height=H, fps=30, background="#000000", **kw)


def rgb(image, x, y):
    c = image.pixelColor(x, y)
    return c.red(), c.green(), c.blue()


def solid(project, lane, color, scale=20.0, x=0.0, y=0.0, start=0.0, duration=4.0):
    """A solid that shows as a small square (the solid is full frame; scale shrinks it)."""
    clip = Clip("solid", start, duration, color=color)
    clip.transform.scale.value = scale
    clip.transform.x.value = x
    clip.transform.y.value = y
    project.tracks[lane].clips.append(clip)
    return clip


class EasingTests(unittest.TestCase):
    def test_every_ease_runs_from_0_to_1(self):
        for kind in list(an.EASES) + ["bezier:0.9,0,0.1,1"]:
            if kind == "hold":
                continue
            self.assertAlmostEqual(an.ease_curve(kind, 0.0), 0.0, places=6, msg=kind)
            self.assertAlmostEqual(an.ease_curve(kind, 1.0), 1.0, places=6, msg=kind)

    def test_shapes(self):
        self.assertGreater(an.ease_curve("ease_out", 0.3), 0.3)
        self.assertLess(an.ease_curve("ease_in", 0.3), 0.3)
        self.assertGreater(an.ease_curve("back_out", 0.6), 1.0)  # overshoots
        self.assertLess(an.ease_curve("back_in", 0.2), 0.0)       # anticipates
        self.assertAlmostEqual(an.ease_curve("bezier:0.25,0.25,0.75,0.75", 0.4), 0.4, places=3)  # a straight line

    def test_keys_use_the_ease_of_the_first_key(self):
        p = Prop(0, [Key(0, 0, "ease_out"), Key(1, 100)])
        self.assertAlmostEqual(an.value_at(p, 0.5), 87.5, places=3)
        p = Prop(0, [Key(0, 0, "hold"), Key(1, 100)])
        self.assertEqual(an.value_at(p, 0.99), 0)

    def test_bad_bezier_text_does_not_crash(self):
        self.assertTrue(0 <= an.ease_curve("bezier:nonsense", 0.5) <= 1)


class ExpressionTests(unittest.TestCase):
    def test_loop_modes(self):
        keys = [Key(0, 0), Key(1, 10)]
        cycle, ping, off = (Prop(0, [Key(k.time, k.value) for k in keys], loop=m) for m in ("cycle", "pingpong", "offset"))
        self.assertAlmostEqual(an.value_at(cycle, 1.25), 2.5)
        self.assertAlmostEqual(an.value_at(ping, 1.25), 7.5)
        self.assertAlmostEqual(an.value_at(off, 2.5), 25.0)
        self.assertAlmostEqual(an.value_at(Prop(0, keys), 5.0), 10.0)  # no loop: holds

    def test_wiggle_is_deterministic_bounded_and_seeded(self):
        a, b = Prop(50), Prop(50)
        an.set_wiggle(a, 20, 3)
        an.set_wiggle(b, 20, 3)
        b.seed = a.seed + 12345
        values = [an.value_at(a, t / 30) for t in range(300)]
        self.assertEqual(values, [an.value_at(a, t / 30) for t in range(300)])
        self.assertTrue(all(30 - 1e-6 <= v <= 70 + 1e-6 for v in values))
        self.assertGreater(max(values) - min(values), 15)
        self.assertNotEqual(values[:20], [an.value_at(b, t / 30) for t in range(20)])

    def test_no_wiggle_without_both_numbers(self):
        p = Prop(5)
        p.wiggle_amp = 10
        self.assertEqual(an.value_at(p, 1.0), 5)

    def test_saved_and_loaded(self):
        pr = project()
        c = solid(pr, 0, "#ffffff")
        an.set_wiggle(c.transform.x, 30, 2)
        c.transform.x.keys = [Key(0, 0, "bezier:0.9,0,0.1,1"), Key(1, 5)]
        c.transform.x.loop = "pingpong"
        c.transform.anchor_x.value = 40
        c.effects.append(effects.new_effect("Shake"))
        c.effects[0].keys = [Key(0, 0), Key(1, 100)]
        c.parent, c.name, c.motion_blur, c.solo, c.visible = "abc", "Hero", 180, True, False
        pr.markers = [1.5]
        pr.work_in, pr.work_out = 1.0, 2.0
        back = Project.from_dict(pr.to_dict())
        d = back.tracks[0].clips[0]
        self.assertEqual(d.transform.x.loop, "pingpong")
        self.assertEqual(d.transform.x.wiggle_amp, 30)
        self.assertEqual(d.transform.x.seed, c.transform.x.seed)
        self.assertEqual(d.transform.x.keys[0].ease, "bezier:0.9,0,0.1,1")
        self.assertEqual(d.transform.anchor_x.value, 40)
        self.assertEqual([k.value for k in d.effects[0].keys], [0, 100])
        self.assertEqual((d.parent, d.name, d.motion_blur, d.solo, d.visible), ("abc", "Hero", 180, True, False))
        self.assertEqual((back.markers, back.work_in, back.work_out), ([1.5], 1.0, 2.0))

    def test_old_projects_still_load(self):
        old = project().to_dict()
        for t in old["tracks"]:
            for c in t["clips"]:
                c.pop("parent", None)
        back = Project.from_dict(old)
        self.assertEqual(back.markers, [])


class AnchorTests(unittest.TestCase):
    def test_scale_acts_around_the_anchor(self):
        pr = project()
        c = solid(pr, 0, "#ff0000", scale=50)  # a 160x90 box, centered
        c.transform.anchor_x.value = -160 * 0.0
        before = compose(pr, 0.5, W, H, NO_FRAMES)
        self.assertEqual(rgb(before, 10, 10), (0, 0, 0))
        self.assertEqual(rgb(before, 160, 90), (255, 0, 0))
        # anchor at the left edge of the (full-frame) layer: the picture grows from there, so its left edge stays at x=-160+...
        c.transform.anchor_x.value = -160.0   # left edge of the layer
        c.transform.x.value = -160.0           # ... sits at the left edge of the frame
        after = compose(pr, 0.5, W, H, NO_FRAMES)
        self.assertEqual(rgb(after, 5, 90), (255, 0, 0))     # starts at the left edge of the frame
        self.assertEqual(rgb(after, 150, 90), (255, 0, 0))   # 50 % of 320 wide = up to x=160
        self.assertEqual(rgb(after, 200, 90), (0, 0, 0))
        c.transform.scale.value = 100
        full = compose(pr, 0.5, W, H, NO_FRAMES)
        self.assertEqual(rgb(full, 300, 90), (255, 0, 0))


class ParentTests(unittest.TestCase):
    def test_child_follows_the_parent(self):
        pr = project()
        child = solid(pr, 0, "#00ff00", scale=10)
        null = Clip("null", 0.0, 4.0)
        pr.tracks[1].clips.append(null)
        child.parent = null.id
        self.assertEqual(rgb(compose(pr, 0.5, W, H, NO_FRAMES), 160, 90), (0, 255, 0))
        null.transform.x.value = 100  # project pixels (= canvas pixels here)
        image = compose(pr, 0.5, W, H, NO_FRAMES)
        self.assertEqual(rgb(image, 160, 90), (0, 0, 0))
        self.assertEqual(rgb(image, 260, 90), (0, 255, 0))

    def test_parent_rotation_swings_the_child_around_the_parent(self):
        pr = project()
        child = solid(pr, 0, "#0000ff", scale=10, x=60)
        null = Clip("null", 0.0, 4.0)
        pr.tracks[1].clips.append(null)
        child.parent = null.id
        null.transform.rotation.value = 90
        image = compose(pr, 0.5, W, H, NO_FRAMES)
        # 90 degrees clockwise: (60, 0) -> (0, 60) (down)
        self.assertEqual(rgb(image, 160, 90 + 60), (0, 0, 255))
        self.assertEqual(rgb(image, 220, 90), (0, 0, 0))

    def test_parent_scale_and_chain(self):
        pr = project()
        child = solid(pr, 0, "#ffffff", scale=10, x=40)
        mid, top = Clip("null", 0.0, 4.0), Clip("null", 0.0, 4.0)
        pr.tracks[1].clips.append(mid)
        pr.tracks[2].clips.append(top)
        child.parent, mid.parent = mid.id, top.id
        top.transform.scale.value = 200
        image = compose(pr, 0.5, W, H, NO_FRAMES)
        self.assertEqual(rgb(image, 160 + 80, 90), (255, 255, 255))  # x = 40 doubled
        self.assertEqual(rgb(image, 160 + 40, 90), (0, 0, 0))

    def test_cycles_are_refused_and_harmless(self):
        pr = project()
        a, b = solid(pr, 0, "#ffffff"), solid(pr, 1, "#ffffff")
        b.parent = a.id
        self.assertTrue(would_loop(pr, a, b.id))
        self.assertTrue(would_loop(pr, a, a.id))
        self.assertFalse(would_loop(pr, b, ""))
        a.parent = b.id  # (forced by hand)
        compose(pr, 0.5, W, H, NO_FRAMES)  # must not hang

    def test_null_is_never_drawn_and_hidden_layers_are_skipped(self):
        pr = project()
        pr.tracks[0].clips.append(Clip("null", 0.0, 4.0))
        c = solid(pr, 1, "#ff0000", scale=100)
        self.assertEqual(rgb(compose(pr, 0.5, W, H, NO_FRAMES), 5, 5), (255, 0, 0))
        c.visible = False
        self.assertEqual(rgb(compose(pr, 0.5, W, H, NO_FRAMES), 5, 5), (0, 0, 0))

    def test_solo(self):
        pr = project()
        a = solid(pr, 0, "#ff0000", scale=100)
        b = solid(pr, 1, "#00ff00", scale=100)
        self.assertEqual(rgb(compose(pr, 0.5, W, H, NO_FRAMES), 5, 5), (255, 0, 0))
        b.solo = True
        self.assertEqual(rgb(compose(pr, 0.5, W, H, NO_FRAMES), 5, 5), (0, 255, 0))
        a.solo = True
        self.assertEqual(rgb(compose(pr, 0.5, W, H, NO_FRAMES), 5, 5), (255, 0, 0))


class MatteTests(unittest.TestCase):
    def test_alpha_matte_cuts_the_layer_and_hides_the_matte(self):
        pr = project()
        matte = solid(pr, 1, "#ffffff", scale=50)            # a box in the middle
        layer = solid(pr, 0, "#ff0000", scale=100)            # full-frame red
        layer.matte, layer.matte_id = "alpha", matte.id
        # (lane 0 is on top; the matte lane is below, but is hidden anyway)
        image = compose(pr, 0.5, W, H, NO_FRAMES)
        self.assertEqual(rgb(image, 160, 90), (255, 0, 0))
        self.assertEqual(rgb(image, 10, 10), (0, 0, 0))
        layer.matte = "alpha_inv"
        image = compose(pr, 0.5, W, H, NO_FRAMES)
        self.assertEqual(rgb(image, 160, 90), (0, 0, 0))
        self.assertEqual(rgb(image, 10, 10), (255, 0, 0))

    def test_luma_matte(self):
        pr = project()
        dark = solid(pr, 1, "#000000", scale=100)
        layer = solid(pr, 0, "#ff0000", scale=100)
        layer.matte, layer.matte_id = "luma", dark.id
        self.assertEqual(rgb(compose(pr, 0.5, W, H, NO_FRAMES), 160, 90), (0, 0, 0))
        dark.color = "#ffffff"
        self.assertEqual(rgb(compose(pr, 0.5, W, H, NO_FRAMES), 160, 90), (255, 0, 0))
        layer.matte = "luma_inv"
        self.assertEqual(rgb(compose(pr, 0.5, W, H, NO_FRAMES), 160, 90), (0, 0, 0))

    def test_matte_that_is_not_there_hides_the_layer(self):
        pr = project()
        matte = solid(pr, 1, "#ffffff", scale=100, start=0, duration=1)
        layer = solid(pr, 0, "#ff0000", scale=100, start=0, duration=3)
        layer.matte, layer.matte_id = "alpha", matte.id
        self.assertEqual(rgb(compose(pr, 0.5, W, H, NO_FRAMES), 160, 90), (255, 0, 0))
        self.assertEqual(rgb(compose(pr, 2.0, W, H, NO_FRAMES), 160, 90), (0, 0, 0))

    def test_text_as_matte(self):
        pr = project()
        text = Clip("text", 0.0, 4.0, text="WWWW")
        text.style.size = 60
        pr.tracks[1].clips.append(text)
        layer = solid(pr, 0, "#00ff00", scale=100)
        layer.matte, layer.matte_id = "alpha", text.id
        image = compose(pr, 0.5, W, H, NO_FRAMES)
        a = np.frombuffer(image.constBits(), dtype=np.uint8).reshape(H, image.bytesPerLine() // 4, 4)[:, :W]
        green = int((a[..., 1] > 200).sum())
        self.assertTrue(200 < green < W * H * 0.8, green)


class MotionBlurTests(unittest.TestCase):
    def make(self, blur):
        pr = project()
        c = solid(pr, 0, "#ffffff", scale=100)
        c.transform.scale.value = 15
        c.transform.x.keys = [Key(0.0, -150), Key(1.0, 150)]  # 300 px per second = 10 px per frame
        c.motion_blur = blur
        return pr, c

    def test_blur_smears_a_moving_layer(self):
        sharp = compose(self.make(0)[0], 0.5, W, H, NO_FRAMES)
        blurred = compose(self.make(360)[0], 0.5, W, H, NO_FRAMES)

        def grey_pixels(image):
            a = np.frombuffer(image.constBits(), dtype=np.uint8).reshape(H, image.bytesPerLine() // 4, 4)[:, :W]
            mid = a[90, :, 0]
            return int(((mid > 10) & (mid < 245)).sum()), int((mid > 10).sum())

        self.assertEqual(grey_pixels(sharp)[0] <= 2, True)
        grey, lit = grey_pixels(blurred)
        self.assertGreater(grey, 6)
        self.assertGreater(lit, grey_pixels(sharp)[1])  # wider than the sharp box

    def test_no_blur_when_nothing_moves(self):
        pr, c = self.make(360)
        c.transform.x.keys = []
        c.transform.x.value = 0
        image = compose(pr, 0.5, W, H, NO_FRAMES)
        self.assertEqual(rgb(image, 160, 90), (255, 255, 255))
        self.assertEqual(rgb(image, 100, 90), (0, 0, 0))

    def test_blur_keeps_the_center_frame_in_the_middle(self):
        pr, c = self.make(180)
        image = compose(pr, 0.5, W, H, NO_FRAMES)
        xs = [x for x in range(W) if rgb(image, x, 90)[0] > 20]
        self.assertAlmostEqual((min(xs) + max(xs)) / 2, 160, delta=4)


class EffectKeyframeTests(unittest.TestCase):
    def test_amount_follows_its_keys(self):
        e = effects.new_effect("Flash", window="always", color="#ffffff")
        e.amount = 10
        self.assertEqual(effects.at_time(e, 0.5).amount, 10)
        e.keys = [Key(0.0, 0), Key(1.0, 100)]
        self.assertAlmostEqual(effects.at_time(e, 0.5).amount, 50)
        self.assertEqual(e.amount, 10)  # the effect itself is untouched

    def test_animated_flash_gets_brighter(self):
        pr = project()
        c = solid(pr, 0, "#000000", scale=100)
        e = effects.new_effect("Flash", window="always", color="#ffffff")
        e.keys = [Key(0.0, 0), Key(2.0, 100)]
        c.effects.append(e)
        early = rgb(compose(pr, 0.2, W, H, NO_FRAMES), 160, 90)[0]
        late = rgb(compose(pr, 1.8, W, H, NO_FRAMES), 160, 90)[0]
        self.assertLess(early, late)
        self.assertGreater(late, 150)

    def test_animated_camera_effect_amount(self):
        pr = project()
        c = solid(pr, 0, "#ffffff", scale=100)
        e = effects.new_effect("Zoom", window="always")
        e.keys = [Key(0.0, 0), Key(1.0, 100)]
        c.effects.append(e)
        ctx = effects.Context(pr, 0.5, W, H)
        self.assertGreater(effects.geometry(c.effects, ctx, c, 1.0)[2], effects.geometry(c.effects, ctx, c, 0.1)[2])


class MarkerTests(unittest.TestCase):
    def test_markers_are_snap_points(self):
        pr = project()
        pr.markers = [2.0]
        self.assertIn(2.0, ops.snap_points(pr, 0.0))
        self.assertEqual(ops.nearest(pr, 2.02, 0.0, 0.1), 2.0)

    def test_toggle_marker(self):
        pr = project()
        ops.toggle_marker(pr, 1.0, 30)
        ops.toggle_marker(pr, 3.0, 30)
        self.assertEqual(pr.markers, [1.0, 3.0])
        ops.toggle_marker(pr, 1.01, 30)  # close to an existing one: removes it
        self.assertEqual(pr.markers, [3.0])

    def test_work_area(self):
        pr = project()
        solid(pr, 0, "#ffffff", duration=10)
        self.assertEqual(pr.work_range(), (0.0, 10.0))
        pr.work_in, pr.work_out = 2.0, 5.0
        self.assertEqual(pr.work_range(), (2.0, 5.0))
        pr.work_out = 50.0
        self.assertEqual(pr.work_range(), (2.0, 10.0))


class CopyPasteTests(unittest.TestCase):
    def test_duplicate_gets_new_ids_and_a_free_spot(self):
        pr = project()
        c = solid(pr, 0, "#ff0000", start=1.0, duration=2.0)
        c.effects.append(effects.new_effect("Shake"))
        copies = ops.paste_clips(pr, ops.copy_clips(pr, [c.id]), 0.0)
        self.assertEqual(len(copies), 1)
        n = copies[0]
        self.assertNotEqual(n.id, c.id)
        self.assertNotEqual(n.effects[0].id, c.effects[0].id)
        self.assertEqual(n.start, 0.0)
        self.assertEqual(len(pr.clips()), 2)
        again = ops.paste_clips(pr, ops.copy_clips(pr, [c.id]), 1.0)  # same spot is taken: another lane
        self.assertNotEqual(pr.lane_of(again[0].id), pr.lane_of(c.id))
        for lane in pr.tracks:  # nothing overlaps
            for a in lane.clips:
                for b in lane.clips:
                    if a is not b:
                        self.assertTrue(a.end <= b.start + 1e-9 or b.end <= a.start + 1e-9)

    def test_group_keeps_relative_timing_and_parent_links(self):
        pr = project()
        null = Clip("null", 1.0, 3.0)
        pr.tracks[1].clips.append(null)
        child = solid(pr, 0, "#ffffff", start=2.0, duration=1.0)
        child.parent = null.id
        copies = ops.paste_clips(pr, ops.copy_clips(pr, [null.id, child.id]), 10.0)
        by_type = {c.type: c for c in copies}
        self.assertEqual(by_type["null"].start, 10.0)
        self.assertEqual(by_type["solid"].start, 11.0)
        self.assertEqual(by_type["solid"].parent, by_type["null"].id)  # the copy follows the copied parent, not the old one

    def test_paste_effects(self):
        pr = project()
        a = solid(pr, 0, "#ff0000")
        b = solid(pr, 1, "#00ff00")
        a.effects.append(effects.new_effect("Glow"))
        ops.paste_effects(a, [b])
        self.assertEqual([e.type for e in b.effects], ["Glow"])
        self.assertNotEqual(b.effects[0].id, a.effects[0].id)


if __name__ == "__main__":
    unittest.main()
