"""Still frames and background removal."""

import os
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtWidgets import QApplication

from cceditz import cutout, edit_ops as ops, ffmpeg, storage, stills
from cceditz.model import Asset, Clip, Project
from cceditz.ui.editor import EditorWindow
from cceditz.ui.theme import apply_theme

app = QApplication.instance() or QApplication([])
apply_theme(app)
NETWORK = os.environ.get("CCEDITZ_TEST_NETWORK") == "1"


def pump(seconds=0.2):
    end = time.time() + seconds
    while time.time() < end:
        app.processEvents()
        time.sleep(0.01)


def wait_for(condition, timeout=30.0):
    end = time.time() + timeout
    while time.time() < end:
        app.processEvents()
        if condition():
            return True
        time.sleep(0.02)
    return False


def person_picture(path: str) -> None:
    """A red body and a skin colored head on a green wall."""
    image = QImage(640, 480, QImage.Format.Format_RGB32)
    image.fill(QColor("#2a8a3a"))
    p = QPainter(image)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setBrush(QColor("#d8382c"))
    p.setPen(QColor("#d8382c"))
    p.drawEllipse(260, 140, 120, 250)
    p.setBrush(QColor("#f2c9a0"))
    p.setPen(QColor("#f2c9a0"))
    p.drawEllipse(290, 70, 60, 70)
    p.end()
    image.save(path)


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        os.environ["APPDATA"] = cls.dir.name
        cls.video = str(Path(cls.dir.name) / "clip.mp4")
        subprocess.run(
            [ffmpeg.find_tool("ffmpeg"), "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=30:duration=4",
             "-c:v", "libx264", "-pix_fmt", "yuv420p", cls.video], check=True)
        cls.picture = str(Path(cls.dir.name) / "person.png")
        person_picture(cls.picture)

    @classmethod
    def tearDownClass(cls):
        cls.dir.cleanup()

    def project_with_video(self):
        p = Project(name="s", width=640, height=360, fps=30)
        asset = ffmpeg.probe(self.video)
        p.assets.append(asset)
        clip = Clip("media", 1.0, 4.0, asset_id=asset.id)
        p.tracks[2].clips.append(clip)
        return p, asset, clip


class StillFrameTests(Base):
    def test_a_still_is_a_full_size_png_asset(self):
        p, video, clip = self.project_with_video()
        still = stills.make_still(p, clip, 2.0)
        self.assertEqual(still.kind, "image")
        self.assertIn(still, p.assets)
        image = QImage(still.path)
        self.assertEqual((image.width(), image.height()), (640, 360))
        self.assertIn("still", still.name)

    def test_the_still_is_the_picture_of_that_moment(self):
        p, video, clip = self.project_with_video()
        early, late = stills.make_still(p, clip, 1.2), stills.make_still(p, clip, 4.5)
        a, b = cutout.to_rgba(QImage(early.path)), cutout.to_rgba(QImage(late.path))
        self.assertGreater(float(np.abs(a.astype(int) - b.astype(int)).mean()), 1.0)  # (the test video changes over time)

    def test_still_on_top_goes_to_the_lane_above_at_the_playhead(self):
        p, video, clip = self.project_with_video()
        placed = stills.still_on_top(p, clip, 2.0)
        self.assertEqual(p.lane_of(placed.id), 1)
        self.assertAlmostEqual(placed.start, 2.0)
        self.assertAlmostEqual(placed.duration, stills.STILL_SECONDS)
        self.assertEqual(p.asset(placed.asset_id).kind, "image")
        self.assertEqual(clip.start, 1.0)  # the video is untouched

    def test_still_on_top_uses_another_lane_when_the_one_above_is_taken(self):
        p, video, clip = self.project_with_video()
        p.tracks[1].clips.append(Clip("solid", 1.5, 3.0))
        placed = stills.still_on_top(p, clip, 2.0)
        self.assertEqual(p.lane_of(placed.id), 0)

    def test_no_room_anywhere_is_reported_and_leaves_nothing_behind(self):
        p, video, clip = self.project_with_video()
        for lane in (0, 1, 3, 4):
            p.tracks[lane].clips.append(Clip("solid", 0.0, 10.0))
        assets = len(p.assets)
        with self.assertRaises(ValueError):
            stills.still_on_top(p, clip, 2.0)
        self.assertEqual(len(p.assets), assets)

    def test_freezing_replaces_the_rest_of_the_clip(self):
        p, video, clip = self.project_with_video()
        frozen = stills.freeze_rest(p, clip, 2.5)
        lane = p.tracks[2].clips
        self.assertEqual(len(lane), 2)
        self.assertAlmostEqual(clip.end, 2.5)                          # the video stops at the playhead
        self.assertAlmostEqual(frozen.start, 2.5)
        self.assertAlmostEqual(frozen.end, 5.0)                        # the still fills what was left
        self.assertEqual(p.asset(frozen.asset_id).kind, "image")
        self.assertAlmostEqual(p.duration(), 5.0)                      # the edit is as long as before

    def test_only_video_clips_can_be_frozen(self):
        p, video, clip = self.project_with_video()
        text = ops.add_text(p, 0.0)
        with self.assertRaises(ValueError):
            stills.make_still(p, text, 0.5)
        with self.assertRaises(ValueError):
            stills.freeze_rest(p, clip, clip.start)  # at the very start there is nothing to freeze
        with self.assertRaises(ValueError):
            stills.make_still(p, clip, 0.2)          # the playhead is not on the clip


class CutoutMathTests(unittest.TestCase):
    def test_grow_and_shrink_move_the_edge(self):
        m = np.zeros((40, 40), dtype=np.float32)
        m[10:30, 10:30] = 1
        self.assertEqual(int(cutout.grow_or_shrink(m, 3).sum()), 26 * 26)
        self.assertEqual(int(cutout.grow_or_shrink(m, -3).sum()), 14 * 14)
        self.assertTrue(np.array_equal(cutout.grow_or_shrink(m, 0), m))

    def test_feather_softens_the_edge_and_keeps_the_amount(self):
        m = np.zeros((60, 60), dtype=np.float32)
        m[20:40, 20:40] = 1
        soft = cutout.feather(m, 3)
        self.assertGreater(float(soft[19, 30]), 0.0)          # the edge now fades out
        self.assertLess(float(soft[20, 30]), 1.0)
        self.assertAlmostEqual(float(soft.sum()), float(m.sum()), delta=2.0)

    def test_refine_cuts_at_the_cutoff(self):
        ramp = np.tile(np.linspace(0, 1, 101, dtype=np.float32), (3, 1))
        out = cutout.refine(ramp, cutoff=0.5, softness=0.1, shift=0, blur=0)
        self.assertEqual(float(out[1, 20]), 0.0)
        self.assertEqual(float(out[1, 80]), 1.0)
        self.assertAlmostEqual(float(out[1, 50]), 0.5, delta=0.05)
        stricter = cutout.refine(ramp, cutoff=0.8, softness=0.1, shift=0, blur=0)
        self.assertLess(float(stricter[1, 70]), float(out[1, 70]))

    def test_alpha_is_applied_without_changing_the_colors(self):
        image = QImage(4, 4, QImage.Format.Format_RGB32)
        image.fill(QColor(200, 100, 50))
        alpha = np.zeros((4, 4), dtype=np.float32)
        alpha[:, 2:] = 1
        out = cutout.to_rgba(cutout.apply_alpha(image, alpha))
        self.assertEqual(list(out[0, 0]), [200, 100, 50, 0])
        self.assertEqual(list(out[0, 3]), [200, 100, 50, 255])


class CutoutTests(Base):
    def project_with_picture(self):
        p = Project(name="c", width=640, height=480, fps=30)
        asset = ffmpeg.probe(self.picture)
        p.assets.append(asset)
        clip = Clip("media", 0.0, 2.0, asset_id=asset.id)
        p.tracks[0].clips.append(clip)
        return p, asset, clip

    def test_color_key_removes_the_wall_and_keeps_the_subject(self):
        p, asset, _ = self.project_with_picture()
        new = cutout.remove_background(p, asset, {"method": "key"})
        out = cutout.to_rgba(QImage(new.path))
        self.assertEqual(int(out[5, 5, 3]), 0)            # wall
        self.assertEqual(int(out[260, 320, 3]), 255)      # body
        self.assertEqual(int(out[100, 320, 3]), 255)      # head
        self.assertEqual((new.origin, new.kind), (asset.id, "image"))
        self.assertEqual(new.matte["method"], "key")

    def test_cutting_out_a_cutout_starts_again_from_the_original(self):
        p, asset, _ = self.project_with_picture()
        first = cutout.remove_background(p, asset, {"method": "key"})
        p.assets.append(first)
        second = cutout.remove_background(p, first, {"method": "key", "feather": 4.0})
        self.assertEqual(second.origin, asset.id)          # not "a cutout of a cutout"
        soft = cutout.to_rgba(QImage(second.path))[..., 3]
        hard = cutout.to_rgba(QImage(first.path))[..., 3]
        self.assertGreater(int(((soft > 0) & (soft < 255)).sum()), int(((hard > 0) & (hard < 255)).sum()))

    def test_ai_path_uses_the_refine_settings(self):
        p, asset, _ = self.project_with_picture()
        # a pretend network: the matte is "1 inside the body, 0.3 around it"
        fake = np.full((480, 640), 0.3, dtype=np.float32)
        fake[140:390, 260:380] = 1.0
        original = cutout.ai_matte
        cutout.ai_matte = lambda image, label, report=None: fake
        try:
            cutout._matte_cache.clear()
            tight = cutout.remove_background(p, asset, {"method": "ai", "cutoff": 0.5, "feather": 0})
            loose = cutout.remove_background(p, asset, {"method": "ai", "cutoff": 0.2, "softness": 0.05, "feather": 0})
        finally:
            cutout.ai_matte = original
            cutout._matte_cache.clear()
        a, b = (cutout.to_rgba(QImage(x.path))[..., 3] for x in (tight, loose))
        self.assertEqual(int(a[5, 5]), 0)
        self.assertEqual(int(b[5, 5]), 255)                # a low cut-off keeps the weak 0.3 background
        self.assertEqual(int(a[260, 320]), 255)

    @unittest.skipUnless(NETWORK, "set CCEDITZ_TEST_NETWORK=1 (downloads a 5 MB model)")
    def test_the_real_network_finds_the_subject(self):
        p, asset, _ = self.project_with_picture()
        new = cutout.remove_background(p, asset, {"method": "ai", "model": "Fast"})
        out = cutout.to_rgba(QImage(new.path))
        self.assertLess(int(out[5, 5, 3]), 40)
        self.assertGreater(int(out[260, 320, 3]), 200)


class CutoutUiTests(Base):
    def make_editor(self):
        editor = EditorWindow(storage.create_project("Cutout UI"))
        editor.show()
        pump(0.3)
        return editor

    def test_the_cutout_section_follows_the_selection(self):
        editor = self.make_editor()
        s = editor.session
        picture = ffmpeg.probe(self.picture)
        video = ffmpeg.probe(self.video)
        s.project.assets += [picture, video]
        image_clip = Clip("media", 0.0, 2.0, asset_id=picture.id)
        video_clip = Clip("media", 3.0, 2.0, asset_id=video.id)
        s.project.tracks[0].clips.append(image_clip)
        s.project.tracks[1].clips.append(video_clip)
        s.commit()
        controls = editor.right_tabs.widget(0)
        s.select(video_clip.id)
        pump(0.1)
        self.assertFalse(controls.cutout.isVisibleTo(controls))   # a video has no cutout (make a still first)
        s.select(image_clip.id)
        pump(0.1)
        self.assertTrue(controls.cutout.isVisibleTo(controls))
        s.select_many([image_clip.id, video_clip.id])
        pump(0.1)
        self.assertFalse(controls.cutout.isVisibleTo(controls))   # only when every selected clip is a picture
        editor.close()

    def test_remove_background_and_restore_from_the_panel(self):
        editor = self.make_editor()
        s = editor.session
        picture = ffmpeg.probe(self.picture)
        s.project.assets.append(picture)
        clip = Clip("media", 0.0, 2.0, asset_id=picture.id)
        s.project.tracks[0].clips.append(clip)
        s.commit()
        s.select(clip.id)
        pump(0.1)
        section = editor.right_tabs.widget(0).cutout
        section.method.setCurrentIndex(section.method.findData("key"))
        section.run()
        self.assertTrue(wait_for(lambda: s.project.find_clip(clip.id).asset_id != picture.id))
        shown = s.project.asset(s.project.find_clip(clip.id).asset_id)
        self.assertEqual(shown.origin, picture.id)
        self.assertIn(picture.id, [a.id for a in s.project.assets])      # the original is still in the media
        self.assertEqual(section.go.text(), "Update cutout")
        # the preview shows the transparent picture over the background
        s.project.background = "#0000ff"
        s.player.seek(0.5)
        s.player.invalidate()
        image = s.player.image()
        corner = QColor(image.pixel(3, 3))
        self.assertGreater(corner.blue(), 200)                          # the wall is gone: the blue background shows
        # changing a setting updates the cut-out (and does not pile up assets)
        wait_for(lambda: not (section._job and section._job.isRunning()))
        section.feather.spin.setValue(6.0)  # (what dragging or typing does)
        self.assertTrue(wait_for(lambda: s.project.asset(s.project.find_clip(clip.id).asset_id).matte.get("feather") == 6.0, 20))
        self.assertEqual(len([a for a in s.project.assets if a.origin]), 1)
        section.restore()
        self.assertEqual(s.project.find_clip(clip.id).asset_id, picture.id)
        self.assertEqual(len([a for a in s.project.assets if a.origin]), 0)
        editor.close()

    def test_still_commands_from_the_timeline(self):
        editor = self.make_editor()
        s, canvas = editor.session, editor.timeline.canvas
        video = ffmpeg.probe(self.video)
        s.project.assets.append(video)
        clip = Clip("media", 0.0, 4.0, asset_id=video.id)
        s.project.tracks[2].clips.append(clip)
        s.commit()
        s.player.seek(1.0)
        canvas.add_still(False)
        new = s.project.find_clip(s.selected_id)
        self.assertEqual(s.project.asset(new.asset_id).kind, "image")
        self.assertEqual(s.project.lane_of(new.id), 1)
        s.undo()
        self.assertEqual(len(s.project.tracks[1].clips), 0)               # one undo removes the still again
        s.player.seek(2.0)
        s.select(clip.id)
        canvas.add_still(True)
        self.assertEqual(len(s.project.tracks[2].clips), 2)
        editor.close()


if __name__ == "__main__":
    unittest.main()
