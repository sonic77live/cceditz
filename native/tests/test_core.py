import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from cceditz import animation as an
from cceditz import edit_ops as ops
from cceditz import ffmpeg
from cceditz.frames import snap_to_frame, timecode
from cceditz.history import History
from cceditz.model import Clip, Key, Project, Prop


def project_with(*clips_by_lane):
    p = Project(name="t")
    for lane, clips in enumerate(clips_by_lane):
        p.tracks[lane].clips.extend(clips)
    return p


class ModelTests(unittest.TestCase):
    def test_json_round_trip(self):
        p = Project(name="x")
        c = Clip(type="solid", start=1, duration=2)
        c.transform.opacity = Prop(100, [Key(0, 100), Key(1, 0, "ease")])
        p.tracks[0].clips.append(c)
        again = Project.from_dict(json.loads(json.dumps(p.to_dict())))
        self.assertEqual(again.to_dict(), p.to_dict())
        self.assertEqual(again.tracks[0].clips[0].transform.opacity.keys[1].ease, "ease")

    def test_fixed_lanes_and_layer_order(self):
        a, b = Clip("solid", 0, 1), Clip("solid", 0, 1)
        p = project_with([a], [b])
        self.assertEqual(len(p.tracks), 5)
        self.assertEqual(p.layers_bottom_up()[-1], a)  # top lane is drawn last = on top


class FrameTests(unittest.TestCase):
    def test_snap_and_timecode(self):
        self.assertAlmostEqual(snap_to_frame(2.337, 30), 70 / 30)
        self.assertEqual(timecode(2.0 + 13 / 30, 30), "0:02:13")


class AnimationTests(unittest.TestCase):
    def test_interpolation_and_easing(self):
        prop = Prop(0, [Key(0, 100), Key(2, 0)])
        self.assertAlmostEqual(an.value_at(prop, 1), 50)
        prop.keys[0].ease = "ease"
        self.assertAlmostEqual(an.value_at(prop, 0.5), 100 - 100 * (0.25 * 0.25 * (3 - 2 * 0.25)))
        prop.keys[0].ease = "hold"
        self.assertEqual(an.value_at(prop, 1.5), 100)

    def test_set_value_creates_keys_only_when_animated(self):
        prop = Prop(5)
        an.set_value(prop, 1, 7)
        self.assertEqual((prop.value, prop.keys), (7, []))
        an.toggle_animated(prop, 0)
        an.set_value(prop, 1, 9)
        self.assertEqual([(k.time, k.value) for k in prop.keys], [(0, 7), (1, 9)])

    def test_remove_all_keys_keeps_value_at_playhead(self):
        c = Clip("solid", 0, 4)
        c.transform.opacity = Prop(100, [Key(0, 100), Key(2, 0)])
        an.remove_keys(c.transform, {k.id for k in c.transform.opacity.keys}, 1.0)
        self.assertEqual(c.transform.opacity.keys, [])
        self.assertAlmostEqual(c.transform.opacity.value, 50)

    def test_split_keeps_value_continuous(self):
        p = project_with([Clip("solid", 0, 4)])
        clip = p.tracks[0].clips[0]
        clip.transform.opacity = Prop(100, [Key(0, 100), Key(2, 0)])
        self.assertTrue(ops.split(p, 1.0, clip.id))
        left, right = sorted(p.tracks[0].clips, key=lambda c: c.start)
        self.assertAlmostEqual(an.value_at(left.transform.opacity, left.duration), 50)
        self.assertAlmostEqual(an.value_at(right.transform.opacity, 0), 50)
        self.assertAlmostEqual(an.value_at(right.transform.opacity, 1.0), 0)
        self.assertTrue({k.id for k in left.transform.opacity.keys}.isdisjoint({k.id for k in right.transform.opacity.keys}))


class EditOpsTests(unittest.TestCase):
    def test_fit_finds_nearest_free_gap(self):
        p = project_with([Clip("solid", 1, 2), Clip("solid", 5, 2)])
        self.assertEqual(ops.fit(p, 0, 1.5, 1), 0)      # nearest gap that holds it is before the first clip
        self.assertEqual(ops.fit(p, 0, 3.0, 2), 3.0)    # fits exactly between the clips
        self.assertEqual(ops.fit(p, 0, 3.0, 3), 7)      # too long for the gap: goes after the last clip

    def test_neighbours_and_snapping(self):
        a, b, c = Clip("solid", 0, 2), Clip("solid", 3, 2), Clip("solid", 6, 1)
        p = project_with([a, b, c])
        self.assertEqual(ops.neighbours(p, b), (2, 6))
        self.assertEqual(ops.nearest(p, 2.05, 10, 0.1, b.id), 2)
        self.assertIsNone(ops.nearest(p, 2.5, 10, 0.1, b.id))
        self.assertEqual(ops.touching(p, 2, 1, 10, b.id), 2)

    def test_add_solid_goes_to_top_free_lane(self):
        p = project_with([Clip("solid", 0, 10)])
        solid = ops.add_solid(p, 1.0)
        self.assertEqual(p.lane_of(solid.id), 1)


class HistoryTests(unittest.TestCase):
    def test_undo_redo_and_merge(self):
        p = Project(name="h")
        h = History(p)
        p.tracks[0].clips.append(Clip("solid", 0, 1))
        h.record(p)
        clip = p.tracks[0].clips[0]
        for v in (80, 60, 40):  # typing: one undo step
            clip.transform.opacity.value = v
            h.record(p, merge_key="opacity")
        self.assertEqual(h.undo().tracks[0].clips[0].transform.opacity.value, 100)
        self.assertEqual(len(h.undo().tracks[0].clips), 0)
        self.assertIsNone(h.undo())
        self.assertEqual(len(h.redo().tracks[0].clips), 1)
        self.assertEqual(h.redo().tracks[0].clips[0].transform.opacity.value, 40)
        self.assertIsNone(h.redo())


@unittest.skipUnless(ffmpeg.ffmpeg_available(), "ffmpeg is not installed")
class FFmpegTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls.video = str(Path(cls.dir.name) / "t.mp4")
        subprocess.run(
            [ffmpeg.find_tool("ffmpeg"), "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=30:duration=2",
             "-f", "lavfi", "-i", "sine=frequency=440:duration=2", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", cls.video],
            check=True)

    @classmethod
    def tearDownClass(cls):
        cls.dir.cleanup()

    def test_probe(self):
        a = ffmpeg.probe(self.video)
        self.assertEqual((a.kind, a.width, a.height, a.has_audio), ("video", 640, 360, True))
        self.assertAlmostEqual(a.duration, 2.0, delta=0.1)

    def test_frame_reader_gives_frames_at_project_rate(self):
        reader = ffmpeg.FrameReader(self.video, 0.5, 30, 320, 180)
        frames = 0
        while True:
            frame, done = reader.next_frame(block=True)
            if done:
                break
            if frame:
                frames += 1
                self.assertEqual(len(frame), 320 * 180 * 4)
        reader.stop()
        self.assertAlmostEqual(frames, 45, delta=2)  # 1.5 s left at 30 fps

    def test_grab_frame_differs_over_time(self):
        a = ffmpeg.grab_frame(self.video, 0.1, 160, 90)
        b = ffmpeg.grab_frame(self.video, 1.5, 160, 90)
        self.assertEqual(len(a), 160 * 90 * 4)
        self.assertNotEqual(a, b)

    def test_audio_reader(self):
        reader = ffmpeg.AudioReader(self.video, 0.0)
        data = b""
        for _ in range(200):
            data += reader.read(4096)
            if reader.finished:
                break
            import time
            time.sleep(0.02)
        reader.stop()
        self.assertGreater(len(data), 44100 * 4 * 1.5)  # about 2 s of stereo 16 bit audio


if __name__ == "__main__":
    unittest.main()
