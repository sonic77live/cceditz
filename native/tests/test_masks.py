"""Layer masks: shapes, feather, expansion, modes, invert, animation, adjustment layers."""

import os
import unittest

import numpy as np

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from cceditz import effects, masks
from cceditz.compositor import compose
from cceditz.model import Clip, Key, Project

app = QApplication.instance() or QApplication([])
W, H = 320, 180
NONE = lambda c, l: None


def arr(image):
    return np.frombuffer(image.constBits(), dtype=np.uint8).reshape(image.height(), image.bytesPerLine() // 4, 4)[:, :image.width()].astype(int)


def setup(color="#ffffff"):
    p = Project(name="m", width=W, height=H, fps=30)
    c = Clip("solid", 0.0, 3.0, color=color)
    p.tracks[0].clips.append(c)
    return p, c


def render(p, t=0.5):
    return arr(compose(p, t, W, H, NONE))[:, :, 0]


class MaskShapeTests(unittest.TestCase):
    def test_rectangle(self):
        p, c = setup()
        m = masks.new_mask("rect", 100, 60)
        c.masks.append(m)
        out = render(p)
        self.assertEqual(out[90, 160], 255)
        self.assertEqual(out[90, 100], 0)       # outside to the left (box spans x 110..210)
        self.assertEqual(out[40, 160], 0)       # above (box spans y 60..120)
        self.assertEqual(out[90, 215], 0)
        self.assertEqual(out[90, 205], 255)

    def test_ellipse_has_round_corners(self):
        p, c = setup()
        c.masks.append(masks.new_mask("ellipse", 120, 120))
        out = render(p)
        self.assertEqual(out[90, 160], 255)
        self.assertEqual(out[90 - 55, 160 - 55], 0)  # the corner of the bounding box is outside the circle
        self.assertEqual(out[90, 160 + 55], 255)

    def test_rounded_rectangle(self):
        p, c = setup()
        m = masks.new_mask("rect", 120, 100)
        m.roundness = 40
        c.masks.append(m)
        out = render(p)
        self.assertEqual(out[90, 160], 255)
        self.assertEqual(out[41, 101], 0)  # the very corner is cut off by the radius

    def test_polygon_points_stretch_with_size(self):
        p, c = setup()
        m = masks.new_mask("polygon", 100, 100)
        m.points = [[0, -1], [1, 1], [-1, 1]]  # a triangle pointing up
        c.masks.append(m)
        out = render(p)
        self.assertEqual(out[90 + 40, 160], 255)       # the wide base
        self.assertEqual(out[90 + 40, 160 + 38], 255)
        self.assertEqual(out[90 - 40, 160 + 30], 0)    # the tip is narrow
        self.assertEqual(out[90 - 40, 160], 255)
        m.width.value = 200
        out = render(p)
        self.assertEqual(out[90 + 40, 160 + 80], 255)  # stretched wider

    def test_star(self):
        pts = masks.star_points(5)
        self.assertEqual(len(pts), 10)
        self.assertTrue(all(abs(x) <= 1.0001 and abs(y) <= 1.0001 for x, y in pts))

    def test_position_and_rotation(self):
        p, c = setup()
        m = masks.new_mask("rect", 100, 20)
        m.x.value, m.y.value = 60, 0
        c.masks.append(m)
        out = render(p)
        self.assertEqual(out[90, 160 + 60], 255)
        self.assertEqual(out[90, 160 - 60], 0)
        m.rotation.value = 90  # a long thin bar turned upright
        m.width.value, m.height.value = 100, 20
        m.x.value = 0
        out = render(p)
        self.assertEqual(out[90 + 40, 160], 255)
        self.assertEqual(out[90, 160 + 40], 0)


class MaskPropertiesTests(unittest.TestCase):
    def test_feather_makes_a_soft_edge(self):
        p, c = setup()
        m = masks.new_mask("rect", 100, 100)
        c.masks.append(m)
        hard = render(p)[90, 100:125]
        m.feather.value = 30
        soft = render(p)[90, 100:125]
        self.assertGreater(len(set(soft)), len(set(hard)) + 5)
        self.assertEqual(render(p)[90, 160], 255)

    def test_expansion_grows_and_shrinks(self):
        p, c = setup()
        m = masks.new_mask("rect", 100, 100)
        c.masks.append(m)
        self.assertEqual(render(p)[90, 105], 0)
        m.expansion.value = 20
        self.assertEqual(render(p)[90, 105], 255)
        m.expansion.value = -20
        self.assertEqual(render(p)[90, 124], 0)
        self.assertEqual(render(p)[90, 160], 255)

    def test_opacity(self):
        p, c = setup()
        m = masks.new_mask("rect", 100, 100)
        m.opacity.value = 50
        c.masks.append(m)
        self.assertAlmostEqual(render(p)[90, 160], 128, delta=3)

    def test_invert(self):
        p, c = setup()
        m = masks.new_mask("rect", 100, 100)
        m.invert = True
        c.masks.append(m)
        out = render(p)
        self.assertEqual(out[90, 160], 0)
        self.assertEqual(out[5, 5], 255)

    def test_disabled_mask_does_nothing(self):
        p, c = setup()
        m = masks.new_mask("rect", 100, 100)
        m.enabled = False
        c.masks.append(m)
        self.assertEqual(render(p)[5, 5], 255)

    def test_animated_position_moves_the_mask(self):
        p, c = setup()
        m = masks.new_mask("rect", 60, 60)
        m.x.keys = [Key(0.0, -100), Key(2.0, 100)]
        c.masks.append(m)
        self.assertEqual(render(p, 0.0)[90, 60], 255)
        self.assertEqual(render(p, 2.0)[90, 260], 255)
        self.assertEqual(render(p, 2.0)[90, 60], 0)

    def test_wiggle_on_a_mask_value(self):
        from cceditz import animation as an

        p, c = setup()
        m = masks.new_mask("rect", 60, 60)
        an.set_wiggle(m.x, 40, 3)
        c.masks.append(m)
        self.assertFalse((render(p, 0.3) == render(p, 0.5)).all())

    def test_mask_follows_the_layer(self):
        p, c = setup()
        c.transform.scale.value = 50
        c.transform.x.value = 80
        c.masks.append(masks.new_mask("rect", 200, 400))  # a bigger-than-layer window: nothing is cut off
        out = render(p)
        self.assertEqual(out[90, 160 + 80], 255)
        c.masks = [masks.new_mask("rect", 100, 100)]  # in the layer's own pixels: a 50 x 50 window after the 50 % scale
        out = render(p)
        self.assertEqual(out[90, 160 + 80], 255)
        self.assertEqual(out[90, 160 + 80 + 40], 0)
        self.assertEqual(out[90, 160 + 80 - 20], 255)


class MaskModeTests(unittest.TestCase):
    def two(self, mode):
        p, c = setup()
        a = masks.new_mask("rect", 100, 100)
        a.x.value = -30
        b = masks.new_mask("rect", 100, 100)
        b.x.value = 30
        b.mode = mode
        c.masks += [a, b]
        return render(p)

    def test_add(self):
        out = self.two("add")
        self.assertEqual(out[90, 160 - 70], 255)
        self.assertEqual(out[90, 160 + 70], 255)
        self.assertEqual(out[90, 160 + 100], 0)

    def test_subtract(self):
        out = self.two("subtract")
        self.assertEqual(out[90, 160 - 70], 255)   # only the first mask
        self.assertEqual(out[90, 160 + 30], 0)     # the second takes its part (and the overlap) away
        self.assertEqual(out[90, 160 + 70], 0)

    def test_intersect(self):
        out = self.two("intersect")
        self.assertEqual(out[90, 160], 255)        # the overlap
        self.assertEqual(out[90, 160 - 70], 0)
        self.assertEqual(out[90, 160 + 70], 0)

    def test_difference(self):
        out = self.two("difference")
        self.assertEqual(out[90, 160], 0)          # the overlap goes
        self.assertEqual(out[90, 160 - 70], 255)
        self.assertEqual(out[90, 160 + 70], 255)

    def test_a_lone_subtract_cuts_a_hole(self):
        p, c = setup()
        m = masks.new_mask("rect", 100, 100)
        m.mode = "subtract"
        c.masks.append(m)
        out = render(p)
        self.assertEqual(out[90, 160], 0)
        self.assertEqual(out[5, 5], 255)


class MaskInContextTests(unittest.TestCase):
    def test_masks_come_before_effects(self):
        p, c = setup("#808080")
        c.masks.append(masks.new_mask("rect", 100, 100))
        c.effects.append(effects.new_effect("Drop shadow", window="always", color="#ff0000", opacity=100, distance=200, direction=90, softness=0))
        out = arr(compose(p, 0.5, W, H, NONE))
        self.assertGreater(out[90 + 50 + 12, 160, 2], 200)  # the shadow follows the masked shape, not the full-frame layer

    def test_mask_on_a_text_layer(self):
        p = Project(name="t", width=W, height=H, fps=30)
        t = Clip("text", 0.0, 3.0, text="MMMM")
        t.style.size = 100
        t.masks.append(masks.new_mask("rect", 60, 200))
        p.tracks[0].clips.append(t)
        masked = render(p)
        t.masks = []
        full = render(p)
        self.assertLess((masked > 128).sum(), (full > 128).sum())
        self.assertGreater((masked > 128).sum(), 0)

    def test_mask_on_an_adjustment_layer_limits_its_effect(self):
        p, c = setup("#808080")
        adjust = Clip("adjust", 0.0, 3.0)
        adjust.effects.append(effects.new_effect("Invert", window="always"))
        adjust.masks.append(masks.new_mask("ellipse", 120, 120))
        p.tracks[0].clips.append(adjust)
        out = render(p)
        self.assertNotEqual(out[90, 160], out[5, 5])
        self.assertEqual(out[5, 5], 128)               # outside the mask: untouched
        self.assertEqual(out[90, 160], 127)            # inside: inverted

    def test_mask_as_a_track_matte(self):
        p, c = setup("#00ff00")
        shape = Clip("solid", 0.0, 3.0, color="#ffffff")
        shape.masks.append(masks.new_mask("ellipse", 100, 100))
        p.tracks[1].clips.append(shape)
        c.matte, c.matte_id = "alpha", shape.id
        out = arr(compose(p, 0.5, W, H, NONE))
        self.assertEqual(out[90, 160, 1], 255)
        self.assertEqual(out[5, 5, 1], 0)

    def test_saved_and_loaded(self):
        p, c = setup()
        m = masks.new_mask("polygon", 100, 100)
        m.points = masks.star_points(5)
        m.feather.keys = [Key(0.0, 0), Key(1.0, 40, "ease")]
        m.mode, m.invert, m.roundness, m.name = "intersect", True, 12, "Star"
        c.masks.append(m)
        back = Project.from_dict(p.to_dict()).tracks[0].clips[0].masks[0]
        self.assertEqual((back.shape, back.mode, back.invert, back.roundness, back.name), ("polygon", "intersect", True, 12, "Star"))
        self.assertEqual(len(back.points), 10)
        self.assertEqual([(k.time, k.value, k.ease) for k in back.feather.keys], [(0.0, 0, "linear"), (1.0, 40, "ease")])
        self.assertTrue((render(p) == arr(compose(Project.from_dict(p.to_dict()), 0.5, W, H, NONE))[:, :, 0]).all())

    def test_old_projects_without_masks_load(self):
        p, c = setup()
        data = p.to_dict()
        for t in data["tracks"]:
            for clip in t["clips"]:
                clip.pop("masks", None)
        self.assertEqual(Project.from_dict(data).tracks[0].clips[0].masks, [])


if __name__ == "__main__":
    unittest.main()
