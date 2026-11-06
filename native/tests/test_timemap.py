"""Time remap (an After-Effects style curve of file time): the maths, the editing helpers, and real pictures / sound."""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

import numpy as np

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from cceditz import edit_ops as ops
from cceditz import ffmpeg, remap, speedaudio
from cceditz.model import Clip, Key, Project, Prop
from cceditz.player import Feed

app = QApplication.instance() or QApplication([])


def mapped(*keys, duration=4.0, source_in=0.0) -> Clip:
    clip = Clip("media", 0.0, duration, source_in=source_in)
    clip.transform.time_map = Prop(0, [Key(*k) for k in keys])
    return clip


class CurveTests(unittest.TestCase):
    def test_linear_ease_and_hold(self):
        prop = Prop(0, [Key(0, 10, "linear"), Key(2, 20, "ease"), Key(4, 40, "hold"), Key(6, 0)])
        np.testing.assert_allclose(remap.curve(prop, np.array([-1, 0, 1, 2, 3, 4, 5, 6, 9.0])),
                                   [10, 10, 15, 20, 30, 40, 40, 0, 0])

    def test_matches_animation_value_at(self):
        from cceditz.animation import value_at

        prop = Prop(0, [Key(0, 5, "ease"), Key(1.5, 1, "linear"), Key(3, 9, "hold"), Key(4, 2)])
        for t in np.linspace(-0.5, 4.5, 41):
            self.assertAlmostEqual(remap.curve(prop, float(t)), value_at(prop, float(t)), places=9)

    def test_offset_is_relative_to_source_in(self):
        clip = mapped((0, 3.0), (2, 5.0), source_in=3.0)
        self.assertAlmostEqual(remap.source_offset(clip, 1.0), 1.0)
        self.assertAlmostEqual(remap.source_time(clip, 1.0), 4.0)
        self.assertTrue(remap.has_map(clip))
        self.assertFalse(remap.is_plain(clip))

    def test_forward_and_reverse(self):
        self.assertTrue(remap.is_forward(mapped((0, 0), (2, 3), (3, 3))))
        self.assertFalse(remap.is_forward(mapped((0, 3), (2, 0))))
        self.assertTrue(remap.is_forward(Clip("media", 0, 1)))

    def test_range_and_span(self):
        clip = mapped((0, 2.0), (1, 6.0), (2, 1.0), duration=2.0)
        self.assertEqual(remap.source_range(clip), (1.0, 6.0))
        plain = Clip("media", 0, 2.0, source_in=1.0)
        plain.transform.speed = Prop(200)
        self.assertEqual(remap.source_range(plain), (1.0, 5.0))
        self.assertAlmostEqual(remap.source_span(plain), 4.0)

    def test_local_times_forward_and_backward(self):
        clip = mapped((0, 0.0), (2, 4.0), duration=2.0)
        np.testing.assert_allclose(remap.local_times(clip, [0.0, 2.0, 4.0]), [0.0, 1.0, 2.0], atol=1e-2)
        self.assertTrue(np.isnan(remap.local_times(clip, [5.0])).all())
        back = mapped((0, 4.0), (2, 0.0), duration=2.0)  # plays the file backwards
        np.testing.assert_allclose(remap.local_times(back, [4.0, 2.0, 0.0]), [0.0, 1.0, 2.0], atol=1e-2)

    def test_local_times_where_the_curve_turns_around(self):
        clip = mapped((0, 0.0), (2, 2.0), (4, 0.0), duration=4.0)  # forwards then backwards over the same part
        found = remap.local_times(clip, [1.0])
        self.assertAlmostEqual(float(found[0]), 1.0, delta=1e-2)  # the first time it is there
        self.assertTrue(np.isnan(remap.local_times(clip, [3.0])).all())

    def test_hold_key_stops_the_picture(self):
        clip = mapped((0, 1.0, "hold"), (2, 5.0))
        self.assertEqual(remap.source_time(clip, 1.9), 1.0)


class EditingTests(unittest.TestCase):
    def test_enable_keeps_the_playing_the_same(self):
        clip = Clip("media", 0.0, 4.0, source_in=2.0)
        clip.transform.speed = Prop(100, [Key(0, 100, "ease"), Key(2, 300, "linear"), Key(4, 50)])
        times = np.linspace(0, 4, 17)
        before = remap.source_time(clip, times)
        remap.enable_map(clip)
        self.assertTrue(remap.has_map(clip))
        self.assertTrue(remap.is_forward(clip))
        self.assertFalse(clip.transform.speed.keys)
        np.testing.assert_allclose(remap.source_time(clip, times), before, atol=0.08)

    def test_constant_speed_becomes_two_keys(self):
        clip = Clip("media", 0.0, 3.0, source_in=1.0)
        clip.transform.speed = Prop(200)
        remap.enable_map(clip)
        self.assertEqual([(k.time, k.value) for k in clip.transform.time_map.keys], [(0.0, 1.0), (3.0, 7.0)])

    def test_disable_returns_to_normal_playing(self):
        clip = mapped((0, 3.0), (2, 5.0), duration=2.0)
        remap.disable_map(clip)
        self.assertTrue(remap.is_plain(clip))
        self.assertEqual(clip.source_in, 3.0)

    def test_reverse(self):
        clip = Clip("media", 0.0, 2.0, source_in=1.0)
        remap.reverse_map(clip)
        self.assertFalse(remap.is_forward(clip))
        self.assertAlmostEqual(remap.source_time(clip, 0.0), 3.0)
        self.assertAlmostEqual(remap.source_time(clip, 2.0), 1.0)
        self.assertAlmostEqual(remap.source_time(clip, 0.5), 2.5)
        remap.reverse_map(clip)  # and back
        self.assertTrue(remap.is_forward(clip))
        self.assertAlmostEqual(remap.source_time(clip, 0.5), 1.5)

    def test_reverse_keeps_ease_on_the_right_segment(self):
        clip = mapped((0, 0.0, "ease"), (1, 1.0, "linear"), (2, 4.0), duration=2.0)
        times = np.linspace(0, 2, 41)
        forward = remap.source_time(clip, times)
        remap.reverse_map(clip)
        np.testing.assert_allclose(remap.source_time(clip, times), forward[::-1], atol=1e-9)

    def test_freeze_toggles_a_hold_key(self):
        clip = Clip("media", 0.0, 4.0)
        remap.toggle_hold(clip, 1.0)
        key = next(k for k in clip.transform.time_map.keys if abs(k.time - 1.0) < 0.02)
        self.assertEqual(key.ease, "hold")
        self.assertAlmostEqual(key.value, 1.0)
        remap.toggle_hold(clip, 1.0)
        self.assertEqual(key.ease, "linear")

    def test_split_continues_the_curve(self):
        project = Project(name="s", fps=30)
        clip = mapped((0, 4.0), (2, 0.0), (4, 3.0))
        project.tracks[0].clips.append(clip)
        before = remap.source_time(clip, 1.5)
        right = ops.split_clip(project, clip, 1.5)
        self.assertIsNotNone(right)
        self.assertAlmostEqual(remap.source_time(right, 0.0), before, places=6)
        self.assertAlmostEqual(remap.source_time(right, 1.0), remap.curve(mapped((0, 4.0), (2, 0.0), (4, 3.0)).transform.time_map, 2.5), places=6)

    def test_trimming_the_start_keeps_the_picture(self):
        prop = Prop(0, [Key(0, 4.0), Key(2, 0.0), Key(4, 3.0)])
        trimmed = remap.trimmed_speed(prop, 1.0)
        for t in (0.0, 0.5, 1.0, 3.0):
            self.assertAlmostEqual(remap.curve(trimmed, t), remap.curve(prop, t + 1.0), places=6)

    def test_clamp_map_and_length(self):
        project = Project(name="c")
        asset = ffmpeg_asset(10.0)
        project.assets.append(asset)
        clip = mapped((0, -2.0), (1, 99.0))
        clip.asset_id = asset.id
        ops.clamp_map(project, clip)
        self.assertEqual([k.value for k in clip.transform.time_map.keys], [0.0, 10.0])
        self.assertEqual(ops.max_length(project, clip), float("inf"))


def ffmpeg_asset(duration):
    from cceditz.model import Asset

    return Asset(id="a", kind="video", name="a", path="a.mp4", duration=duration)


class SoundTests(unittest.TestCase):
    def test_backwards_clip_reads_the_sound_backwards(self):
        data = np.stack([np.arange(44100 * 2)] * 2, axis=1).astype(np.int16) % 30000  # a ramp: sample number
        clip = mapped((0, 1.0), (1, 0.0), duration=1.0)
        out = speedaudio.render_block(data, clip, 0.0, 4410, origin=0.0)
        self.assertGreater(out[1, 0], 0)
        # sample n of the output is sample (44100 - n) of the file
        np.testing.assert_allclose(out[100, 0], data[44100 - 100, 0], atol=1.5)
        np.testing.assert_allclose(out[2000, 0], data[44100 - 2000, 0], atol=1.5)

    def test_frozen_picture_is_silent(self):
        data = np.ones((44100, 2), dtype=np.int16) * 1000
        clip = mapped((0, 0.5, "hold"), (1, 0.9), duration=1.0)
        out = speedaudio.render_block(data, clip, 0.0, 4410, origin=0.0)
        self.assertTrue((out == 0).all())

    def test_range_decides_what_is_decoded(self):
        clip = mapped((0, 2.0), (1, 6.0), (2, 1.0), duration=2.0)
        first, last = remap.source_range(clip)
        self.assertEqual((first, last), (1.0, 6.0))


class MediaTests(unittest.TestCase):
    """A video whose red channel grows with time (255 at 4 s)."""

    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls.video = str(Path(cls.dir.name) / "ramp.mp4")
        subprocess.run([ffmpeg.find_tool("ffmpeg"), "-v", "error", "-y", "-f", "lavfi", "-i",
                        "nullsrc=s=320x180:r=30:d=4,geq=r='255*T/4':g=0:b=0", "-c:v", "libx264", "-crf", "10",
                        "-pix_fmt", "yuv444p", cls.video], check=True)
        cls.asset = ffmpeg.probe(cls.video)

    @classmethod
    def tearDownClass(cls):
        cls.dir.cleanup()

    def reds(self, clip, times):
        feed = Feed(clip, self.asset, 30, (320, 180), 0.0)
        try:
            return [feed.advance(t, block=True).pixelColor(160, 90).red() for t in times]
        finally:
            feed.stop()

    def test_reverse_pictures_get_darker(self):
        clip = mapped((0, 3.5), (2, 0.5), duration=2.0)  # red 223 -> 32, going down
        times = [0.0, 0.5, 1.0, 1.5, 2.0 - 1 / 30]
        reds = self.reds(clip, times)
        self.assertEqual(reds, sorted(reds, reverse=True))
        for t, red in zip(times, reds):
            self.assertAlmostEqual(red, 255 * remap.source_time(clip, t) / 4, delta=14, msg=f"at {t}")

    def test_forward_then_back_then_forward(self):
        clip = mapped((0, 1.0), (1, 3.0), (2, 1.0), (3, 2.0), duration=3.0)
        times = [i / 30 for i in range(0, 90, 7)]
        reds = self.reds(clip, times)
        for t, red in zip(times, reds):
            self.assertAlmostEqual(red, 255 * remap.source_time(clip, t) / 4, delta=14, msg=f"at {t}")

    def test_freeze_shows_one_picture(self):
        clip = mapped((0, 2.0, "hold"), (2, 3.0), duration=2.0)
        reds = self.reds(clip, [0.2, 0.9, 1.7])
        self.assertEqual(len(set(reds)), 1)
        self.assertAlmostEqual(reds[0], 255 * 2.0 / 4, delta=14)


if __name__ == "__main__":
    unittest.main()


class PanelTests(unittest.TestCase):
    """The Clip tab, driven through the real interface (offscreen)."""

    def test_enable_reverse_freeze_and_off(self):
        from cceditz import storage
        from cceditz.model import Asset
        from cceditz.ui.editor import EditorWindow
        from cceditz.ui.theme import apply_theme

        apply_theme(app)
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            os.environ["APPDATA"] = folder
            editor = EditorWindow(storage.create_project("Remap"))
            editor.show()
            s = editor.session
            asset = Asset(id="v", kind="video", name="v.mp4", path="v.mp4", duration=10.0, width=320, height=180)
            s.project.assets.append(asset)
            clip = Clip("media", 0.0, 4.0, asset_id="v")
            s.project.tracks[0].clips.append(clip)
            s.commit()
            s.select(clip.id)
            app.processEvents()
            panel = editor.right_tabs.widget(0)
            self.assertTrue(panel.speed_section.isVisibleTo(panel))
            self.assertFalse(panel.rows["time_map"].isVisibleTo(panel))

            panel._remap_toggle()
            app.processEvents()
            self.assertTrue(remap.has_map(clip))
            self.assertFalse(panel.speed_section.isVisibleTo(panel))
            self.assertTrue(panel.rows["time_map"].isVisibleTo(panel))
            self.assertEqual(panel.remap_button.text(), "Turn time remapping off")

            panel._remap_chip("Reverse")
            self.assertFalse(remap.is_forward(clip))
            self.assertAlmostEqual(remap.source_time(clip, 0.0), 4.0)

            s.player.seek(1.0)
            panel._remap_chip("Freeze frame")
            self.assertTrue(any(k.ease == "hold" for k in clip.transform.time_map.keys))

            panel.rows["time_map"].spin.setValue(9.5)  # sets a key at the playhead
            app.processEvents()
            self.assertAlmostEqual(remap.source_time(clip, 1.0), 9.5, places=2)
            panel.rows["time_map"].spin.setValue(50.0)  # (a key cannot point past the end of the file)
            self.assertLessEqual(max(k.value for k in clip.transform.time_map.keys), 10.0)

            s.undo()
            s.redo()
            clip = s.project.find_clip(clip.id)  # (undo and redo bring back copies of the clips)
            self.assertTrue(remap.has_map(clip))
            panel._remap_toggle()  # off again
            self.assertTrue(remap.is_plain(clip))
            self.assertTrue(panel.speed_section.isVisibleTo(panel))
            editor.close()
