import os
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QColor
from PySide6.QtWidgets import QApplication

from cceditz import ffmpeg
from cceditz.animation import value_at
from cceditz.compositor import compose
from cceditz.model import Clip, Key, Project, Prop
from cceditz.player import AudioEngine, Player

app = QApplication.instance() or QApplication([])


def pixel(image, fx, fy):
    return QColor(image.pixel(int(image.width() * fx), int(image.height() * fy)))


class CompositorTests(unittest.TestCase):
    def test_solids_opacity_position_and_layer_order(self):
        p = Project(name="c", width=400, height=200, background="#000000")
        top = Clip("solid", 0, 2, color="#ff0000")
        top.transform.opacity = Prop(100, [Key(0, 100), Key(2, 0)])
        top.transform.scale = Prop(50)  # a half-size red square in the middle
        bottom = Clip("solid", 0, 2, color="#0000ff")
        p.tracks[0].clips.append(top)
        p.tracks[1].clips.append(bottom)

        image = compose(p, 0.0, 400, 200, lambda c, l: None)
        self.assertEqual(pixel(image, 0.5, 0.5).red(), 255)         # top lane is on top
        self.assertEqual(pixel(image, 0.05, 0.05).blue(), 255)      # blue shows around the red square
        half = compose(p, 1.0, 400, 200, lambda c, l: None)
        self.assertAlmostEqual(pixel(half, 0.5, 0.5).red(), 128, delta=2)  # opacity 50%

        top.transform.x = Prop(150)  # 150 px to the right: the square now covers x = 125..325 of 400
        moved = compose(p, 0.0, 400, 200, lambda c, l: None)
        self.assertEqual(pixel(moved, 0.75, 0.5).red(), 255)
        self.assertEqual(pixel(moved, 0.2, 0.5).red(), 0)


class PlaybackTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls.video = str(Path(cls.dir.name) / "t.mp4")
        subprocess.run(
            [ffmpeg.find_tool("ffmpeg"), "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=30:duration=3",
             "-f", "lavfi", "-i", "sine=frequency=440:duration=3", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", cls.video],
            check=True)
        cls.asset = ffmpeg.probe(cls.video)

    @classmethod
    def tearDownClass(cls):
        cls.dir.cleanup()

    def project(self):
        p = Project(name="p", width=640, height=360)
        p.assets.append(self.asset)
        # three touching clips in one lane; the last one starts 1 s into the file
        for start, source in ((0.0, 0.0), (1.0, 0.0), (2.0, 1.0)):
            p.tracks[0].clips.append(Clip("media", start, 1.0, asset_id=self.asset.id, source_in=source))
        return p

    def wait_for(self, condition, seconds=10):
        end = time.time() + seconds
        while time.time() < end:
            app.processEvents()
            if condition():
                return True
            time.sleep(0.01)
        return False

    def test_paused_scrubbing_shows_the_right_picture(self):
        player = Player(self.project())
        player.seek(0.5)
        first = player.image()
        self.assertTrue(self.wait_for(lambda: player.engine.ready_count > 0))
        a = player.image()
        player.seek(2.5)  # the third clip starts 1 s into the file, so this is another picture
        player.image()  # drawing asks for the picture
        self.assertTrue(self.wait_for(lambda: player.engine.ready_count > 1))
        b = player.image()
        self.assertNotEqual(a.constBits().tobytes(), b.constBits().tobytes())
        player.shutdown()

    def test_playing_across_cuts_never_goes_black(self):
        player = Player(self.project())
        player.audio.start = lambda project, t: False  # no sound device needed: use the wall clock
        player.seek(0.4)
        player.image()  # drawing asks for the first picture, which stays on screen until the decoder is ready
        self.assertTrue(self.wait_for(lambda: player.engine.ready_count > 0))
        player.image()  # (the window draws again when the picture has arrived)
        player.play()
        black = frames = 0
        seen_times = []
        end = time.time() + 2.9
        while time.time() < end and player.playing:
            app.processEvents()
            image = player.image()
            if 0.6 <= player.time < 2.95:  # (the very end of the timeline is past the last frame)
                frames += 1
                seen_times.append(player.time)
                if pixel(image, 0.5, 0.5).value() < 5 and pixel(image, 0.1, 0.1).value() < 5 and pixel(image, 0.9, 0.9).value() < 5:
                    black += 1
            time.sleep(0.004)
        player.shutdown()
        self.assertGreater(frames, 30)
        self.assertEqual(black, 0)
        self.assertGreater(max(seen_times), 2.5)  # got past both cuts

    def test_audio_mix_puts_clip_sound_at_the_right_place(self):
        p = Project(name="a")
        p.assets.append(self.asset)
        p.tracks[0].clips.append(Clip("media", 1.0, 1.0, asset_id=self.asset.id, volume=0.5))
        engine = AudioEngine()
        engine._readers = {}
        silent = engine.mix(p, 0.6, 1024)  # shortly before the clip: its decoder starts, but it is silent
        self.assertEqual(max(abs(x) for x in __import__("array").array("h", silent)), 0)
        self.assertIn(p.tracks[0].clips[0].id, engine._readers)
        time.sleep(1.0)  # let the decoder fill its buffer
        loud = engine.mix(p, 1.0, 4096)
        import numpy as np
        peak = int(np.abs(np.frombuffer(loud, dtype=np.int16)).max())
        self.assertGreater(peak, 800)     # there is sound
        self.assertLess(peak, 4000)       # at half volume (the test tone peaks at about 4000)
        for reader in engine._readers.values():
            reader.stop()

    def test_a_late_decoder_does_not_make_the_sound_late(self):
        """Sound that the decoder delivers after its moment is dropped: what follows stays on the beat (as in the export)."""
        import wave

        import numpy as np
        rate = ffmpeg.SAMPLE_RATE
        samples = np.zeros((rate * 3, 2), dtype=np.int16)
        click = round(1.2 * rate)
        samples[click : click + 64] = 20000
        path = str(Path(self.folder.name if hasattr(self, "folder") else tempfile.mkdtemp()) / "click.wav")
        with wave.open(path, "wb") as out:
            out.setnchannels(2)
            out.setsampwidth(2)
            out.setframerate(rate)
            out.writeframes(samples.tobytes())
        asset = ffmpeg.probe(path)
        p = Project(name="late")
        p.assets.append(asset)
        p.tracks[0].clips.append(Clip("media", 0.0, 3.0, asset_id=asset.id))
        engine = AudioEngine()
        self.assertFalse(engine._ready(p, 0.0))  # the decoder has only just been started: playback would wait
        engine.mix(p, 0.0, 1024)                 # (it nevertheless began: nothing has been decoded yet)
        for _ in range(200):
            if engine._ready(p, 0.0):
                break
            time.sleep(0.01)
        self.assertTrue(engine._ready(p, 0.0))
        block = np.frombuffer(engine.mix(p, 1.1, 8192), dtype=np.int16).reshape(-1, 2)
        for reader in engine._readers.values():
            reader.stop()
        self.assertEqual(int(np.argmax(np.abs(block[:, 0]))), click - round(1.1 * rate))  # to the sample


if __name__ == "__main__":
    unittest.main()
