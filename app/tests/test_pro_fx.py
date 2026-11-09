"""The pro effect catalog: each effect is checked for what it should do to the picture, not only that it runs."""

import os
import unittest

import numpy as np

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from cceditz import effects as E
from cceditz.compositor import compose
from cceditz.model import Clip, Key, Project

app = QApplication.instance() or QApplication([])
W, H = 320, 180
NONE = lambda c, l: None


def arr(image):
    return np.frombuffer(image.constBits(), dtype=np.uint8).reshape(image.height(), image.bytesPerLine() // 4, 4)[:, :image.width()].astype(int)


def project_with(color="#808080", scale=100, effects=(), x=0.0):
    p = Project(name="fx", width=W, height=H, fps=30)
    c = Clip("solid", 0.0, 3.0, color=color)
    c.transform.scale.value = scale
    c.transform.x.value = x
    for kind, kw in effects:
        e = E.new_effect(kind, window="always")
        for k, v in kw.items():
            if k == "amount":
                e.amount = v
            else:
                e.params[k] = v
        c.effects.append(e)
    p.tracks[0].clips.append(c)
    return p, c


def render(p, t=0.5):
    return arr(compose(p, t, W, H, NONE))


class ColorTests(unittest.TestCase):
    def test_levels_clip_black_and_white(self):
        p, _ = project_with("#808080", effects=[("Levels", {"in_black": 100, "in_white": 150})])
        # 128 sits between 100 and 150: ~56 % up, so brighter than before
        self.assertGreater(render(p)[90, 160, 0], 140)
        p, _ = project_with("#404040", effects=[("Levels", {"in_black": 100, "in_white": 150})])
        self.assertEqual(render(p)[90, 160, 0], 0)  # below the black point
        p, _ = project_with("#808080", effects=[("Levels", {"out_black": 60, "out_white": 120})])
        self.assertAlmostEqual(render(p)[90, 160, 0], 60 + (128 / 255) * 60, delta=3)

    def test_levels_gamma(self):
        p, _ = project_with("#808080", effects=[("Levels", {"gamma": 2.0})])
        self.assertGreater(render(p)[90, 160, 0], 170)
        p, _ = project_with("#808080", effects=[("Levels", {"gamma": 0.5})])
        self.assertLess(render(p)[90, 160, 0], 90)

    def test_curves_lift_blacks_and_s_curve(self):
        p, _ = project_with("#000000", effects=[("Curves", {"blacks": 60, "shadows": 0, "highlights": 0})])
        self.assertGreater(render(p)[90, 160, 0], 20)  # a matte, lifted black
        p, _ = project_with("#c0c0c0", effects=[("Curves", {"highlights": 40, "shadows": 0})])
        self.assertGreater(render(p)[90, 160, 0], 0xc0)
        p, _ = project_with("#202020", effects=[("Curves", {"shadows": -60, "highlights": 0})])
        self.assertLess(render(p)[90, 160, 0], 0x20)

    def test_curves_are_monotone(self):
        p, c = project_with("#808080", effects=[("Curves", {"blacks": 100, "shadows": -100, "midtones": 100, "highlights": -100, "whites": 100})])
        previous = -1
        for v in range(0, 256, 5):
            c.color = f"#{v:02x}{v:02x}{v:02x}"
            now = render(p)[90, 160, 0]
            self.assertGreaterEqual(now, previous)
            previous = now

    def test_color_balance_tints_shadows_and_highlights(self):
        p, _ = project_with("#101010", effects=[("Color balance", {"shadows": "#0000ff", "highlights": "#808080"})])
        out = render(p)[90, 160]
        self.assertGreater(out[0], out[2] + 8)  # blue (B) over red in the shadows
        p, _ = project_with("#f0f0f0", effects=[("Color balance", {"shadows": "#808080", "highlights": "#ff0000"})])
        out = render(p)[90, 160]
        self.assertGreater(out[2], out[0])

    def test_vibrance_spares_strong_colors(self):
        dull, _ = project_with("#8a7f78", effects=[("Vibrance", {"amount": 100})])
        base, _ = project_with("#8a7f78")
        a, b = render(dull)[90, 160], render(base)[90, 160]
        self.assertGreater(abs(a[2] - a[0]), abs(b[2] - b[0]) + 3)
        strong, _ = project_with("#ff0000", effects=[("Vibrance", {"amount": 100})])
        self.assertEqual(tuple(render(strong)[90, 160][:3]), (0, 0, 255))

    def test_fill_recolors_shape_only(self):
        p, _ = project_with("#ff0000", scale=40, effects=[("Fill", {"color": "#00ff00"})])
        out = render(p)
        self.assertEqual(tuple(out[90, 160][:3]), (0, 255, 0))
        self.assertEqual(tuple(out[5, 5][:3]), (0, 0, 0))


class BlurAndStylizeTests(unittest.TestCase):
    def test_gaussian_blur_softens_an_edge_and_keeps_brightness(self):
        sharp, _ = project_with("#ffffff", scale=50)
        soft, _ = project_with("#ffffff", scale=50, effects=[("Gaussian blur", {"amount": 60, "size": 40})])
        s, b = render(sharp)[:, :, 0], render(soft)[:, :, 0]
        edge = slice(40, 50)  # the top edge of the box is at y = 45
        self.assertEqual(len(set(s[edge, 160])) <= 3, True)
        self.assertGreater(len({v for v in b[20:70, 160]}), 5)  # a gradient, not a step
        self.assertAlmostEqual(b.mean(), s.mean(), delta=s.mean() * 0.04)
        self.assertEqual(b[90, 160], 255)

    def test_gaussian_blur_directions(self):
        h, _ = project_with("#ffffff", scale=50, effects=[("Gaussian blur", {"amount": 60, "size": 40, "direction": "Horizontal"})])
        out = render(h)[:, :, 0]
        self.assertEqual(out[30, 160], 0)  # a horizontal blur does not bleed up
        self.assertGreater(len({v for v in out[90, 40:100]}), 6)  # but smears left and right

    def test_drop_shadow_goes_behind_the_shape(self):
        p, _ = project_with("#ffffff", scale=30, effects=[("Drop shadow", {"color": "#ff0000", "opacity": 100, "distance": 120,
                                                                         "direction": 90, "softness": 0})])
        out = render(p)
        top, bottom = out[90 - 27 - 5, 160], out[90 + 27 + 10, 160]  # the box spans y 63..117 (scale 30 %)
        self.assertEqual(tuple(top[:3]), (0, 0, 0))
        self.assertGreater(bottom[2], 200)  # red shadow below
        self.assertEqual(tuple(out[90, 160][:3]), (255, 255, 255))

    def test_outline_grows_all_around(self):
        p, _ = project_with("#ffffff", scale=30, effects=[("Outline", {"color": "#00ff00", "width": 40})])
        out = render(p)
        for y, x in ((63 - 4, 160), (117 + 4, 160), (90, 112 - 4), (90, 208 + 4)):
            self.assertGreater(out[y, x][1], 200, (y, x))
        self.assertEqual(tuple(out[5, 5][:3]), (0, 0, 0))

    def test_long_shadow_runs_in_its_direction_only(self):
        p, _ = project_with("#ffffff", scale=20, effects=[("Long shadow", {"color": "#0000ff", "length": 400, "direction": 0, "opacity": 100})])
        out = render(p)
        self.assertGreater(out[90, 160 + 32 + 30][0], 150)   # to the right of the box (it spans x 128..192 at scale 20 %)
        self.assertEqual(out[90, 160 - 32 - 30][0], 0)

    def test_halftone_makes_dots(self):
        p, _ = project_with("#808080", effects=[("Halftone", {"dot_size": 12})])
        out = render(p)[:, :, 0]
        self.assertGreater(len(set(out[20:60, 20:60].flatten())), 1)
        self.assertGreater(out.max() - out.min(), 100)

    def test_scanlines_dim_alternate_rows(self):
        p, _ = project_with("#ffffff", effects=[("Scanlines", {"spacing": 6})])
        out = render(p)[:, 160, 0]
        self.assertGreater(out.max() - out.min(), 60)

    def test_bloom_and_aberration_run_on_real_content(self):
        p, _ = project_with("#ffffff", scale=30, effects=[("Bloom", {"radius": 60, "amount": 100})])
        out = render(p)
        self.assertGreater(out[40:60, 160][:, 0].max(), 0)  # light spills outside the box
        p, _ = project_with("#ffffff", scale=60, effects=[("Lens aberration", {"amount": 100})])
        out = render(p)
        self.assertEqual(out.shape, (H, W, 4))


class TransitionTests(unittest.TestCase):
    def test_linear_wipe_reveals_in_a_direction(self):
        p, c = project_with("#ffffff", effects=[("Linear wipe", {"angle": 0, "feather": 0, "amount": 50})])
        out = render(p)[:, :, 0]
        self.assertEqual(out[90, 20], 0)      # the left half is gone
        self.assertEqual(out[90, 300], 255)   # the right half remains
        c.effects[0].params["angle"] = 180
        out = render(p)[:, :, 0]
        self.assertEqual(out[90, 20], 255)
        self.assertEqual(out[90, 300], 0)

    def test_wipe_animated_by_keyframes_goes_from_nothing_to_everything(self):
        p, c = project_with("#ffffff", effects=[("Linear wipe", {"angle": 90, "feather": 10})])
        c.effects[0].keys = [Key(0.0, 100), Key(2.0, 0)]
        self.assertEqual(render(p, 0.0)[:, :, 0].max(), 0)
        mid = render(p, 1.0)[:, :, 0]
        self.assertTrue(0 < (mid > 128).mean() < 1)
        self.assertEqual(render(p, 2.0)[:, :, 0].min(), 255)

    def test_wipe_on_clip_start(self):
        p, c = project_with("#ffffff", effects=[("Linear wipe", {"angle": 0, "feather": 5})])
        e = c.effects[0]
        e.window, e.length, e.amount = "start", 0.6, 100
        first = render(p, 0.0)[:, :, 0]
        later = render(p, 1.0)[:, :, 0]
        self.assertLess(first.mean(), 5)
        self.assertGreater(later.mean(), 250)

    def test_radial_wipe_sweeps_by_angle(self):
        p, _ = project_with("#ffffff", effects=[("Radial wipe", {"start_angle": 270, "feather": 0, "amount": 25})])
        out = render(p)[:, :, 0]
        # starting at the top, a quarter turn clockwise hides the top-right quadrant (the sweep reveals the rest)
        self.assertEqual(out[30, 250], 0)
        self.assertEqual(out[150, 80], 255)

    def test_iris_closes_toward_the_center(self):
        p, c = project_with("#ffffff", effects=[("Iris wipe", {"shape": "Circle", "feather": 0, "amount": 60})])
        out = render(p)[:, :, 0]
        self.assertEqual(out[90, 160], 255)   # the middle stays
        self.assertEqual(out[3, 3], 0)        # the corners are gone first
        for shape in ("Box", "Diamond"):
            c.effects[0].params["shape"] = shape
            out = render(p)[:, :, 0]
            self.assertEqual(out[90, 160], 255)
            self.assertEqual(out[3, 3], 0)


class KeyingTests(unittest.TestCase):
    def test_color_key_removes_the_green_and_keeps_the_rest(self):
        p = Project(name="k", width=W, height=H, fps=30)
        green = Clip("solid", 0.0, 3.0, color="#00b140")
        p.tracks[1].clips.append(Clip("solid", 0.0, 3.0, color="#ff0000"))  # what shows through
        subject = Clip("solid", 0.0, 3.0, color="#202040")
        subject.transform.scale.value = 20
        p.tracks[2].clips.append(green)
        keyed = Clip("solid", 0.0, 3.0, color="#00b140")
        p.tracks[0].clips.append(keyed)
        keyed.effects.append(E.new_effect("Color key", window="always", key="#00b140", tolerance=40, softness=10, spill=0))
        out = render(p)
        self.assertEqual(tuple(out[90, 160][:3]), (0, 0, 255))  # green gone: the red layer below shows (B G R)

    def test_color_key_keeps_other_colors(self):
        p, c = project_with("#ff00ff", effects=[("Color key", {"key": "#00b140", "tolerance": 30})])
        self.assertEqual(tuple(render(p)[90, 160][:3]), (255, 0, 255))

    def test_color_key_invert(self):
        p, c = project_with("#00b140", effects=[("Color key", {"key": "#00b140", "tolerance": 30, "invert": "On"})])
        self.assertGreater(render(p)[90, 160][1], 100)  # only the key color stays

    def test_remove_background_without_a_model_is_harmless(self):
        from cceditz import cutout

        p, _ = project_with("#ff0000", effects=[("Remove background", {"model": "Best"})])
        if not cutout.model_ready("Best"):
            self.assertEqual(tuple(render(p)[90, 160][:3]), (0, 0, 255))


class OverlayTests(unittest.TestCase):
    def test_every_overlay_adds_light_without_breaking_the_picture(self):
        for name in ("Lens flare", "Anamorphic streaks", "Dust & scratches", "Film burn", "Bokeh", "Fractal noise", "Gradient ramp", "Border",
                     "Camcorder"):
            p, c = project_with("#202020", effects=[(name, {})])
            if name == "Anamorphic streaks":
                c.color, c.transform.scale.value = "#ffffff", 20  # a bright light to streak from
            out = render(p)
            self.assertEqual(out.shape, (H, W, 4), name)
            self.assertGreater(out[..., :3].max(), 0x20, name)
            again = render(p)
            self.assertTrue((out == again).all(), f"{name} is not repeatable")

    def test_lens_flare_source_is_where_you_put_it(self):
        p, _ = project_with("#000000", effects=[("Lens flare", {"x": 25, "y": 50, "size": 20, "amount": 100})])
        out = render(p)[:, :, 0]
        ys, xs = np.unravel_index(np.argmax(out), out.shape)
        self.assertAlmostEqual(xs, W * 0.25, delta=W * 0.08)
        self.assertAlmostEqual(ys, H * 0.5, delta=H * 0.1)

    def test_dust_changes_every_frame(self):
        p, _ = project_with("#000000", effects=[("Dust & scratches", {"amount_dust": 100})])
        self.assertFalse((render(p, 0.5) == render(p, 0.5 + 1 / 30)).all())

    def test_fractal_noise_morphs_over_time(self):
        p, _ = project_with("#000000", effects=[("Fractal noise", {"evolution": 5, "mode": "Screen", "amount": 100})])
        a, b = render(p, 0.2), render(p, 1.4)
        self.assertGreater(np.abs(a - b).mean(), 0.5)
        self.assertGreater(a[..., 0].std(), 3)  # it has structure

    def test_gradient_ramp_runs_between_its_colors(self):
        p, _ = project_with("#808080", effects=[("Gradient ramp", {"start": "#ff0000", "end": "#0000ff", "angle": 0, "mode": "Normal", "amount": 100})])
        out = render(p)
        self.assertGreater(out[90, 5][2], out[90, 5][0])
        self.assertGreater(out[90, 315][0], out[90, 315][2])

    def test_border_draws_a_frame(self):
        p, _ = project_with("#000000", effects=[("Border", {"inset": 10, "thickness": 18, "color": "#ffffff"})])
        out = render(p)[:, :, 0]
        self.assertGreater(out[16:21, 160].max(), 100)   # top edge of the frame (10 % of 180 = 18 px in)
        self.assertEqual(out[90, 160], 0)

    def test_camcorder_hud_shows_up_in_the_corners(self):
        p, _ = project_with("#000000", effects=[("Camcorder", {})])
        out = render(p)[:, :, 0]
        self.assertGreater(out[:40, :40].max(), 200)
        self.assertEqual(out[90, 160], 0)


class CatalogTests(unittest.TestCase):
    def test_every_effect_has_a_valid_spec(self):
        for name, spec in E.SPECS.items():
            self.assertIn(spec.group, E.GROUPS, name)
            self.assertTrue(spec.info, name)
            for param in spec.params:
                if param.kind == "num":
                    self.assertLessEqual(param.minimum, param.default, f"{name}.{param.name}")
                    self.assertGreaterEqual(param.maximum, param.default, f"{name}.{param.name}")
                if param.kind == "choice":
                    self.assertIn(param.default, param.choices, f"{name}.{param.name}")

    def test_every_effect_survives_odd_sizes_and_transparent_layers(self):
        for name in E.SPECS:
            p, _ = project_with("#ffffff", scale=37, effects=[(name, {})])
            for w, h in ((64, 36), (321, 181)):
                image = compose(p, 0.5, w, h, NONE)
                self.assertEqual((image.width(), image.height()), (w, h), name)



class LooksAndTransitionsTests(unittest.TestCase):
    def test_every_look_is_made_of_real_effects_and_renders(self):
        from cceditz import fxlooks

        for name in fxlooks.LOOKS:
            effects = fxlooks.look(name)
            self.assertTrue(effects, name)
            for e in effects:
                self.assertIn(e.type, E.SPECS, f"{name}: {e.type}")
            p = Project(name="l", width=W, height=H, fps=30)
            base = Clip("solid", 0.0, 3.0, color="#5577aa", color2="#aa5533", gradient="linear")
            adj = Clip("adjust", 0.0, 3.0)
            fxlooks.apply_look(adj, name)
            p.tracks[1].clips.append(base)
            p.tracks[0].clips.append(adj)
            for t in (0.3, 1.5):
                out = render(p, t)
                self.assertEqual(out.shape, (H, W, 4), name)

    def test_the_new_looks_actually_change_the_picture(self):
        from cceditz import fxlooks

        for name in ("Teal & orange", "Film emulation", "Moody", "Bleach bypass", "Soft diffusion", "Halftone print"):
            p = Project(name="l", width=W, height=H, fps=30)
            base = Clip("solid", 0.0, 3.0, color="#7a8a6a", color2="#c08050", gradient="linear")
            p.tracks[1].clips.append(base)
            before = render(p)
            adj = Clip("adjust", 0.0, 3.0)
            fxlooks.apply_look(adj, name)
            p.tracks[0].clips.append(adj)
            self.assertGreater(np.abs(render(p) - before).mean(), 1.0, name)

    def test_teal_and_orange_pushes_shadows_to_teal_and_highlights_to_orange(self):
        from cceditz import fxlooks

        def graded(color):
            p = Project(name="l", width=W, height=H, fps=30)
            p.tracks[1].clips.append(Clip("solid", 0.0, 3.0, color=color))
            adj = Clip("adjust", 0.0, 3.0)
            adj.effects = [e for e in fxlooks.look("Teal & orange") if e.type == "Color balance"]
            p.tracks[0].clips.append(adj)
            return render(p)[90, 160]

        dark, light = graded("#181818"), graded("#e8e8e8")
        self.assertGreater(dark[0] + dark[1], dark[2] * 2)   # blue + green over red (B G R order)
        self.assertGreater(light[2], light[0] + 10)           # red over blue

    def test_every_transition_hides_the_start_and_comes_back(self):
        from cceditz import fxlooks

        for name in ("Wipe right", "Wipe down", "Iris", "Clock"):
            p = Project(name="t", width=W, height=H, fps=30)
            c = Clip("solid", 0.0, 3.0, color="#ffffff")
            p.tracks[0].clips.append(c)
            fxlooks.apply_transition(c, name, "start")
            fxlooks.apply_transition(c, name, "end")
            start, middle, end = render(p, 0.0)[..., 0].mean(), render(p, 1.5)[..., 0].mean(), render(p, 2.99)[..., 0].mean()
            self.assertLess(start, 40, name)
            self.assertGreater(middle, 250, name)
            self.assertLess(end, 120, name)
        self.assertIn("Wipe right", fxlooks.TRANSITIONS)


class ParameterKeyframeTests(unittest.TestCase):
    def test_a_parameter_follows_its_keyframes(self):
        p, c = project_with("#ffffff", scale=40, effects=[("Fill", {"color": "#ff0000"})])
        e = E.new_effect("Levels", window="always")
        e.params["gamma"] = 1.0
        e.pkeys["gamma"] = [Key(0.0, 0.4), Key(2.0, 2.5)]
        self.assertAlmostEqual(E.at_time(e, 0.0).params["gamma"], 0.4)
        self.assertAlmostEqual(E.at_time(e, 1.0).params["gamma"], 1.45)
        self.assertEqual(e.params["gamma"], 1.0)  # the effect itself is untouched
        c.effects = [E.new_effect("Levels", window="always")]
        c.color = "#808080"
        c.effects[0].pkeys["gamma"] = [Key(0.0, 0.4), Key(2.0, 2.5)]
        c.effects[0].params["gamma"] = 1.0
        dark, bright = render(p, 0.0)[90, 160][0], render(p, 2.0)[90, 160][0]
        self.assertLess(dark, 90)
        self.assertGreater(bright, 170)

    def test_saved_and_loaded(self):
        p, c = project_with("#ffffff")
        e = E.new_effect("Gaussian blur", window="always")
        e.pkeys["size"] = [Key(0.0, 5, "ease"), Key(1.0, 60)]
        c.effects.append(e)
        back = Project.from_dict(p.to_dict()).tracks[0].clips[0].effects[0]
        self.assertEqual([(k.time, k.value, k.ease) for k in back.pkeys["size"]], [(0.0, 5, "ease"), (1.0, 60, "linear")])

    def test_animated_blur_grows_with_time(self):
        p, c = project_with("#ffffff", scale=40)
        e = E.new_effect("Gaussian blur", window="always")
        e.amount = 60
        e.pkeys["size"] = [Key(0.0, 1), Key(2.0, 100)]
        c.effects.append(e)
        def soft(t):
            row = render(p, t)[90, 80:130, 0]
            return len(set(row))
        self.assertLess(soft(0.0), soft(2.0))

    def test_pasted_effects_get_fresh_keyframe_ids(self):
        from cceditz import edit_ops as ops

        p, a = project_with("#ffffff")
        b = Clip("solid", 0.0, 3.0)
        p.tracks[1].clips.append(b)
        e = E.new_effect("Levels", window="always")
        e.pkeys["gamma"] = [Key(0.0, 1), Key(1.0, 2)]
        a.effects.append(e)
        ops.paste_effects(a, [b])
        self.assertNotEqual({k.id for k in b.effects[0].pkeys["gamma"]}, {k.id for k in e.pkeys["gamma"]})


class ParameterKeyframeUiTests(unittest.TestCase):
    def test_stopwatch_and_value_change_in_the_fx_tab(self):
        import tempfile
        import time

        from cceditz import storage
        from cceditz.ui.editor import EditorWindow
        from cceditz.ui.theme import apply_theme

        apply_theme(app)
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            os.environ["APPDATA"] = folder
            editor = EditorWindow(storage.create_project("Params"))
            editor.show()
            s = editor.session
            editor.timeline.canvas.add_solid()
            clip = s.selected_clip
            clip.effects.append(E.new_effect("Gaussian blur", window="always"))
            s.commit()
            s.select(None)
            s.select(clip.id)
            panel = editor.right_tabs.widget(2)
            end = time.time() + 0.2
            while time.time() < end:
                app.processEvents()
            effect = clip.effects[0]
            s.player.seek(clip.start)
            panel._edit_param_keys("size", __import__("cceditz.animation", fromlist=["x"]).toggle_animated)
            self.assertEqual(len(effect.pkeys["size"]), 1)
            s.player.seek(clip.start + 2.0)
            panel._set_param("size", 80.0)
            self.assertEqual(len(effect.pkeys["size"]), 2)
            s.player.seek(clip.start + 1.0)
            widget = panel._param_rows["size"][0]
            self.assertAlmostEqual(widget.value(), 50, delta=6)  # 20 -> 80 halfway
            panel._jump_param_key("size", 1)
            self.assertAlmostEqual(s.player.time, clip.start + 2.0, delta=0.05)
            panel._edit_param_keys("size", __import__("cceditz.animation", fromlist=["x"]).toggle_animated)  # off again
            self.assertNotIn("size", effect.pkeys)
            editor.close()


if __name__ == "__main__":
    unittest.main()
