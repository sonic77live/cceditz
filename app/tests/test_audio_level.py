"""Keyframed audio level (volume automation): the curve, the live mix and the exported sound."""

import os
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

import numpy as np

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from cceditz import animation as an
from cceditz import ffmpeg, speedaudio
from cceditz.export import Exporter
from cceditz.model import Clip, Key, Project
from cceditz.player import AudioEngine

app = QApplication.instance() or QApplication([])


def rms(samples):
    samples = np.asarray(samples, dtype=np.float64)
    return float(np.sqrt((samples ** 2).mean())) if len(samples) else 0.0


class LevelCurveTests(unittest.TestCase):
    def clip(self):
        return Clip("media", 0.0, 4.0, asset_id="x")

    def test_constant_by_default(self):
        c = self.clip()
        self.assertEqual(speedaudio.level_gain(c, np.arange(10) / 44100.0), 1.0)
        c.transform.gain.value = 50
        self.assertEqual(speedaudio.level_gain(c, np.arange(10) / 44100.0), 0.5)

    def test_keyframes_make_a_ramp(self):
        c = self.clip()
        c.transform.gain.keys = [Key(0.0, 100), Key(2.0, 0)]
        t = np.array([0.0, 0.5, 1.0, 1.5, 2.0, 3.0])
        g = speedaudio.level_gain(c, t)
        np.testing.assert_allclose(g, [1.0, 0.75, 0.5, 0.25, 0.0, 0.0], atol=0.02)

    def test_a_duck_on_a_hit(self):
        c = self.clip()
        c.transform.gain.keys = [Key(0.0, 100), Key(1.0, 100), Key(1.1, 20, "ease_out"), Key(1.6, 20), Key(2.0, 100)]
        t = np.linspace(0, 3, 300)
        g = speedaudio.level_gain(c, t)
        self.assertAlmostEqual(float(g[0]), 1.0, places=2)
        self.assertAlmostEqual(float(g[np.argmin(abs(t - 1.4))]), 0.2, delta=0.02)
        self.assertAlmostEqual(float(g[-1]), 1.0, places=2)

    def test_level_is_never_negative(self):
        c = self.clip()
        an.set_wiggle(c.transform.gain, 400, 3)
        c.transform.gain.value = 10
        g = speedaudio.level_gain(c, np.linspace(0, 2, 500))
        self.assertGreaterEqual(float(g.min()), 0.0)

    def test_sampled_points_follow_the_curve(self):
        prop = Clip("media", 0, 2).transform.gain
        prop.keys = [Key(0.0, 0, "ease"), Key(2.0, 100)]
        points = an.sampled_points(prop, 2.0)
        self.assertGreater(len(points), 6)
        for t, v in points:
            self.assertAlmostEqual(v, an.value_at(prop, t), places=6)

    def test_the_gain_row_is_in_the_clip_properties(self):
        self.assertIn("gain", [p[0] for p in an.PROPS])


class LevelAudioTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls.tone = str(Path(cls.dir.name) / "tone.wav")
        subprocess.run([ffmpeg.find_tool("ffmpeg"), "-v", "error", "-y", "-f", "lavfi", "-i", "sine=frequency=440:duration=4",
                        "-ar", "44100", "-ac", "2", cls.tone], check=True)
        cls.asset = ffmpeg.probe(cls.tone)

    @classmethod
    def tearDownClass(cls):
        cls.dir.cleanup()

    def project(self):
        p = Project(name="a", width=320, height=180, fps=30)
        p.assets.append(self.asset)
        clip = Clip("media", 0.0, 4.0, asset_id=self.asset.id)
        p.tracks[0].clips.append(clip)
        p.tracks[1].clips.append(Clip("solid", 0.0, 4.0, color="#000000"))
        return p, clip

    def test_the_live_mix_follows_the_level(self):
        p, clip = self.project()
        clip.transform.gain.keys = [Key(0.0, 100), Key(1.0, 100), Key(1.01, 10), Key(3.0, 10)]
        engine = AudioEngine()
        engine._readers = {}
        engine.mix(p, 0.0, 1024)
        time.sleep(0.8)
        loud = np.frombuffer(engine.mix(p, 0.2, 8192), dtype=np.int16)
        time.sleep(0.5)
        for reader in list(engine._readers.values()):
            reader.stop()
        engine._readers = {}
        engine.mix(p, 1.5, 1024)
        time.sleep(0.8)
        quiet = np.frombuffer(engine.mix(p, 1.6, 8192), dtype=np.int16)
        for reader in list(engine._readers.values()):
            reader.stop()
        self.assertGreater(rms(loud), 4 * rms(quiet))
        self.assertGreater(rms(quiet), 0)

    def test_the_export_follows_the_level(self):
        p, clip = self.project()
        clip.transform.gain.keys = [Key(0.0, 100), Key(1.0, 100), Key(1.5, 0), Key(4.0, 0)]
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            out = str(Path(folder) / "out.mp4")
            exporter = Exporter(p, out, 180, "Fast", workers=1)
            results = []
            exporter.finished_ok.connect(lambda path: results.append("ok"))
            exporter.failed.connect(lambda m: results.append(m))
            exporter.start()
            exporter.wait(120000)
            app.processEvents()
            self.assertEqual(results, ["ok"], results)
            raw = subprocess.run([ffmpeg.find_tool("ffmpeg"), "-v", "error", "-i", out, "-f", "s16le", "-ac", "1", "-ar", "44100", "-"],
                                 capture_output=True).stdout
            audio = np.frombuffer(raw, dtype=np.int16)
            rate = 44100
            first = rms(audio[int(0.2 * rate):int(0.9 * rate)])
            fading = rms(audio[int(1.2 * rate):int(1.3 * rate)])
            silent = rms(audio[int(2.2 * rate):int(3.8 * rate)])
            self.assertGreater(first, 1000)
            self.assertLess(fading, first * 0.8)
            self.assertGreater(fading, silent)
            self.assertLess(silent, first * 0.02)

    def test_a_constant_level_still_changes_the_export(self):
        p, clip = self.project()
        clip.transform.gain.value = 25
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            out = str(Path(folder) / "out.mp4")
            exporter = Exporter(p, out, 180, "Fast", workers=1)
            exporter.start()
            exporter.wait(120000)
            raw = subprocess.run([ffmpeg.find_tool("ffmpeg"), "-v", "error", "-i", out, "-f", "s16le", "-ac", "1", "-ar", "44100", "-"],
                                 capture_output=True).stdout
            loudness = rms(np.frombuffer(raw, dtype=np.int16)[44100:100000])
            clip.transform.gain.value = 100
            out2 = str(Path(folder) / "out2.mp4")
            exporter = Exporter(p, out2, 180, "Fast", workers=1)
            exporter.start()
            exporter.wait(120000)
            raw2 = subprocess.run([ffmpeg.find_tool("ffmpeg"), "-v", "error", "-i", out2, "-f", "s16le", "-ac", "1", "-ar", "44100", "-"],
                                  capture_output=True).stdout
            full = rms(np.frombuffer(raw2, dtype=np.int16)[44100:100000])
            self.assertAlmostEqual(loudness / full, 0.25, delta=0.04)


if __name__ == "__main__":
    unittest.main()
