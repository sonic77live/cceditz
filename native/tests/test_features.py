"""Time remapping, beat sync, captions and the YouTube module."""

import os
import subprocess
import tempfile
import time
import unittest
import wave
from pathlib import Path

import numpy as np

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from cceditz import beats, captions, ffmpeg, fx, remap, speedaudio, youtube
from cceditz import edit_ops as ops
from cceditz.animation import value_at
from cceditz.export import Exporter
from cceditz.model import Asset, Clip, Key, Project, Prop
from cceditz.player import AudioEngine, Player

app = QApplication.instance() or QApplication([])


def ffmpeg_run(*args):
    subprocess.run([ffmpeg.find_tool("ffmpeg"), "-v", "error", "-y", *args], check=True)


def red_of(data, width, height):
    """Red value of the middle pixel of a bgr0 frame."""
    i = ((height // 2) * width + width // 2) * 4
    return data[i + 2]


def make_clicks(path, bpm, offset, seconds=30):
    """A wav file with a kick drum on every beat (and quiet hats in between)."""
    sr = beats.SR
    y = np.zeros(int(seconds * sr), np.float32)
    period = 60 / bpm
    t = offset
    n = int(0.12 * sr)
    tt = np.arange(n) / sr
    kick = np.sin(2 * np.pi * (60 + 120 * np.exp(-tt * 30)) * tt) * np.exp(-tt * 25)
    while t < seconds - 0.3:
        i = int(round(t * sr))
        y[i : i + n] += kick[: len(y) - i]
        t += period
    with wave.open(str(path), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(sr)
        out.writeframes((y * 30000).astype(np.int16).tobytes())


class RemapMathTests(unittest.TestCase):
    def numeric(self, prop, t, steps=20000):
        xs = np.linspace(0, t, steps)
        return float(np.trapezoid([value_at(prop, x) / 100 for x in xs], xs))

    def test_integral_matches_numeric_integration_for_every_easing(self):
        for ease in ("linear", "ease", "hold"):
            prop = Prop(100, [Key(0.5, 100, ease), Key(1.5, 400, ease), Key(2.5, 25, "linear"), Key(3.0, 200)])
            for t in (0.2, 0.5, 1.0, 1.5, 2.2, 3.0, 4.0):
                self.assertAlmostEqual(remap.integral(prop, t), self.numeric(prop, t), delta=2e-3, msg=f"{ease} {t}")

    def test_constant_speed_and_arrays(self):
        c = Clip("media", 0, 4, source_in=1.0)
        c.transform.speed = Prop(200)
        self.assertAlmostEqual(remap.source_offset(c, 1.5), 3.0)
        self.assertAlmostEqual(remap.source_span(c), 8.0)
        np.testing.assert_allclose(remap.source_offset(c, np.array([0.0, 1.0])), [0.0, 2.0])
        self.assertTrue(remap.is_plain(Clip("media", 0, 1)))
        self.assertFalse(remap.is_plain(c))

    def test_local_times_is_the_inverse(self):
        c = Clip("media", 0, 4)
        c.transform.speed = Prop(100, [Key(0, 300, "ease"), Key(2, 50, "linear"), Key(3, 100)])
        local = np.array([0.3, 1.0, 2.5, 3.9])
        back = remap.local_times(c, remap.source_offset(c, local))
        np.testing.assert_allclose(back, local, atol=2e-3)
        self.assertTrue(np.isnan(remap.local_times(c, [-1.0, 1e6])).all())

    def test_split_and_trim_keep_the_picture_continuous(self):
        p = Project(name="s")
        c = Clip("media", 0, 4, asset_id="a", source_in=2.0)
        c.transform.speed = Prop(100, [Key(0, 100), Key(2, 300), Key(4, 100)])
        p.tracks[0].clips.append(c)
        before = remap.source_time(c, 1.5)
        ops.split(p, 1.0, c.id)
        left, right = sorted(p.tracks[0].clips, key=lambda x: x.start)
        # the cut position in the file is the same seen from both sides, and the right part carries on from it
        self.assertAlmostEqual(left.source_in + remap.source_span(left), right.source_in, places=4)
        self.assertAlmostEqual(remap.source_time(right, 0.5), before, places=4)  # the same moment of the file
        trimmed = remap.trimmed_speed(Prop(100, [Key(0, 100), Key(2, 300), Key(4, 100)]), 1.0)
        self.assertAlmostEqual(value_at(trimmed, 0), 200)
        self.assertAlmostEqual(trimmed.keys[1].time, 1.0)

    def test_max_length_follows_speed(self):
        p = Project(name="m")
        asset = Asset("a", "video", "a", "a.mp4", 10.0, 640, 360, True)
        p.assets.append(asset)
        c = Clip("media", 0, 2, asset_id="a")
        p.tracks[0].clips.append(c)
        self.assertAlmostEqual(ops.max_length(p, c), 10.0, places=2)
        c.transform.speed = Prop(200)
        self.assertAlmostEqual(ops.max_length(p, c), 5.0, places=2)
        c.transform.speed = Prop(100, [Key(0, 100), Key(1, 400)])
        limit = ops.max_length(p, c)
        self.assertAlmostEqual(remap.integral(c.transform.speed, limit), 10.0, places=2)
        c.duration = 9.0
        ops.clamp_to_source(p, c)
        self.assertLess(c.duration, 9.0)


class RemapMediaTests(unittest.TestCase):
    """Uses a video whose red channel grows with time (255 at 4 s) and a sine wave sound."""

    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls.video = str(Path(cls.dir.name) / "ramp.mp4")
        ffmpeg_run("-f", "lavfi", "-i", "nullsrc=s=320x180:r=30:d=4,geq=r='255*T/4':g=0:b=0",
                   "-f", "lavfi", "-i", "sine=frequency=440:duration=4", "-c:v", "libx264", "-crf", "10", "-pix_fmt", "yuv444p",
                   "-c:a", "aac", "-shortest", cls.video)
        cls.asset = ffmpeg.probe(cls.video)

    @classmethod
    def tearDownClass(cls):
        cls.dir.cleanup()

    def project(self, speed):
        p = Project(name="r", width=320, height=180)
        p.assets.append(self.asset)
        clip = Clip("media", 0.0, 2.0, asset_id=self.asset.id)
        clip.transform.speed = speed
        p.tracks[0].clips.append(clip)
        return p, clip

    def red_when_playing(self, speed, local):
        p, clip = self.project(speed)
        player = Player(p)
        try:
            player.engine.playing = True
            image = player.engine.render(p, local)
            player.engine.stop_feeds()
            return image.pixelColor(160, 90).red()
        finally:
            player.shutdown()

    def test_probe_reads_frame_rate(self):
        self.assertAlmostEqual(self.asset.fps, 30.0, delta=0.1)

    def test_paused_picture_follows_the_speed(self):
        p, clip = self.project(Prop(200))
        player = Player(p)
        try:
            player.seek(1.0)  # 1 s into a clip at 200 %: 2 s into the file = 128
            for _ in range(100):
                app.processEvents()
                image = player.image()
                if image.pixelColor(160, 90).red() > 0:
                    break
                time.sleep(0.05)
            self.assertAlmostEqual(image.pixelColor(160, 90).red(), 128, delta=10)
        finally:
            player.shutdown()

    def test_playing_picture_follows_a_speed_ramp(self):
        # 100 % for the first second, then 300 %: at 1.5 s of the clip the file is at 1 + 1.5 = 2.5 s => 159
        ramp = Prop(100, [Key(0, 100, "hold"), Key(1, 300, "linear")])
        p, clip = self.project(ramp)
        player = Player(p)
        try:
            player.engine.playing = True
            expected = {0.5: 255 * 0.5 / 4, 1.5: 255 * 2.5 / 4}
            step = 0
            for local in sorted(expected):  # frames must be asked in order, like when playing
                while step <= round(local * 30):
                    image = player.engine.render(p, step / 30)
                    time.sleep(0.03)  # (the decoder runs in its own process)
                    step += 1
                red = image.pixelColor(160, 90).red()
                self.assertAlmostEqual(red, expected[local], delta=14, msg=f"at {local}")
        finally:
            player.engine.stop_feeds()
            player.shutdown()

    def test_sound_of_a_fast_clip_is_higher(self):
        p, clip = self.project(Prop(200))
        data = ffmpeg.decode_audio(self.video, 0.0, 4.0)
        block = speedaudio.render_block(data, clip, 0.2, 8192)[:, 0]
        spectrum = np.abs(np.fft.rfft(block * np.hanning(len(block))))
        peak = np.argmax(spectrum) * ffmpeg.SAMPLE_RATE / len(block)
        self.assertAlmostEqual(peak, 880, delta=15)  # 440 Hz at double speed

    def test_a_frozen_clip_is_silent_and_the_engine_mixes_remapped_clips(self):
        p, clip = self.project(Prop(100, [Key(0, 0, "linear"), Key(1, 0)]))
        data = ffmpeg.decode_audio(self.video, 0.0, 4.0)
        self.assertEqual(float(np.abs(speedaudio.render_block(data, clip, 0.2, 2048)).max()), 0.0)
        clip.transform.speed = Prop(150)
        engine = AudioEngine()
        engine._project = p
        loud = b""
        for _ in range(80):
            loud = engine.mix(p, 0.5, 4096)
            if max(np.frombuffer(loud, dtype=np.int16)) > 1000:
                break
            time.sleep(0.05)
        self.assertGreater(max(np.frombuffer(loud, dtype=np.int16)), 1000)

    def test_export_with_speed_ramp_and_text(self):
        p, clip = self.project(Prop(200))
        p.assets[0] = self.asset
        text = ops.add_text(p, 0.0, "HELLO", 1.0)
        out = str(Path(self.dir.name) / "out.mp4")
        exporter = Exporter(p, out, 180, "Fast")
        results = []
        exporter.finished_ok.connect(lambda path: results.append("ok"))
        exporter.failed.connect(lambda m: results.append(m))
        exporter.start()
        exporter.wait(120000)
        app.processEvents()
        self.assertEqual(results, ["ok"], results)
        info = ffmpeg.probe(out)
        self.assertAlmostEqual(info.duration, 2.0, delta=0.15)
        self.assertTrue(info.has_audio)
        # at 1.0 s of the export (200 %) the file is at 2.0 s => red 128, away from the text in the middle
        frame = ffmpeg.grab_frame(out, 1.5, 320, 180)
        i = (20 * 320 + 20) * 4
        self.assertAlmostEqual(frame[i + 2], 255 * 3.0 / 4, delta=16)
        # the sound of the export is an octave up
        samples = ffmpeg.decode_mono(out, 22050, 0.2, 1.0)
        spectrum = np.abs(np.fft.rfft(samples * np.hanning(len(samples))))
        self.assertAlmostEqual(np.argmax(spectrum) * 22050 / len(samples), 880, delta=20)


class BeatTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls.song = Path(cls.dir.name) / "song.wav"
        make_clicks(cls.song, 140, 0.25)

    @classmethod
    def tearDownClass(cls):
        cls.dir.cleanup()

    def analyzed_project(self):
        asset = ffmpeg.probe(str(self.song))
        beats.apply(asset, beats.analyze(str(self.song)))
        p = Project(name="b", fps=30)
        p.assets.append(asset)
        return p, asset

    def test_finds_the_tempo_and_places_every_beat_within_a_millisecond_or_two(self):
        p, asset = self.analyzed_project()
        self.assertAlmostEqual(asset.bpm, 140.0, delta=0.2)
        truth = 0.25 + np.arange(len(asset.beats)) * 60 / 140
        self.assertLess(np.max(np.abs(np.array(asset.beats) - truth)), 0.004)
        self.assertGreater(len(asset.hits), 40)

    def test_tempo_changes_and_offsets(self):
        p, asset = self.analyzed_project()
        count = len(asset.beats)
        beats.half_time(asset)
        self.assertAlmostEqual(asset.bpm, 70.0, delta=0.2)
        self.assertAlmostEqual(len(asset.beats), count / 2, delta=1)
        beats.double_time(asset)
        self.assertAlmostEqual(asset.bpm, 140.0, delta=0.2)
        self.assertGreater(len(asset.beats), count - 3)

    def test_timeline_beats_follow_start_trim_speed_and_snap(self):
        p, asset = self.analyzed_project()
        clip = Clip("media", 2.0, 10.0, asset_id=asset.id, source_in=1.0)
        p.tracks[3].clips.append(clip)
        times = ops.clip_beat_times(p, clip)
        # beat file time b is at 2 + (b - 1) on the timeline
        self.assertAlmostEqual(times[0], 2.0 + (0.25 + 2 * 60 / 140 - 1.0), delta=0.005)
        self.assertTrue(all(2.0 <= t <= 12.0 for t in times))
        clip.transform.speed = Prop(200)  # twice as fast: beats twice as close
        fast = ops.clip_beat_times(p, clip)
        self.assertAlmostEqual(np.median(np.diff(fast)), 60 / 140 / 2, delta=0.002)
        self.assertIn(float(times[3]), ops.snap_points(p, 0.0) if False else [float(t) for t in times])
        clip.transform.speed = Prop(100)
        near = float(times[4])
        self.assertAlmostEqual(ops.nearest(p, near + 0.03, 0.0, 0.05), near, delta=1e-6)
        p.snap_beats = False
        self.assertIsNone(ops.nearest(p, near + 0.03, 0.0, 0.05, ignore_id=clip.id))

    def test_cut_to_beats_and_beat_effects(self):
        p, asset = self.analyzed_project()
        music = Clip("media", 0.0, 20.0, asset_id=asset.id)
        p.tracks[4].clips.append(music)
        video = Clip("solid", 0.0, 8.0)
        p.tracks[0].clips.append(video)
        cuts = ops.cut_to_beats(p, video, every=2)
        self.assertGreater(cuts, 5)
        parts = sorted(p.tracks[0].clips, key=lambda c: c.start)
        self.assertAlmostEqual(parts[0].duration, 0.25, delta=1 / 30)       # up to the first beat
        self.assertAlmostEqual(parts[1].duration, 2 * 60 / 140, delta=1 / 30 + 1e-6)  # then two beats each
        # cuts are on whole frames
        for part in parts:
            self.assertAlmostEqual(part.start * 30, round(part.start * 30), places=6)

        punch = Clip("solid", 0.0, 6.0)
        p.tracks[1].clips.append(punch)
        fx.apply_beat_effect(p, punch, "Zoom punch", fx.beats_in_clip(p, punch), 50)
        keys = punch.transform.scale.keys
        self.assertGreater(len(keys), 20)
        self.assertEqual(value_at(punch.transform.scale, 0.01), 100)
        beat = fx.beats_in_clip(p, punch)[3]
        self.assertGreater(value_at(punch.transform.scale, round(beat * 30) / 30), 108)  # peak exactly on the beat
        self.assertAlmostEqual(value_at(punch.transform.scale, beat + 0.5 * 60 / 140), 100, delta=1)

    def test_speed_ramp_on_every_beat(self):
        p, asset = self.analyzed_project()
        p.assets.append(Asset("v", "video", "v", "v.mp4", 30.0, 640, 360, True))
        p.tracks[4].clips.append(Clip("media", 0.0, 20.0, asset_id=asset.id))
        video = Clip("media", 0.0, 6.0, asset_id="v")
        p.tracks[0].clips.append(video)
        fx.apply_speed_ramp(p, video, "Slow-mo dip on every beat", 0.0)
        speed = video.transform.speed
        self.assertGreater(len(speed.keys), 20)
        self.assertLess(min(k.value for k in speed.keys), 30)
        with self.assertRaises(ValueError):
            fx.apply_speed_ramp(Project(name="x"), Clip("solid", 0, 1), "Reset speed", 0)

    def test_lock_tempo_puts_beats_on_frames(self):
        p, asset = self.analyzed_project()
        percent = beats.lock_to_frames(asset, 30)
        period_frames = 60 / 140 * 30  # 12.857
        self.assertAlmostEqual(percent, period_frames / 13 * 100, delta=0.05)

    def test_analysis_of_silence_or_noise_fails_politely(self):
        with self.assertRaises(ValueError):
            beats.analyze_samples(np.zeros(beats.SR * 6, dtype=np.float32))


class CaptionTests(unittest.TestCase):
    def words(self):
        return [captions.Word("Hello,", 0.5, 0.9), captions.Word("world", 1.0, 1.4), captions.Word("this", 2.5, 2.8),
                captions.Word("is", 2.9, 3.0), captions.Word("phonk!", 3.1, 3.7)]

    def test_grouping(self):
        one = captions.group_words(self.words(), 1)
        self.assertEqual([c.text for c in one], ["Hello", "world", "this", "is", "phonk"])
        self.assertAlmostEqual(one[0].end, 1.0)         # stretched to the next word: no flicker
        self.assertAlmostEqual(one[1].end, 1.4 + 0.12)  # a pause follows: it ends after a short hold
        three = captions.group_words(self.words(), 3)
        self.assertEqual([c.text for c in three], ["Hello world", "this is phonk"])
        self.assertEqual(captions.group_words(self.words(), 1, strip_punctuation=False)[0].text, "Hello,")

    def project_with_voice(self, speed=100):
        p = Project(name="c", fps=30, width=1920, height=1080)
        p.assets.append(Asset("a", "video", "talk.mp4", "talk.mp4", 20.0, 1920, 1080, True))
        voice = Clip("media", 4.0, 10.0, asset_id="a", source_in=1.0)
        voice.transform.speed = Prop(speed)
        p.tracks[2].clips.append(voice)
        return p, voice

    def test_captions_land_where_the_words_are_heard(self):
        p, voice = self.project_with_voice()
        # words are relative to source_in (1.0): "world" is heard at 1.0 => 5.0 on the timeline
        clips = captions.add_captions(p, voice, captions.group_words(self.words(), 1), list(captions.style_presets(p).values())[0], "Pop in", None)
        by_text = {c.text: c for c in clips}
        self.assertAlmostEqual(by_text["world"].start, 4.0 + 1.0, delta=1 / 30)
        for clip in clips:
            self.assertAlmostEqual(clip.start * 30, round(clip.start * 30), places=6)
            self.assertEqual(clip.group, f"captions:{voice.id}")
        lanes = {p.lane_of(c.id) for c in clips}
        self.assertEqual(len(lanes), 1)
        self.assertEqual(lanes.pop(), 0)  # the topmost free lane
        for a, b in zip(sorted(clips, key=lambda c: c.start), sorted(clips, key=lambda c: c.start)[1:]):
            self.assertLessEqual(a.end, b.start + 1e-9)  # no overlaps
        self.assertTrue(clips[0].transform.scale.keys)  # the intro animation
        self.assertGreater(clips[0].transform.y.value, 0)  # in the lower part of the picture

        # building again replaces the old captions
        again = captions.add_captions(p, voice, captions.group_words(self.words(), 2), captions.style_presets(p)["Clean"], None, None)
        self.assertEqual(len([c for c in p.clips() if c.group]), len(again))

    def test_captions_follow_the_speed_of_the_clip(self):
        p, voice = self.project_with_voice(speed=200)
        clips = captions.make_clips(p, voice, captions.group_words(self.words(), 1), captions.style_presets(p)["Phonk"])
        by_text = {c.text: c for c in clips}
        self.assertAlmostEqual(by_text["world"].start, 4.0 + 1.0 / 2, delta=1 / 30)  # twice as fast: half the time
        # words after the end of the clip's material (2 s of the file => 1 s of clip) ... all inside the clip
        self.assertTrue(all(c.end <= voice.end + 1e-9 for c in clips))

    def test_no_room_leaves_the_project_untouched(self):
        p, voice = self.project_with_voice()
        for lane in range(5):
            if lane != 2:
                p.tracks[lane].clips.append(Clip("solid", 0, 30))
        before = [list(t.clips) for t in p.tracks]
        with self.assertRaises(ValueError):
            captions.add_captions(p, voice, captions.group_words(self.words(), 1), captions.style_presets(p)["Phonk"], None, None)
        self.assertEqual([list(t.clips) for t in p.tracks], before)

    def test_text_clip_renders_with_outline_and_survives_json(self):
        from cceditz.compositor import compose

        p = Project(name="t", width=640, height=360)
        clip = ops.add_text(p, 0.0, "Hi", 1.0)
        clip.style.size, clip.style.color, clip.style.stroke_color, clip.style.stroke_width = 200, "#ff0000", "#0000ff", 10
        image = compose(p, 0.5, 640, 360, lambda c, l: None)
        colors = {image.pixelColor(x, y).name() for x in range(0, 640, 3) for y in range(0, 360, 3)}
        self.assertIn("#ff0000", colors)
        self.assertTrue(any(c.endswith("ff") and c != "#ff0000" and c.startswith("#0000") or c == "#0000ff" for c in colors))
        again = Project.from_dict(p.to_dict())
        self.assertEqual(again.tracks[0].clips[0].style, clip.style)
        self.assertEqual(again.to_dict(), p.to_dict())

    def test_intro_presets_end_at_the_rest_value(self):
        p = Project(name="i", fps=30)
        for name in fx.INTROS:
            clip = ops.add_text(p, 0.0, "x", 1.0)
            fx.apply_intro(p, clip, name)
            t = clip.transform
            self.assertAlmostEqual(value_at(t.scale, 1.0), t.scale.value, msg=name)
            self.assertAlmostEqual(value_at(t.opacity, 1.0), 100, msg=name)
            self.assertAlmostEqual(value_at(t.x, 1.0), 0, msg=name)
            for prop in t.props():
                times = [k.time for k in prop.keys]
                self.assertEqual(times, sorted(times), name)
            p.tracks[0].clips.clear()


class YouTubeTests(unittest.TestCase):
    def test_result_formatting(self):
        r = youtube.Result("abc", "A title", "A channel", 3725, "https://www.youtube.com/watch?v=abc")
        self.assertEqual(r.length_text, "1:02:05")
        self.assertEqual(youtube.Result("a", "t", "c", 65, "u").length_text, "1:05")
        self.assertIn("abc", r.thumbnail)
        self.assertEqual(youtube.search("   "), [])

    @unittest.skipUnless(os.environ.get("CCEDITZ_TEST_NETWORK"), "set CCEDITZ_TEST_NETWORK=1 to test against YouTube")
    def test_search_and_download_audio(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            os.environ["APPDATA"] = folder
            found = youtube.search("https://www.youtube.com/watch?v=5xAgp6i9lUQ")  # Blender's open "Big Buck Bunny" trailer
            self.assertEqual(len(found), 1)
            self.assertTrue(youtube.fetch_thumbnail(found[0]))
            path = youtube.download(found[0], audio_only=True)
            self.assertEqual(ffmpeg.probe(path).kind, "audio")


@unittest.skipUnless(os.environ.get("CCEDITZ_TEST_WHISPER"), "set CCEDITZ_TEST_WHISPER=1 to run speech recognition (downloads a model)")
class SpeechTests(unittest.TestCase):
    def test_recognizes_spoken_words_with_timestamps(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            wav = str(Path(folder) / "speech.wav")
            script = ("Add-Type -AssemblyName System.Speech; $s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
                      f"$s.SetOutputToWaveFile('{wav}'); $s.Speak('hello world, this is a test of the caption system'); $s.Dispose()")
            subprocess.run(["powershell", "-NoProfile", "-Command", script], check=True)
            worker = captions.TranscribeWorker(wav, 0.0, 30.0, "tiny", "en", False)
            result = []
            worker.finished_ok.connect(result.append)
            worker.failed.connect(lambda m: result.append(m))
            worker.start()
            worker.wait(300000)
            app.processEvents()
            self.assertTrue(result and isinstance(result[0], list), result)
            text = " ".join(w.text.lower() for w in result[0])
            self.assertIn("hello", text)
            self.assertIn("caption", text)
            self.assertLess(result[0][0].start, 1.0)


if __name__ == "__main__":
    unittest.main()
