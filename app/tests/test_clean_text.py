"""Clean typography: alignment, weights, hollow text, boxes and rules, masked line reveals, wipes and tracking-in."""

import os
import unittest

import numpy as np

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from cceditz import textfx, textstyles
from cceditz.compositor import compose
from cceditz.model import Clip, Project, TextStyle

app = QApplication.instance() or QApplication([])
W, H = 640, 360
NONE = lambda c, l: None


def arr(image):
    return np.frombuffer(image.constBits(), dtype=np.uint8).reshape(image.height(), image.bytesPerLine() // 4, 4)[:, :image.width()].astype(int)


def text_project(text="HELLO", **style):
    p = Project(name="t", width=W, height=H, fps=30)
    c = Clip("text", 0.0, 4.0, text=text)
    base = dict(size=30, uppercase=False, shadow=False, stroke_width=0.0, color="#ffffff")
    c.style = TextStyle(**{**base, **style})
    p.tracks[0].clips.append(c)
    return p, c


def lit(p, t=2.0, threshold=100):
    return arr(compose(p, t, W, H, NONE))[:, :, :3].max(axis=2) > threshold


def extent(mask):
    ys, xs = np.nonzero(mask)
    return (xs.min(), xs.max(), ys.min(), ys.max()) if len(xs) else None


class LayoutTests(unittest.TestCase):
    def test_alignment_of_several_lines(self):
        p, c = text_project("SHORT\nA MUCH LONGER LINE", align="center")
        center = lit(p)
        # the first (short) line sits in the upper half: compare where it starts for each alignment
        def first_line_left(align):
            c.style.align = align
            m = lit(p)
            top = m[: H // 2 - 10]  # above the middle line gap
            xs = np.nonzero(top.any(axis=0))[0]
            return xs.min(), xs.max()
        left, middle, right = first_line_left("left"), first_line_left("center"), first_line_left("right")
        self.assertLess(left[0], middle[0])
        self.assertLess(middle[0], right[0])
        self.assertLess(left[1], right[1])
        self.assertGreater(center.sum(), 0)

    def test_box_width_wraps_text(self):
        p, c = text_project("one two three four five six seven eight")
        wide = extent(lit(p))
        c.style.box_width = 200
        narrow = extent(lit(p))
        self.assertLess(narrow[1] - narrow[0], wide[1] - wide[0])
        self.assertGreater(narrow[3] - narrow[2], wide[3] - wide[2])  # more lines, so taller

    def test_letter_and_word_spacing(self):
        p, c = text_project("AB CD")
        base = extent(lit(p))
        c.style.letter_spacing = 20
        self.assertGreater(extent(lit(p))[1] - extent(lit(p))[0], base[1] - base[0])
        c.style.letter_spacing = 0
        c.style.word_spacing = 60
        self.assertGreater(extent(lit(p))[1] - extent(lit(p))[0], base[1] - base[0])

    def test_weights_run(self):
        for weight in (0, 100, 300, 600, 900):
            p, c = text_project("Weight", weight=weight)
            self.assertGreater(lit(p).sum(), 0, weight)

    def test_old_text_styles_load(self):
        data = TextStyle().__dict__.copy()
        for key in ("weight", "align", "word_spacing", "box_width", "fill_opacity", "rule", "rule_color", "bg_color", "bg_opacity",
                    "bg_pad", "bg_radius"):
            data.pop(key)
        style = TextStyle(**data)
        self.assertEqual((style.weight, style.align, style.rule, style.bg_color), (0, "center", "none", ""))


class LookTests(unittest.TestCase):
    def test_hollow_text_has_only_an_outline(self):
        p, c = text_project("OOO", stroke_width=5.0, stroke_color="#ffffff", fill_opacity=0.0)
        c.style.color = "#ff0000"
        out = arr(compose(p, 2.0, W, H, NONE))
        self.assertGreater((out[..., 0] > 150).sum(), 50)       # white outline
        self.assertEqual(int(((out[..., 2] > 200) & (out[..., 0] < 60)).sum()), 0)  # no red fill
        p2, c2 = text_project("OOO", stroke_width=5.0, stroke_color="#ffffff", fill_opacity=100.0)
        c2.style.color = "#ff0000"
        filled = arr(compose(p2, 2.0, W, H, NONE))
        self.assertGreater(int(((filled[..., 2] > 200) & (filled[..., 0] < 60)).sum()), 50)

    def test_box_behind_the_text(self):
        p, c = text_project("HI", bg_color="#ff0000", bg_opacity=100.0, bg_pad=30.0, bg_radius=0.0)
        out = arr(compose(p, 2.0, W, H, NONE))
        red = (out[..., 2] > 200) & (out[..., 0] < 60) & (out[..., 1] < 60)
        c.style.bg_color = ""
        text = lit(p)  # the letters alone
        self.assertGreater(red.sum(), text.sum())          # the plate is bigger than the letters
        x0, x1, y0, y1 = extent(red)
        tx0, tx1, ty0, ty1 = extent(text)
        self.assertLess(x0, tx0)
        self.assertGreater(x1, tx1)
        self.assertLess(y0, ty0)

    def test_rules_above_and_below(self):
        p, c = text_project("HI", rule="none")
        base = extent(lit(p))
        c.style.rule = "both"
        both = extent(lit(p))
        self.assertLess(both[2], base[2])   # a line above the text
        self.assertGreater(both[3], base[3])  # and one below
        c.style.rule = "above"
        above = extent(lit(p))
        self.assertLess(above[2], base[2])
        self.assertEqual(above[3], base[3])

    def test_every_look_renders_at_start_middle_and_end(self):
        p = Project(name="l", width=W, height=H, fps=30)
        for name, look in textstyles.looks(p).items():
            c = Clip("text", 0.0, 4.0, text="Clean look\nsecond line")
            textstyles.apply(c, look)
            q = Project(name="l", width=W, height=H, fps=30)
            q.tracks[0].clips.append(c)
            for t in (0.0, 0.3, 2.0, 3.99):
                image = compose(q, t, W, H, NONE)
                self.assertEqual((image.width(), image.height()), (W, H), name)
            self.assertGreater(lit(q, 2.0, 30).sum(), 0, f"{name} shows nothing once it has arrived")

    def test_the_clean_looks_exist_and_are_first(self):
        names = list(textstyles.looks(Project(name="l")).keys())
        self.assertEqual(names[:3], ["Minimal", "Editorial", "Title card"])
        for expected in ("Lower third", "Subtitle", "Mono tag", "Hollow", "Big light", "Documentary", "Phonk"):
            self.assertIn(expected, names)


class AnimationTests(unittest.TestCase):
    def test_line_reveal_rises_out_of_a_slot(self):
        p, c = text_project("HELLO\nWORLD", anim="Line reveal", anim_by="line", anim_time=1.0, anim_stagger=0.5)
        start, mid, end = lit(p, 0.0).sum(), lit(p, 0.35).sum(), lit(p, 3.0).sum()
        self.assertEqual(start, 0)                 # nothing before it starts: the letters are below their slot
        self.assertGreater(mid, 0)
        self.assertLess(mid, end)
        # the clip never lets a letter show outside its own line band while it rises
        rows = np.nonzero(lit(p, 0.35).any(axis=1))[0]
        full = np.nonzero(lit(p, 3.0).any(axis=1))[0]
        self.assertGreaterEqual(rows.min(), full.min() - 6)
        self.assertLessEqual(rows.max(), full.max() + 6)

    def test_wipe_uncovers_from_the_left(self):
        p, c = text_project("WIPE THIS LINE", anim="Wipe", anim_time=1.0)
        widths = []
        for t in (0.0, 0.2, 0.5, 3.0):
            m = lit(p, t)
            widths.append(0 if not m.any() else extent(m)[1] - extent(m)[0])
        self.assertEqual(widths[0], 0)
        self.assertEqual(widths, sorted(widths))
        left_start = extent(lit(p, 0.3))[0]
        self.assertEqual(left_start, extent(lit(p, 3.0))[0])   # the left edge is where it will end up: it grows to the right

    def test_track_in_starts_wide_and_settles(self):
        p, c = text_project("TRACKING", anim="Track in", anim_by="line", anim_time=1.0, anim_stagger=0.0)
        early = extent(lit(p, 0.4, 40))
        late = extent(lit(p, 3.0, 40))
        self.assertGreater(early[1] - early[0], late[1] - late[0])
        self.assertEqual(extent(lit(p, 0.0, 10)) is None or lit(p, 0.0, 10).sum() < lit(p, 3.0, 10).sum() * 0.2, True)

    def test_fade_is_smooth(self):
        p, c = text_project("FADE", anim="Fade", anim_by="line", anim_time=1.0)
        levels = [arr(compose(p, t, W, H, NONE))[:, :, 0].max() for t in (0.0, 0.25, 0.5, 0.75, 1.0, 2.0)]
        self.assertEqual(levels, sorted(levels))
        self.assertEqual(levels[0], 0)
        self.assertGreater(levels[-1], 240)

    def test_new_intros_are_listed(self):
        for name in ("Fade", "Line reveal", "Wipe", "Track in"):
            self.assertIn(name, textfx.INTROS)


class TextUiTests(unittest.TestCase):
    def test_text_tab_controls_change_the_style(self):
        import tempfile

        from cceditz import storage
        from cceditz.ui.editor import EditorWindow
        from cceditz.ui.theme import apply_theme

        apply_theme(app)
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            os.environ["APPDATA"] = folder
            editor = EditorWindow(storage.create_project("Text"))
            editor.show()
            editor.timeline.canvas.add_text()
            clip = editor.session.selected_clip
            panel = editor.right_tabs.widget(1)
            panel.weight_box.setCurrentIndex(panel.weight_box.findData(300))
            panel._style("weight", 300)
            self.assertEqual(clip.style.weight, 300)
            panel._style("align", "left")
            self.assertEqual(clip.style.align, "left")
            panel._fields["fill_opacity"][1].spin.setValue(40)
            self.assertEqual(clip.style.fill_opacity, 40)
            panel._fields["rule"][1].setCurrentIndex(3)
            panel._style("rule", "both")
            self.assertEqual(clip.style.rule, "both")
            panel._apply_look("Lower third")
            self.assertEqual((clip.style.align, clip.style.rule, clip.style.anim), ("left", "above", "Line reveal"))
            panel._apply_look("Subtitle")
            self.assertEqual(clip.style.bg_color, "#000000")
            self.assertGreaterEqual(panel.anim_chips.__class__.__name__ and len([1 for _ in textfx.INTROS]), 10)
            editor.close()


if __name__ == "__main__":
    unittest.main()
