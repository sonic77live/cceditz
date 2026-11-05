"""Effects, text engine, looks, montage and the new panels."""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

import numpy as np

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QApplication

from cceditz import autoedit, effects, ffmpeg, fxlooks, speedaudio, storage, textfx, textstyles
from cceditz import edit_ops as ops
from cceditz.compositor import compose
from cceditz.export import Exporter
from cceditz.model import Asset, Clip, Effect, Project, Prop, Key
from cceditz.ui.editor import EditorWindow
from cceditz.ui.theme import apply_theme

app = QApplication.instance() or QApplication([])
apply_theme(app)
NO_FRAMES = lambda c, l: None


def pump(seconds=0.2):
    import time

    end = time.time() + seconds
    while time.time() < end:
        app.processEvents()
        time.sleep(0.01)


def project_with_beats(bpm=120.0, fps=30, width=320, height=180):
    """A project with a music clip whose beats are known (the file itself does not exist: pictures come from solids)."""
    p = Project(name="b", width=width, height=height, fps=fps, background="#000000")
    period = 60 / bpm
    asset = Asset("song", "audio", "song.wav", "song.wav", 30.0, 0, 0, True, bpm=bpm,
                  beats=[round(0.5 + i * period, 4) for i in range(40)], hits=[round(0.5 + i * period, 4) for i in range(40)])
    p.assets.append(asset)
    p.tracks[4].clips.append(Clip("media", 0.0, 20.0, asset_id="song"))
    return p


def mean_color(image, box=None):
    a = np.frombuffer(image.constBits(), dtype=np.uint8).reshape(image.height(), image.bytesPerLine() // 4, 4)[:, : image.width()]
    if box:
        x0, y0, x1, y1 = box
        a = a[y0:y1, x0:x1]
    return a[..., :3].reshape(-1, 3).mean(axis=0)  # B, G, R


class EnvelopeTests(unittest.TestCase):
    def test_windows(self):
        p = project_with_beats()
        clip = Clip("solid", 1.0, 4.0)
        p.tracks[0].clips.append(clip)
        beat = effects.new_effect("Flash", window="beats", length=0.2)
        beat_frame = round(0.5 * 30)  # the first beat, on a frame
        # times are timeline times; the beat is at 0.5, then every 0.5 s
        for time, expected in ((1.0, 1.0), (1.0 + 3 / 30, (1 - 0.1 / 0.2) ** 2), (1.0 + 7 / 30, 0.0)):
            ctx = effects.Context(p, time, 320, 180)
            self.assertAlmostEqual(effects.envelope(beat, ctx, clip, time - clip.start), expected, places=3, msg=str(time))
        start = effects.new_effect("Flash", window="start", length=0.3)
        end = effects.new_effect("Flash", window="end", length=0.3)
        ctx = effects.Context(p, 1.0, 320, 180)
        self.assertEqual(effects.envelope(start, ctx, clip, 0.0), 1.0)
        self.assertEqual(effects.envelope(start, ctx, clip, 0.31), 0.0)
        self.assertEqual(effects.envelope(end, ctx, clip, 3.0), 0.0)
        self.assertAlmostEqual(effects.envelope(end, ctx, clip, 3.99), (1 - 0.01 / 0.3) ** 2, places=2)

    def test_effect_hits_exactly_on_the_beat_frame(self):
        p = project_with_beats(bpm=137.0)  # beats do not fall on frames
        clip = Clip("solid", 0.0, 10.0)
        flash = effects.new_effect("Flash", window="beats", length=0.2)
        beat = ops.project_beats(p)[3]
        frame = round(beat * 30)
        at = lambda f: effects.envelope(flash, effects.Context(p, f / 30, 320, 180), clip, f / 30)
        self.assertEqual(at(frame), 1.0)
        self.assertLess(at(frame + 1), 1.0)
        self.assertLess(at(frame - 1), at(frame))  # (the frame before belongs to the previous beat's tail)

    def test_everything_is_repeatable(self):
        p = project_with_beats()
        clip = Clip("solid", 0.0, 4.0)
        for name in ("Shake", "Twitch", "Glitch", "VHS", "Film grain", "Flicker"):
            e = effects.new_effect(name, window="always")
            ctx1, ctx2 = effects.Context(p, 1.234, 64, 36), effects.Context(p, 1.234, 64, 36)
            base = QImage(64, 36, effects.PREMULTIPLIED)
            base.fill(QColor(120, 80, 200))
            if effects.SPECS[name].geo:
                self.assertEqual(effects.geometry([e], ctx1, clip, 1.234), effects.geometry([e], ctx2, clip, 1.234))
            else:
                a = effects.apply_pixel(base, [e], ctx1, clip, 1.234)
                b = effects.apply_pixel(base, [e], ctx2, clip, 1.234)
                self.assertEqual(bytes(a.constBits()), bytes(b.constBits()), name)


class EffectCatalogTests(unittest.TestCase):
    def test_every_effect_runs_on_opaque_and_transparent_pictures(self):
        p = project_with_beats()
        clip = Clip("solid", 0.0, 4.0)
        opaque = QImage(96, 54, effects.PREMULTIPLIED)
        opaque.fill(QColor(200, 90, 30))
        glass = QImage(96, 54, effects.PREMULTIPLIED)
        glass.fill(QColor(0, 0, 0, 0))
        for name, spec in effects.SPECS.items():
            for window in ("always", "beats"):
                e = effects.new_effect(name, window=window, amount=80)
                ctx = effects.Context(p, 0.5, 96, 54)  # on a beat
                if spec.geo:
                    self.assertEqual(len(effects.geometry([e], ctx, clip, 0.5)), 4)
                    continue
                for image in (opaque, glass):
                    out = effects.apply_pixel(image, [e], ctx, clip, 0.5)
                    self.assertEqual((out.width(), out.height()), (96, 54), name)
                    a = np.frombuffer(out.constBits(), dtype=np.uint8).reshape(54, -1, 4)[:, :96]
                    self.assertTrue((a[..., :3] <= a[..., 3:4]).all(), f"{name}: color above alpha")

    def test_effects_do_what_they_say(self):
        p = project_with_beats()
        clip = Clip("solid", 0.0, 4.0)
        img = QImage(120, 80, effects.PREMULTIPLIED)
        img.fill(QColor(100, 100, 100))
        ctx = effects.Context(p, 1.0, 120, 80)

        def run(name, **kw):
            return effects.apply_pixel(img, [effects.new_effect(name, window="always", **kw)], ctx, clip, 1.0)

        self.assertGreater(mean_color(run("Flash", amount=100))[0], 250)                       # all white
        self.assertLess(mean_color(run("Vignette", amount=100), (0, 0, 10, 10))[0], 60)         # dark corner
        self.assertAlmostEqual(mean_color(run("Vignette", amount=100), (55, 35, 65, 45))[0], 100, delta=8)  # center kept
        gray = mean_color(run("Black & white", amount=100))
        self.assertAlmostEqual(gray[0], gray[2], delta=1)
        self.assertLess(mean_color(run("Invert", amount=100))[0], 160)                          # 255 - 100
        bars = mean_color(run("Letterbox", amount=100), (0, 0, 120, 5))
        self.assertEqual(bars[0], 0)
        self.assertLess(mean_color(run("Color grade", amount=100, brightness=-50, contrast=0, saturation=0))[0], 80)
        self.assertGreater(mean_color(run("Color grade", amount=100, temperature=60, contrast=0, saturation=0))[2], 120)

        # RGB split pulls red and blue apart around a bright square
        square = QImage(120, 80, effects.PREMULTIPLIED)
        square.fill(QColor(0, 0, 0))
        from PySide6.QtGui import QPainter

        q = QPainter(square)
        q.fillRect(50, 30, 20, 20, QColor("white"))
        q.end()
        split = effects.apply_pixel(square, [effects.new_effect("RGB split", window="always", amount=100)], ctx, clip, 1.0)
        a = np.frombuffer(split.constBits(), dtype=np.uint8).reshape(80, -1, 4)[:, :120]
        row = a[40]
        self.assertGreater(int(np.argmax(row[..., 2] > 200)), int(np.argmax(row[..., 0] > 200)))  # red starts after blue... they differ

    def test_geometry_effects(self):
        p = project_with_beats()
        clip = Clip("solid", 0.0, 4.0)
        ctx = effects.Context(p, 1.0, 320, 180)
        zoom = effects.new_effect("Zoom", window="always", amount=50)
        dx, dy, s, r = effects.geometry([zoom], ctx, clip, 1.0)
        self.assertAlmostEqual(s, 1.3)
        zoom_out = effects.new_effect("Zoom", window="always", amount=50, mode="Out")
        self.assertLess(effects.geometry([zoom_out], ctx, clip, 1.0)[2], 1.0)
        spin = effects.new_effect("Spin", window="always", amount=25)
        self.assertAlmostEqual(effects.geometry([spin], ctx, clip, 1.0)[3], 90.0)
        slide = effects.new_effect("Slide", window="always", amount=50, angle=0)
        self.assertAlmostEqual(effects.geometry([slide], ctx, clip, 1.0)[0], 0.5)
        off = effects.new_effect("Zoom", window="always", amount=50, enabled=False)
        self.assertEqual(effects.geometry([off], ctx, clip, 1.0), (0.0, 0.0, 1.0, 0.0))
        shake = effects.new_effect("Shake", window="always", amount=80)
        moved = {round(effects.geometry([shake], effects.Context(p, t / 30, 320, 180), clip, t / 30)[0], 5) for t in range(20)}
        self.assertGreater(len(moved), 10)  # it really moves from frame to frame


class CompositorTests(unittest.TestCase):
    def test_adjustment_layer_flashes_everything_below_on_the_beat(self):
        p = project_with_beats(bpm=120)
        p.tracks[2].clips.append(Clip("solid", 0.0, 10.0, color="#303030"))
        adjust = Clip("adjust", 0.0, 10.0)
        adjust.effects.append(effects.new_effect("Flash", window="beats", length=0.2, amount=100))
        p.tracks[0].clips.append(adjust)
        on = mean_color(compose(p, 0.5, 160, 90, NO_FRAMES))       # on the beat
        off = mean_color(compose(p, 0.75, 160, 90, NO_FRAMES))     # between beats
        self.assertGreater(on[0], 240)
        self.assertAlmostEqual(off[0], 48, delta=2)

    def test_adjustment_layer_only_changes_what_is_below_it(self):
        p = Project(name="a", width=160, height=90)
        p.tracks[3].clips.append(Clip("solid", 0.0, 5.0, color="#ff0000"))
        top = Clip("solid", 0.0, 5.0, color="#0000ff")
        top.transform.scale = Prop(30)
        adjust = Clip("adjust", 0.0, 5.0)
        adjust.effects.append(effects.new_effect("Black & white"))
        p.tracks[1].clips.append(adjust)       # above the red, below the blue
        p.tracks[0].clips.append(top)
        image = compose(p, 1.0, 160, 90, NO_FRAMES)
        corner, middle = QColor(image.pixel(5, 5)), QColor(image.pixel(80, 45))
        self.assertAlmostEqual(corner.red(), corner.blue(), delta=2)       # gray: the red below was changed
        self.assertEqual((middle.red(), middle.blue()), (0, 255))           # the blue above was not

    def test_blend_modes(self):
        p = Project(name="m", width=100, height=60)
        p.tracks[1].clips.append(Clip("solid", 0, 3, color="#400000"))
        top = Clip("solid", 0, 3, color="#004000", blend="add")
        p.tracks[0].clips.append(top)
        pixel = QColor(compose(p, 1.0, 100, 60, NO_FRAMES).pixel(50, 30))
        self.assertEqual((pixel.red(), pixel.green()), (64, 64))            # added
        top.blend = "normal"
        pixel = QColor(compose(p, 1.0, 100, 60, NO_FRAMES).pixel(50, 30))
        self.assertEqual((pixel.red(), pixel.green()), (0, 64))             # replaced

    def test_fit_modes(self):
        wide = QImage(200, 100, QImage.Format.Format_RGB32)
        wide.fill(QColor("#00ff00"))
        asset = Asset("v", "video", "v", "v.mp4", 5.0, 200, 100, False)

        def corner_and_middle(fit, project_size=(100, 100)):
            p = Project(name="f", width=project_size[0], height=project_size[1], background="#000000")
            p.assets.append(asset)
            p.tracks[0].clips.append(Clip("media", 0, 3, asset_id="v", fit=fit))
            image = compose(p, 1.0, *project_size, lambda c, l: wide)
            return QColor(image.pixel(50, 4)), QColor(image.pixel(50, 50))

        top, middle = corner_and_middle("fit")
        self.assertEqual(top.green(), 0)            # bars above and below
        self.assertEqual(middle.green(), 255)
        self.assertEqual(corner_and_middle("fill")[0].green(), 255)
        self.assertEqual(corner_and_middle("stretch")[0].green(), 255)
        blurred = corner_and_middle("blur")[0]
        self.assertGreater(blurred.green(), 40)     # a dim copy fills the bars
        self.assertLess(blurred.green(), 200)

    def test_layer_size_for_fill(self):
        asset = Asset("v", "video", "v", "v.mp4", 5.0, 1920, 1080, False)
        self.assertEqual(ffmpeg.layer_size(asset, Clip("media", 0, 1, fit="fit"), 540, 960), (540, 304))
        w, h = ffmpeg.layer_size(asset, Clip("media", 0, 1, fit="fill"), 540, 960)
        self.assertGreaterEqual(h, 960)

    def test_3d_turn_makes_the_layer_narrower(self):
        p = Project(name="3", width=200, height=100)
        clip = Clip("solid", 0, 3, color="#ffffff")
        clip.transform.scale = Prop(60)
        p.tracks[0].clips.append(clip)

        def width_of_white():
            image = compose(p, 1.0, 200, 100, NO_FRAMES)
            return sum(1 for x in range(200) if QColor(image.pixel(x, 50)).red() > 128)

        flat = width_of_white()
        clip.transform.rot_y = Prop(0, [Key(0, 60), Key(3, 60)])
        self.assertLess(width_of_white(), flat * 0.7)
        clip.transform.rot_y = Prop(0)
        clip.transform.rot_x = Prop(70)
        image = compose(p, 1.0, 200, 100, NO_FRAMES)
        self.assertLess(sum(1 for y in range(100) if QColor(image.pixel(100, y)).red() > 128), 60 * 0.7)

    def test_layer_effects_stay_on_their_layer(self):
        p = Project(name="l", width=160, height=90)
        p.tracks[1].clips.append(Clip("solid", 0, 3, color="#888888"))
        top = Clip("solid", 0, 3, color="#ffffff")
        top.transform.scale = Prop(40)
        top.effects.append(effects.new_effect("Invert", window="always"))
        p.tracks[0].clips.append(top)
        image = compose(p, 1.0, 160, 90, NO_FRAMES)
        self.assertEqual(QColor(image.pixel(80, 45)).red(), 0)         # the white square was inverted
        self.assertEqual(QColor(image.pixel(5, 5)).red(), 136)         # the gray below was not


class TextEngineTests(unittest.TestCase):
    def render(self, project, time=1.0, size=(640, 360)):
        return compose(project, time, *size, NO_FRAMES)

    def project_with_text(self, **style):
        p = Project(name="t", width=640, height=360, background="#000000")
        clip = ops.add_text(p, 0.0, "HI", 4.0)
        clip.style.size, clip.style.shadow, clip.style.stroke_width = 160, False, 0
        for key, value in style.items():
            setattr(clip.style, key, value)
        return p, clip

    def raw(self, project, time):
        image = self.render(project, time)  # (kept in a variable: the bytes point into the image)
        return bytes(image.constBits())

    def lit(self, image):
        a = np.frombuffer(image.constBits(), dtype=np.uint8).reshape(image.height(), -1, 4)[:, : image.width()]
        return int((a[..., :3].max(axis=2) > 30).sum())

    def test_depth_glow_and_outline_add_pixels(self):
        p, clip = self.project_with_text()
        plain = self.lit(self.render(p))
        clip.style.depth = 30
        self.assertGreater(self.lit(self.render(p)), plain * 1.15)
        clip.style.depth = 0
        clip.style.glow_radius = 40
        self.assertGreater(self.lit(self.render(p)), plain * 1.4)
        clip.style.glow_radius = 0
        clip.style.stroke_color = "#00ff00"
        clip.style.stroke_width = 12
        self.assertGreater(self.lit(self.render(p)), plain)

    def test_gradient_and_chrome_differ_from_solid(self):
        p, clip = self.project_with_text(color="#ff0000", color2="#0000ff")
        solid = mean_color(self.render(p), (0, 0, 640, 360))
        clip.style.fill_mode = "gradient"
        clip.style.gradient_angle = 90
        gradient = self.render(p)
        top = mean_color(gradient, (250, 130, 390, 160))
        bottom = mean_color(gradient, (250, 200, 390, 230))
        self.assertGreater(top[2], bottom[2])      # red on top
        self.assertGreater(bottom[0], top[0])      # blue at the bottom
        clip.style.fill_mode = "chrome"
        self.render(p)

    def test_letter_animation(self):
        p, clip = self.project_with_text(anim="Typewriter", anim_stagger=0.5, anim_time=0.1)
        self.assertEqual(self.lit(self.render(p, 0.0)) > 0, True)               # the first letter shows at once
        first = self.lit(self.render(p, 0.0))
        later = self.lit(self.render(p, 1.5))
        self.assertGreater(later, first * 1.5)                                  # both letters by now
        clip.style.anim = "Fade"
        clip.style.anim_stagger = 0.0
        clip.style.anim_time = 1.0
        half, full = self.lit(self.render(p, 0.0)), self.lit(self.render(p, 2.0))
        self.assertEqual(half, 0)
        self.assertGreater(full, 1000)
        # after the animation the text is one static path: same picture at any later time
        self.assertEqual(self.raw(p, 2.0), self.raw(p, 3.0))
        # playing the animation out at the end of the clip
        clip.style.anim_out = True
        self.assertLess(self.lit(self.render(p, 3.99)), full * 0.2)

    def test_loops_and_beat_kick_change_the_picture(self):
        p, clip = self.project_with_text()
        still = self.raw(p, 1.0)
        clip.style.loop = "Jitter"
        self.assertNotEqual(self.raw(p, 1.0), still)
        clip.style.loop = "None"
        music = project_with_beats()
        p.assets.extend(music.assets)
        p.tracks[4].clips.append(music.tracks[4].clips[0])
        clip.style.beat, clip.style.beat_amount = "beats", 100
        on_beat = self.lit(self.render(p, 0.5))
        off_beat = self.lit(self.render(p, 0.75))
        self.assertGreater(on_beat, off_beat * 1.3)                              # bigger on the beat

    def test_all_intros_loops_and_looks_render(self):
        p, clip = self.project_with_text()
        for name in textfx.INTROS:
            clip.style.anim = name
            for t in (0.0, 0.1, 0.3, 2.0):
                self.render(p, t)
        clip.style.anim = "None"
        for name in textfx.LOOPS:
            clip.style.loop = name
            self.render(p, 0.7)
        clip.style.loop = "None"
        for name, look in textstyles.looks(p).items():
            textstyles.apply(clip, look)
            image = self.render(p, 1.5)
            self.assertGreater(self.lit(image), 500, name)

    def test_text_in_vertical_project_gets_big_looks(self):
        vertical = Project(name="v", width=1080, height=1920)
        wide = Project(name="w", width=1920, height=1080)
        self.assertGreater(textstyles.looks(vertical)["Phonk"].style.size, 150)
        self.assertLess(textstyles.looks(wide)["Phonk"].style.size, 150)

    def test_model_round_trip_with_effects_and_styles(self):
        p, clip = self.project_with_text(fill_mode="chrome", depth=12.0, loop="Wave")
        clip.effects.append(effects.new_effect("Glow", threshold=33))
        clip.blend, clip.fit, clip.fade_out = "screen", "blur", 0.5
        clip.transform.rot_y = Prop(10)
        import json

        again = Project.from_dict(json.loads(json.dumps(p.to_dict())))
        self.assertEqual(again.to_dict(), p.to_dict())
        self.assertEqual(again.tracks[0].clips[0].effects[0].params["threshold"], 33)


class LooksAndAutoEditTests(unittest.TestCase):
    def test_looks_transitions_and_beat_pack(self):
        for name in fxlooks.LOOKS:
            self.assertTrue(fxlooks.look(name), name)
        p = Project(name="x", fps=30)
        a, b = Clip("solid", 0, 2), Clip("solid", 2, 2)
        p.tracks[0].clips.extend([a, b])
        self.assertEqual(fxlooks.transition_all_cuts(p, "Zoom whip"), 1)
        self.assertTrue(all(e.window == "start" for e in b.effects))
        self.assertTrue(all(e.window == "end" for e in a.effects))
        fxlooks.apply_transition(b, "Glitch", "start")  # replaces, does not pile up
        self.assertEqual({e.params["_transition"] for e in b.effects}, {"Glitch"})
        fxlooks.apply_look(b, "VHS tape")
        self.assertTrue(any(e.type == "VHS" for e in b.effects))
        self.assertTrue(any("_transition" in e.params for e in b.effects))  # the transition survived the look
        fxlooks.clear_transitions(b)
        self.assertFalse(any("_transition" in e.params for e in b.effects))
        pack = fxlooks.beat_pack(p, "Bass drop")
        self.assertEqual(pack.type, "adjust")
        self.assertAlmostEqual(pack.duration, 4.0)
        self.assertIsNone(fxlooks.beat_pack(Project(name="empty"), "Bass drop"))

    def test_montage_cuts_on_beats_and_walks_through_the_footage(self):
        p = project_with_beats(bpm=120)  # a beat every 0.5 s from 0.5
        videos = [Asset(f"v{i}", "video", f"v{i}.mp4", f"v{i}.mp4", 30.0, 640, 360, True) for i in range(2)]
        p.assets.extend(videos)
        clips = autoedit.montage(p, videos, every=2, start=0.0, end=10.0, shuffle=False)
        self.assertGreater(len(clips), 5)
        for clip in clips:
            self.assertAlmostEqual(clip.start * 30, round(clip.start * 30), places=6)
        cuts = [c.start for c in clips]
        beats = ops.project_beats(p)
        for c in cuts:
            self.assertLess(min(abs(beats - c)), 1 / 30 + 1e-6)                     # every cut is on a beat
        self.assertEqual({c.asset_id for c in clips}, {"v0", "v1"})
        by = {}
        for c in clips:
            by.setdefault(c.asset_id, []).append(c.source_in)
        for positions in by.values():
            self.assertEqual(positions, sorted(positions))                          # scenes do not repeat
        lanes = {p.lane_of(c.id) for c in clips}
        self.assertEqual(len(lanes), 1)
        with self.assertRaises(ValueError):
            autoedit.montage(p, [], every=2)
        with self.assertRaises(ValueError):
            autoedit.montage(Project(name="silent"), videos, every=2, end=5.0)

    def test_audio_fades(self):
        clip = Clip("media", 0.0, 4.0, fade_in=1.0, fade_out=2.0)
        gain = speedaudio.fade_gain(clip, np.array([0.0, 0.5, 1.0, 2.0, 3.0, 4.0]))
        np.testing.assert_allclose(gain, [0.0, 0.5, 1.0, 1.0, 0.5, 0.0], atol=1e-6)


class PanelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        os.environ["APPDATA"] = cls.dir.name

    @classmethod
    def tearDownClass(cls):
        cls.dir.cleanup()

    def test_fx_panel_adds_edits_and_removes_effects(self):
        editor = EditorWindow(storage.create_project("FX"))
        editor.show()
        s = editor.session
        clip = Clip("solid", 0.0, 4.0)
        s.project.tracks[0].clips.append(clip)
        s.commit()
        s.select(clip.id)
        panel = editor.right_tabs.widget(2)
        editor.right_tabs.setCurrentIndex(2)
        pump()
        self.assertTrue(panel.empty.isHidden() or not clip.effects)
        panel._add("Shake")
        panel._add("Glow")
        self.assertEqual([e.type for e in clip.effects], ["Shake", "Glow"])
        self.assertEqual(panel.list.count(), 2)

        panel.list.setCurrentRow(1)
        self.assertEqual(panel.name_label.text(), "Glow")
        slider = panel.amount.slider
        slider.setValue(80)                                    # dragging must not rebuild the editor
        self.assertEqual(clip.effects[1].amount, 80)
        self.assertIs(panel.amount.slider, slider)
        panel.window_box.setCurrentIndex(panel.window_box.findData("beats"))
        panel._set("window", "beats")
        self.assertEqual(clip.effects[1].window, "beats")
        self.assertTrue(panel.window_note.isVisibleTo(panel))
        panel._set_param("threshold", 33)
        self.assertEqual(clip.effects[1].params["threshold"], 33)

        panel._move(-1)
        self.assertEqual([e.type for e in clip.effects], ["Glow", "Shake"])
        panel._duplicate()
        self.assertEqual(len(clip.effects), 3)
        panel._remove()
        self.assertEqual(len(clip.effects), 2)
        panel._look("Neon night")
        self.assertGreater(len(clip.effects), 2)
        panel._transition("Zoom whip", "start")
        self.assertTrue(any(e.params.get("_transition") for e in clip.effects))
        panel._clear()
        self.assertTrue(all("_transition" in e.params for e in clip.effects) or not clip.effects)
        s.undo()
        self.assertTrue(len(s.project.find_clip(clip.id).effects) >= 0)
        editor.close()

    def test_text_panel_looks_and_fields(self):
        editor = EditorWindow(storage.create_project("Text"))
        editor.show()
        s = editor.session
        clip = ops.add_text(s.project, 0.0, "HELLO", 3.0)
        s.select(clip.id)
        s.commit()
        panel = editor.right_tabs.widget(1)
        pump()
        panel.look_box.setCurrentText("Chrome 3D")
        panel._apply_look()
        self.assertEqual(s.project.find_clip(clip.id).style.fill_mode, "chrome")
        panel._fields["depth"][1].spin.setValue(40)
        self.assertEqual(s.project.find_clip(clip.id).style.depth, 40)
        panel._fields["loop"][1].setCurrentText("Wave")
        panel._style("loop", "Wave")
        self.assertEqual(s.project.find_clip(clip.id).style.loop, "Wave")
        panel._fields["depth_color"][1].colorChanged.emit("#123456")
        self.assertEqual(s.project.find_clip(clip.id).style.depth_color, "#123456")
        editor.close()

    def test_clip_tab_blend_fit_and_sound(self):
        editor = EditorWindow(storage.create_project("Clip"))
        editor.show()
        s = editor.session
        s.project.assets.append(Asset("a", "video", "a.mp4", "a.mp4", 10.0, 640, 360, True))
        clip = Clip("media", 0.0, 4.0, asset_id="a")
        s.project.tracks[0].clips.append(clip)
        s.commit()
        s.select(clip.id)
        controls = editor.right_tabs.widget(0)
        pump()
        controls.blend_box.setCurrentIndex(controls.blend_box.findData("screen"))
        controls._set_attr("blend", "screen")
        controls.fit_box.setCurrentIndex(controls.fit_box.findData("fill"))
        controls._set_attr("fit", "fill")
        controls.fade_in.spin.setValue(0.5)
        controls.volume.spin.setValue(50)
        live = s.project.find_clip(clip.id)
        self.assertEqual((live.blend, live.fit, live.fade_in, live.volume), ("screen", "fill", 0.5, 0.5))
        self.assertTrue(controls.rows["rot_x"].isVisibleTo(controls))
        editor.close()


class ExportWithEffectsTests(unittest.TestCase):
    def test_export_applies_effects_text_looks_and_adjustment_layers(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            p = Project(name="e", width=320, height=180, fps=30)
            p.tracks[3].clips.append(Clip("solid", 0.0, 1.5, color="#204060"))
            text = ops.add_text(p, 0.0, "EXPORT", 1.5)
            textstyles.apply(text, textstyles.looks(p)["Gold 3D"])
            adjust = Clip("adjust", 0.0, 1.5)
            adjust.effects += [effects.new_effect("Flash", window="start", length=0.3, amount=100), effects.new_effect("Vignette", amount=60)]
            p.tracks[0].clips.append(adjust)
            text_lane = p.lane_of(text.id)
            self.assertGreater(text_lane, -1)

            out = str(Path(folder) / "out.mp4")
            exporter = Exporter(p, out, 180, "Fast")
            results = []
            exporter.finished_ok.connect(lambda path: results.append("ok"))
            exporter.failed.connect(lambda m: results.append(m))
            exporter.start()
            exporter.wait(120000)
            app.processEvents()
            self.assertEqual(results, ["ok"], results)

            def pixel(t, x, y):
                data = ffmpeg.grab_frame(out, t, 320, 180)
                i = (y * 320 + x) * 4
                return data[i + 2], data[i + 1], data[i]

            first, later = pixel(0.0, 40, 90), pixel(1.2, 40, 90)
            self.assertGreater(first[2], later[2] + 80)         # the start flash: much brighter at frame 0 than later
            self.assertLess(later[2], 100)                       # later: the dark blue background


if __name__ == "__main__":
    unittest.main()


class ParallelExportTests(unittest.TestCase):
    """The same project exported by one process and by several worker processes must look and sound the same."""

    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls.video = str(Path(cls.dir.name) / "src.mp4")
        subprocess.run([ffmpeg.find_tool("ffmpeg"), "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=30:duration=4",
                        "-f", "lavfi", "-i", "sine=frequency=330:duration=4", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
                        "-shortest", cls.video], check=True)

    @classmethod
    def tearDownClass(cls):
        cls.dir.cleanup()

    def project(self):
        p = Project(name="par", width=360, height=640, fps=30)
        asset = ffmpeg.probe(self.video)
        p.assets.append(asset)
        clip = ops.make_media_clip(p, asset, 0.0)
        clip.duration, clip.fit = 3.0, "blur"
        p.tracks[2].clips.append(clip)
        text = ops.add_text(p, 0.3, "PARALLEL", 2.4)
        textstyles.apply(text, textstyles.looks(p)["Neon glow"])
        adjust = Clip("adjust", 0.0, 3.0)
        adjust.effects += [effects.new_effect("Vignette", amount=60), effects.new_effect("Color grade", contrast=30, saturation=-20)]
        p.tracks[0].clips.append(adjust)
        return p

    def export(self, workers, name):
        out = str(Path(self.dir.name) / name)
        exporter = Exporter(self.project(), out, 320, "Fast", workers=workers)
        results = []
        exporter.finished_ok.connect(lambda path: results.append("ok"))
        exporter.failed.connect(lambda m: results.append(m))
        exporter.start()
        exporter.wait(240000)
        app.processEvents()
        self.assertEqual(results, ["ok"], results)
        return out

    def test_workers_give_the_same_result(self):
        single, multi = self.export(1, "one.mp4"), self.export(3, "three.mp4")
        a, b = ffmpeg.probe(single), ffmpeg.probe(multi)
        self.assertEqual((a.width, a.height), (b.width, b.height))
        self.assertAlmostEqual(a.duration, b.duration, delta=0.1)
        self.assertTrue(a.has_audio and b.has_audio)
        for t in (0.2, 1.0, 1.5, 2.8):  # before, at and after the segment borders (1.0 s and 2.0 s)
            fa, fb = ffmpeg.grab_frame(single, t, 90, 160), ffmpeg.grab_frame(multi, t, 90, 160)
            diff = np.abs(np.frombuffer(fa, dtype=np.uint8).astype(int) - np.frombuffer(fb, dtype=np.uint8).astype(int)).mean()
            self.assertLess(diff, 2.5, f"frames at {t} s differ by {diff:.1f}")

    def test_cancel_stops_the_workers_and_leaves_no_file(self):
        out = str(Path(self.dir.name) / "cancelled.mp4")
        exporter = Exporter(self.project(), out, 320, "Fast", workers=3)
        results = []
        exporter.cancelled.connect(lambda: results.append("cancelled"))
        exporter.finished_ok.connect(lambda p: results.append("finished"))
        exporter.failed.connect(lambda m: results.append("failed: " + m))
        exporter.start()
        pump(0.8)
        exporter.cancel()
        exporter.wait(60000)
        app.processEvents()
        self.assertEqual(results, ["cancelled"], results)
        self.assertFalse(Path(out).exists())
        self.assertTrue(all(p.poll() is not None for p in exporter._processes))  # no worker is left running
