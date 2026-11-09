"""Shape layers, trim paths and gradient solids."""

import os
import tempfile
import time
import unittest

import numpy as np

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from cceditz import edit_ops as ops
from cceditz import shapes, storage
from cceditz.compositor import compose
from cceditz.model import Clip, Key, Project
from cceditz.ui.editor import EditorWindow
from cceditz.ui.theme import apply_theme

app = QApplication.instance() or QApplication([])
apply_theme(app)
W, H = 320, 180
NONE = lambda c, l: None


def arr(image):
    return np.frombuffer(image.constBits(), dtype=np.uint8).reshape(image.height(), image.bytesPerLine() // 4, 4)[:, :image.width()].astype(int)


def shape_project(kind="rect", **kw):
    p = Project(name="s", width=W, height=H, fps=30)
    c = ops.add_shape(p, 0.0, kind, 3.0)
    for k, v in kw.items():
        setattr(c, k, v)
    return p, c


def render(p, t=0.5):
    return arr(compose(p, t, W, H, NONE))


class ShapeTests(unittest.TestCase):
    def test_rectangle_fill(self):
        p, c = shape_project("rect", sh_w=100, sh_h=60, color="#ff0000")
        out = render(p)
        self.assertEqual(tuple(out[90, 160][:3]), (0, 0, 255))
        self.assertEqual(tuple(out[90, 100][:3]), (0, 0, 0))   # outside to the left
        self.assertEqual(tuple(out[50, 160][:3]), (0, 0, 0))

    def test_rounded_corners(self):
        p, c = shape_project("rect", sh_w=100, sh_h=100, sh_radius=50, color="#ffffff")
        out = render(p)
        self.assertEqual(out[90, 160][0], 255)
        self.assertEqual(out[41, 111][0], 0)  # the corner of the square is cut by the radius

    def test_ellipse(self):
        p, c = shape_project("ellipse", sh_w=120, sh_h=120, color="#ffffff")
        out = render(p)
        self.assertEqual(out[90, 160][0], 255)
        self.assertEqual(out[35, 105][0], 0)

    def test_polygon_and_star(self):
        p, c = shape_project("polygon", sh_w=120, sh_h=120, sh_sides=3, color="#ffffff")
        out = render(p)
        self.assertEqual(out[90 + 25, 160][0], 255)       # the wide base of the triangle is at the bottom
        self.assertEqual(out[90 - 55, 160 + 40][0], 0)
        c.sh_kind, c.sh_sides, c.sh_inner = "star", 5, 30
        star = render(p)
        self.assertGreater(star[..., 0].sum(), 0)
        self.assertEqual(star[90, 160][0], 255)

    def test_stroke_and_no_fill(self):
        p, c = shape_project("rect", sh_w=100, sh_h=80, sh_fill=False, sh_stroke="#00ff00", sh_stroke_w=8)
        out = render(p)
        self.assertEqual(out[90, 160][1], 0)             # hollow
        self.assertGreater(out[90, 110][1], 200)         # the left edge of the outline (x = 110)
        self.assertGreater(out[50, 160][1], 200)

    def test_line(self):
        p, c = shape_project("line", sh_w=200, sh_stroke="#ffffff", sh_stroke_w=10)
        out = render(p)
        self.assertEqual(out[90, 160][0], 255)
        self.assertEqual(out[70, 160][0], 0)
        self.assertEqual(out[90, 40][0], 0)

    def test_shape_bounds_for_handles(self):
        p, c = shape_project("rect", sh_w=100, sh_h=60)
        b = shapes.bounds(c)
        self.assertEqual((b.width(), b.height()), (100, 60))

    def test_transform_and_scale_with_the_shape(self):
        p, c = shape_project("rect", sh_w=100, sh_h=60)
        c.transform.scale.value = 200
        c.transform.x.value = 50
        out = render(p)
        self.assertEqual(out[90, 160 + 50 + 90][0], 255)

    def test_saved_and_loaded(self):
        p, c = shape_project("star", sh_sides=7, sh_inner=33, sh_stroke_w=4, sh_cap="round", color="#123456")
        c.transform.trim_end.keys = [Key(0.0, 0), Key(1.0, 100)]
        back = Project.from_dict(p.to_dict()).tracks[0].clips[0]
        self.assertEqual((back.type, back.sh_kind, back.sh_sides, back.sh_inner, back.sh_cap, back.color), ("shape", "star", 7, 33, "round", "#123456"))
        self.assertEqual(len(back.transform.trim_end.keys), 2)


class TrimPathTests(unittest.TestCase):
    def outline(self, start, end, t=0.5):
        p, c = shape_project("rect", sh_w=200, sh_h=100, sh_fill=False, sh_stroke="#ffffff", sh_stroke_w=8, sh_cap="flat")
        c.transform.trim_start.value, c.transform.trim_end.value = start, end
        return render(p, t)[:, :, 0]

    def test_full_outline_has_all_four_sides(self):
        out = self.outline(0, 100)
        for y, x in ((40, 160), (140, 160), (90, 60), (90, 260)):
            self.assertGreater(out[y, x], 200, (y, x))

    def test_trim_end_shows_only_the_start_of_the_outline(self):
        out = self.outline(0, 30)
        lit = (out > 128).sum()
        full = (self.outline(0, 100) > 128).sum()
        self.assertTrue(full * 0.15 < lit < full * 0.5, (lit, full))

    def test_trim_start_and_end_select_a_stretch(self):
        a, b = self.outline(0, 50), self.outline(50, 100)
        both = (a > 128) & (b > 128)
        self.assertLess(both.sum(), (a > 128).sum() * 0.1)   # the two halves do not overlap
        union = (a > 128) | (b > 128)
        self.assertGreater(union.sum(), (self.outline(0, 100) > 128).sum() * 0.9)

    def test_draw_on_animation_grows(self):
        p, c = shape_project("ellipse", sh_w=160, sh_h=160, sh_fill=False, sh_stroke="#ffffff", sh_stroke_w=6)
        c.transform.trim_end.keys = [Key(0.0, 0), Key(2.0, 100)]
        counts = [(render(p, t)[:, :, 0] > 128).sum() for t in (0.1, 0.7, 1.4, 1.99)]
        self.assertEqual(counts, sorted(counts))
        self.assertGreater(counts[-1], counts[0] * 5)


class GradientTests(unittest.TestCase):
    def solid(self, **kw):
        p = Project(name="g", width=W, height=H, fps=30)
        c = Clip("solid", 0.0, 3.0, color="#ff0000", color2="#0000ff", **kw)
        p.tracks[0].clips.append(c)
        return p, c

    def test_flat_by_default(self):
        p, c = self.solid()
        out = render(p)
        self.assertEqual(tuple(out[5, 5][:3]), tuple(out[170, 300][:3]))

    def test_linear_top_to_bottom(self):
        p, c = self.solid(gradient="linear", gradient_angle=90)
        out = render(p)
        self.assertGreater(out[3, 160][2], 220)       # red at the top (B G R)
        self.assertGreater(out[176, 160][0], 220)     # blue at the bottom
        mid = out[90, 160]
        self.assertTrue(80 < mid[2] < 180 and 80 < mid[0] < 180)

    def test_linear_left_to_right(self):
        p, c = self.solid(gradient="linear", gradient_angle=0)
        out = render(p)
        self.assertGreater(out[90, 3][2], 220)
        self.assertGreater(out[90, 316][0], 220)

    def test_radial_center_to_edge(self):
        p, c = self.solid(gradient="radial")
        out = render(p)
        self.assertGreater(out[90, 160][2], 200)       # first color in the middle
        self.assertGreater(out[3, 3][0], 100)           # second toward the corners


class ShapeUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        os.environ["APPDATA"] = cls.dir.name

    @classmethod
    def tearDownClass(cls):
        cls.dir.cleanup()

    def pump(self, t=0.2):
        end = time.time() + t
        while time.time() < end:
            app.processEvents()
            time.sleep(0.01)

    def test_add_and_edit_a_shape_in_the_interface(self):
        editor = EditorWindow(storage.create_project("Shapes"))
        editor.resize(1500, 920)
        editor.show()
        s = editor.session
        s.project.width, s.project.height = 640, 360
        editor.timeline.canvas.add_shape("star")
        clip = s.selected_clip
        self.assertEqual((clip.type, clip.sh_kind), ("shape", "star"))
        controls = editor.right_tabs.widget(0)
        self.pump()
        self.assertTrue(controls.shape_section.isVisibleTo(controls))
        self.assertTrue(controls.shape_sides_row.isVisibleTo(controls))
        self.assertTrue(controls.shape_inner_row.isVisibleTo(controls))
        controls.shape_sides.spin.setValue(8)
        self.assertEqual(clip.sh_sides, 8)
        controls.stroke_width.spin.setValue(6)
        self.assertEqual(clip.sh_stroke_w, 6)
        controls.shape_kind.setCurrentIndex(controls.shape_kind.findData("rect"))
        controls._set_attr("sh_kind", "rect")
        self.pump()
        self.assertFalse(controls.shape_sides_row.isVisibleTo(controls))
        self.assertTrue(controls.shape_radius_row.isVisibleTo(controls))
        # trim path: the stopwatch on Trim end turns the animation on
        controls.rows["trim_end"].stopwatch.click()
        self.assertEqual(len(clip.transform.trim_end.keys), 1)
        # the viewer handles work on shapes
        s.player.seek(1.0)
        self.pump()
        view = editor.preview.preview
        geo = view.geometry()
        self.assertIsNotNone(geo)
        self.assertAlmostEqual(geo.center.x(), 320, delta=1)
        editor.close()

    def test_solid_gradient_controls(self):
        editor = EditorWindow(storage.create_project("Gradient"))
        editor.show()
        s = editor.session
        editor.timeline.canvas.add_solid()
        clip = s.selected_clip
        controls = editor.right_tabs.widget(0)
        self.pump()
        self.assertTrue(controls.gradient_row.isVisibleTo(controls))
        self.assertFalse(controls.color2_row.isVisibleTo(controls))
        controls.gradient_box.setCurrentIndex(controls.gradient_box.findData("linear"))
        controls._set_attr("gradient", "linear")
        self.pump()
        self.assertEqual(clip.gradient, "linear")
        self.assertTrue(controls.color2_row.isVisibleTo(controls))
        self.assertTrue(controls.angle_row.isVisibleTo(controls))
        controls.color2_button.colorChanged.emit("#00ff00")
        self.assertEqual(clip.color2, "#00ff00")
        editor.close()


if __name__ == "__main__":
    unittest.main()
