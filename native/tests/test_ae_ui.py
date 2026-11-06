"""The After-Effects style controls driven through the real interface (offscreen): the viewer handles, Clip tab, FX tab,
timeline shortcuts, and an export that uses parenting, a matte, motion blur and a work area."""

import os
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from cceditz import animation as an
from cceditz import edit_ops as ops
from cceditz import effects, ffmpeg, storage
from cceditz.compositor import compose
from cceditz.export import Exporter
from cceditz.model import Clip, Key, Project
from cceditz.ui import gizmo
from cceditz.ui.editor import EditorWindow
from cceditz.ui.theme import apply_theme

app = QApplication.instance() or QApplication([])
apply_theme(app)
SHOTS = os.environ.get("CCEDITZ_SHOTS")
NO_FRAMES = lambda c, l: None


def shot(widget, name):
    if SHOTS:
        Path(SHOTS).mkdir(parents=True, exist_ok=True)
        widget.grab().save(str(Path(SHOTS) / name))


def pump(seconds=0.2):
    end = time.time() + seconds
    while time.time() < end:
        app.processEvents()
        time.sleep(0.01)


def raw(image):
    return bytes(image.constBits())


class AEUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        os.environ["APPDATA"] = cls.dir.name

    @classmethod
    def tearDownClass(cls):
        cls.dir.cleanup()

    def editor(self):
        editor = EditorWindow(storage.create_project("AE"))
        editor.resize(1500, 920)
        editor.show()
        project = editor.session.project
        project.width, project.height = 640, 360
        pump(0.2)
        return editor

    def add_solid(self, editor, color="#ff2200", scale=30):
        timeline = editor.timeline.canvas
        timeline.add_solid()
        clip = editor.session.selected_clip
        clip.color = color
        clip.transform.scale.value = scale
        editor.session.commit()
        return clip

    # --- the viewer handles ----------------------------------------------------------------------------------------

    def test_viewer_handles_move_scale_rotate(self):
        editor = self.editor()
        s, project = editor.session, editor.session.project
        clip = self.add_solid(editor, scale=40)
        s.player.seek(1.0)
        pump(0.1)
        view = editor.preview.preview
        box, scale = view._box()

        def widget_point(x, y):  # composition pixels -> widget pixels
            return view._to_widget(QPointF(x, y)).toPoint()

        # drag inside the box: moves the layer
        start = widget_point(320, 180)
        QTest.mousePress(view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, start)
        end = widget_point(320 + 100, 180 + 40)
        for step in range(1, 6):
            mid = QPoint(round(start.x() + (end.x() - start.x()) * step / 5), round(start.y() + (end.y() - start.y()) * step / 5))
            QTest.mouseMove(view, mid)
        QTest.mouseRelease(view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, end)
        self.assertAlmostEqual(clip.transform.x.value, 100, delta=3)
        self.assertAlmostEqual(clip.transform.y.value, 40, delta=3)
        s.undo()  # one drag = one undo step
        clip = s.selected_clip
        self.assertAlmostEqual(clip.transform.x.value, 0, delta=0.01)
        s.redo()
        clip = s.selected_clip
        self.assertAlmostEqual(clip.transform.x.value, 100, delta=3)

        # drag a corner outwards: scales around the anchor
        geo = view.geometry()
        corner = geo.corners[2]
        before = clip.transform.scale.value
        start = widget_point(corner.x(), corner.y())
        QTest.mousePress(view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, start)
        target = widget_point(geo.anchor.x() + (corner.x() - geo.anchor.x()) * 2, geo.anchor.y() + (corner.y() - geo.anchor.y()) * 2)
        QTest.mouseMove(view, target)
        QTest.mouseRelease(view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, target)
        self.assertAlmostEqual(clip.transform.scale.value, before * 2, delta=before * 0.08)

        # drag the rotation handle a quarter turn clockwise
        geo = view.geometry()
        handle = geo.rotate_handle(1 / scale)
        start = widget_point(handle.x(), handle.y())
        QTest.mousePress(view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, start)
        radius = ((handle.x() - geo.anchor.x()) ** 2 + (handle.y() - geo.anchor.y()) ** 2) ** 0.5
        target = widget_point(geo.anchor.x() + radius, geo.anchor.y())  # from straight up to the right
        QTest.mouseMove(view, target)
        QTest.mouseRelease(view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, target)
        self.assertAlmostEqual(clip.transform.rotation.value, 90, delta=4)
        shot(editor, "gizmo.png")
        editor.close()

    def test_moving_the_anchor_keeps_the_picture_in_place(self):
        editor = self.editor()
        s, project = editor.session, editor.session.project
        clip = self.add_solid(editor, scale=40)
        clip.transform.rotation.value = 25
        clip.transform.x.value = 30
        s.commit()
        s.player.seek(1.0)
        pump(0.1)
        view = editor.preview.preview
        before = raw(compose(project, 1.0, 640, 360, NO_FRAMES))
        geo = view.geometry()
        pivot = geo.corners[0]  # drag the anchor to the top-left corner of the layer
        start = view._to_widget(geo.anchor).toPoint()
        QTest.mousePress(view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.AltModifier, start)
        target = view._to_widget(pivot).toPoint()
        QTest.mouseMove(view, target)
        QTest.mouseRelease(view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.AltModifier, target)
        self.assertNotEqual((clip.transform.anchor_x.value, clip.transform.anchor_y.value), (0, 0))
        self.assertAlmostEqual(clip.transform.anchor_x.value, -320, delta=4)  # the corner of the full-frame layer
        self.assertAlmostEqual(clip.transform.anchor_y.value, -180, delta=4)
        after = raw(compose(project, 1.0, 640, 360, NO_FRAMES))
        different = sum(1 for a, b in zip(before, after) if abs(a - b) > 40)
        self.assertLess(different, 400, "the picture jumped when the anchor moved")
        # and now scaling happens around that corner: the corner stays put
        corner_before = view.geometry().corners[0]
        clip.transform.scale.value = 80
        corner_after = view.geometry().corners[0]
        self.assertAlmostEqual(corner_before.x(), corner_after.x(), delta=0.5)
        self.assertAlmostEqual(corner_before.y(), corner_after.y(), delta=0.5)
        editor.close()

    def test_click_in_the_picture_selects_the_layer(self):
        editor = self.editor()
        s = editor.session
        a = self.add_solid(editor, "#ff0000", 30)
        a.transform.x.value = -150
        b = self.add_solid(editor, "#00ff00", 30)
        b.transform.x.value = 150
        s.commit()
        s.select(None)
        s.player.seek(1.0)
        pump(0.1)
        view = editor.preview.preview
        click = view._to_widget(QPointF(320 + 150, 180)).toPoint()
        QTest.mousePress(view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, click)
        QTest.mouseRelease(view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, click)
        self.assertEqual(s.selected_id, b.id)
        editor.close()

    def test_handles_follow_the_parent(self):
        editor = self.editor()
        s, project = editor.session, editor.session.project
        child = self.add_solid(editor, scale=20)
        editor.timeline.canvas.add_null()
        null = s.selected_clip
        child.parent = null.id
        null.transform.x.value = 100
        s.select(child.id)
        s.commit()
        s.player.seek(1.0)
        geo = gizmo.Geometry(project, child, 1.0)
        self.assertAlmostEqual(geo.center.x(), 320 + 100, delta=0.5)
        # moving the child in the viewer moves it relative to the parent
        view = editor.preview.preview
        start = view._to_widget(geo.center).toPoint()
        QTest.mousePress(view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, start)
        end = view._to_widget(QPointF(geo.center.x() + 50, geo.center.y())).toPoint()
        QTest.mouseMove(view, end)
        QTest.mouseRelease(view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, end)
        self.assertAlmostEqual(child.transform.x.value, 50, delta=3)
        self.assertAlmostEqual(null.transform.x.value, 100, delta=0.001)
        editor.close()

    def test_animated_property_gets_a_keyframe_when_dragged(self):
        editor = self.editor()
        s = editor.session
        clip = self.add_solid(editor)
        an.toggle_animated(clip.transform.x, 0.0)
        s.commit()
        s.player.seek(clip.start + 1.0)
        pump(0.1)
        view = editor.preview.preview
        start = view._to_widget(QPointF(320, 180)).toPoint()
        QTest.mousePress(view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, start)
        end = view._to_widget(QPointF(420, 180)).toPoint()
        QTest.mouseMove(view, end)
        QTest.mouseRelease(view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, end)
        self.assertEqual(len(clip.transform.x.keys), 2)
        editor.close()

    # --- the Clip tab ---------------------------------------------------------------------------------------------------

    def test_clip_tab_controls(self):
        editor = self.editor()
        s, project = editor.session, editor.session.project
        controls = editor.right_tabs.widget(0)
        child = self.add_solid(editor)
        editor.timeline.canvas.add_null()
        null = s.selected_clip
        s.select(child.id)
        pump(0.1)

        # parent
        index = controls.parent_box.findData(null.id)
        self.assertGreater(index, 0)
        controls.parent_box.setCurrentIndex(index)
        controls._set_parent(controls.parent_box.currentData())
        self.assertEqual(child.parent, null.id)
        # no loops through the interface: the null cannot take the child as its parent
        s.select(null.id)
        pump(0.1)
        self.assertEqual(controls.parent_box.findData(child.id), -1)
        s.select(child.id)

        # anchor rows exist and are keyframable like the others
        controls.rows["anchor_x"].spin.setValue(25)
        self.assertEqual(child.transform.anchor_x.value, 25)

        # wiggle & loop
        controls.expr_prop.setCurrentIndex(controls.expr_prop.findData("rotation"))
        controls._refresh_expressions(child)
        controls.wiggle_amp.spin.setValue(12)
        controls.wiggle_freq.spin.setValue(3)
        controls.loop_box.setCurrentIndex(controls.loop_box.findData("pingpong"))
        controls._set_expression("loop", "pingpong")
        rot = child.transform.rotation
        self.assertEqual((rot.wiggle_amp, rot.wiggle_freq, rot.loop), (12, 3, "pingpong"))
        self.assertNotEqual(rot.seed, 0)
        self.assertTrue(an.has_expression(rot))

        # motion blur, switches, name
        controls.blur_field.spin.setValue(180)
        self.assertEqual(child.motion_blur, 180)
        controls.visible_box.setChecked(False)
        self.assertFalse(child.visible)
        controls.visible_box.setChecked(True)
        controls.solo_box.setChecked(True)
        self.assertTrue(child.solo)
        controls.solo_box.setChecked(False)
        controls.name_edit.setText("Hero")
        controls.name_edit.editingFinished.emit()
        self.assertEqual(child.name, "Hero")

        # track matte
        other = self.add_solid(editor, "#ffffff", 50)
        s.select(child.id)
        pump(0.1)
        controls.matte_box.setCurrentIndex(controls.matte_box.findData("alpha"))
        controls.matte_layer_box.setCurrentIndex(controls.matte_layer_box.findData(other.id))
        controls._set_matte()
        self.assertEqual((child.matte, child.matte_id), ("alpha", other.id))
        # deleting the matte layer lets go of it
        s.select(other.id)
        editor.timeline.canvas.delete_selected()
        self.assertEqual((child.matte, child.matte_id), ("none", ""))
        shot(editor, "clip_tab.png")
        editor.close()

    def test_null_layer_only_shows_parent_controls(self):
        editor = self.editor()
        s = editor.session
        editor.timeline.canvas.add_null()
        controls = editor.right_tabs.widget(0)
        pump(0.1)
        self.assertFalse(controls.layer_section.isVisibleTo(controls))   # no blend / fit for something invisible
        self.assertFalse(controls.blur_row.isVisibleTo(controls))
        self.assertTrue(controls.parent_box.isVisibleTo(controls))
        editor.close()

    # --- the FX tab: animated amounts ---------------------------------------------------------------------------------

    def test_effect_amount_keyframes(self):
        editor = self.editor()
        s = editor.session
        clip = self.add_solid(editor, "#000000", 100)
        clip.effects.append(effects.new_effect("Flash", window="always"))
        s.commit()
        panel = editor.right_tabs.widget(2)
        editor.right_tabs.setCurrentIndex(2)
        s.select(None)
        s.select(clip.id)
        pump(0.1)
        effect = clip.effects[0]
        s.player.seek(clip.start + 0.0)
        panel._toggle_amount_animation()
        self.assertEqual(len(effect.keys), 1)
        s.player.seek(clip.start + 2.0)
        pump(0.1)
        panel.amount.spin.setValue(100)   # changing the amount while animated sets a key at the playhead
        self.assertEqual(len(effect.keys), 2)
        s.player.seek(clip.start + 1.0)
        pump(0.1)
        self.assertAlmostEqual(panel.amount.value(), 80, delta=3)  # (60 -> 100) shows the animated value at the playhead
        panel._jump_amount_key(1)
        self.assertAlmostEqual(s.player.time, clip.start + 2.0, delta=0.05)
        s.undo()
        self.assertEqual(len(s.selected_clip.effects[0].keys), 1)
        editor.close()

    # --- timeline shortcuts -----------------------------------------------------------------------------------------------

    def test_copy_paste_duplicate_and_markers(self):
        editor = self.editor()
        s, project = editor.session, editor.session.project
        canvas = editor.timeline.canvas
        clip = self.add_solid(editor)
        canvas.setFocus()
        QTest.keyClick(canvas, Qt.Key.Key_D, Qt.KeyboardModifier.ControlModifier)
        self.assertEqual(len(project.clips()), 2)
        dup = s.selected_clip
        self.assertNotEqual(dup.id, clip.id)
        self.assertAlmostEqual(dup.start, clip.end, delta=1e-6)
        # copy + paste at the playhead
        s.select(clip.id)
        QTest.keyClick(canvas, Qt.Key.Key_C, Qt.KeyboardModifier.ControlModifier)
        s.player.seek(20.0)
        QTest.keyClick(canvas, Qt.Key.Key_V, Qt.KeyboardModifier.ControlModifier)
        self.assertEqual(len(project.clips()), 3)
        self.assertAlmostEqual(s.selected_clip.start, 20.0, delta=0.05)
        s.undo()
        self.assertEqual(len(project.clips()), 2)

        # markers
        s.player.seek(3.0)
        QTest.keyClick(canvas, Qt.Key.Key_M)
        self.assertEqual(len(project.markers), 1)
        s.player.seek(0.0)
        QTest.keyClick(canvas, Qt.Key.Key_Period)
        self.assertAlmostEqual(s.player.time, project.markers[0], delta=0.05)
        QTest.keyClick(canvas, Qt.Key.Key_M)
        self.assertEqual(project.markers, [])

        # work area
        s.player.seek(1.0)
        QTest.keyClick(canvas, Qt.Key.Key_B)
        s.player.seek(4.0)
        QTest.keyClick(canvas, Qt.Key.Key_N)
        self.assertEqual(project.work_range(), (1.0, 4.0))
        QTest.keyClick(canvas, Qt.Key.Key_B, Qt.KeyboardModifier.ShiftModifier)
        self.assertEqual(project.work_in, project.work_out)
        shot(editor, "timeline_marks.png")
        editor.close()

    def test_easing_menu_curves_apply_to_selected_keys(self):
        editor = self.editor()
        s = editor.session
        canvas = editor.timeline.canvas
        clip = self.add_solid(editor)
        clip.transform.x.keys = [Key(0.0, 0), Key(1.0, 100)]
        s.commit()
        canvas.selected_keys = {k.id for k in clip.transform.x.keys}
        canvas.set_ease("back_out")
        self.assertTrue(all(k.ease == "back_out" for k in clip.transform.x.keys))
        self.assertGreater(an.value_at(clip.transform.x, 0.6), 100)  # overshoots
        canvas.set_ease(an.bezier_spec(0.9, 0, 0.1, 1))
        self.assertLess(an.value_at(clip.transform.x, 0.2), 20)
        editor.close()

    def test_playback_stays_inside_the_work_area(self):
        editor = self.editor()
        s, project = editor.session, editor.session.project
        self.add_solid(editor)
        project.work_in, project.work_out = 1.0, 2.0
        s.player.seek(2.0)
        self.assertEqual(s.player.play_range(), (1.0, 2.0))
        s.player.play()
        self.assertAlmostEqual(s.player.time, 1.0, delta=0.05)  # at the end of the area, play starts from its beginning
        deadline = time.time() + 6
        while s.player.playing and time.time() < deadline:
            pump(0.05)
        self.assertFalse(s.player.playing)
        self.assertAlmostEqual(s.player.time, 2.0, delta=0.1)
        editor.close()


class ExportTests(unittest.TestCase):
    def test_export_uses_parents_mattes_motion_blur_and_work_area(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            project = Project(name="x", width=640, height=360, fps=30)
            null = Clip("null", 0.0, 3.0)
            null.transform.x.keys = [Key(0.0, -200), Key(3.0, 200)]
            project.tracks[2].clips.append(null)
            box = Clip("solid", 0.0, 3.0, color="#ff0000")
            box.transform.scale.value = 20
            box.parent = null.id
            box.motion_blur = 180
            project.tracks[0].clips.append(box)
            mask = Clip("solid", 0.0, 3.0, color="#ffffff")
            mask.transform.scale.value = 100
            matted = Clip("solid", 0.0, 3.0, color="#00ff00")
            matted.matte, matted.matte_id = "alpha_inv", mask.id
            project.tracks[3].clips += [mask]
            project.tracks[1].clips.append(matted)
            project.work_in, project.work_out = 1.0, 2.0

            out = str(Path(folder) / "out.mp4")
            exporter = Exporter(project, out, 180, "Fast", workers=2)
            results = []
            exporter.finished_ok.connect(lambda p: results.append("ok"))
            exporter.failed.connect(lambda m: results.append(m))
            exporter.start()
            exporter.wait(180000)
            app.processEvents()
            self.assertEqual(results, ["ok"], results)
            info = ffmpeg.probe(out)
            self.assertAlmostEqual(info.duration, 1.0, delta=0.15)  # only the work area

            def red_x(t):
                data = ffmpeg.grab_frame(out, t, 64, 36)
                xs = [x for x in range(64) if data[(18 * 64 + x) * 4 + 2] > 200 and data[(18 * 64 + x) * 4 + 1] < 90]
                return sum(xs) / len(xs) if xs else None

            # the exported second starts at 1.0 s of the edit, where the null is at x = -200 + 400/3 = -67 (of 640): left of center
            first, last = red_x(0.05), red_x(0.9)
            self.assertIsNotNone(first)
            self.assertIsNotNone(last)
            self.assertLess(first, last)
            self.assertLess(first, 32)   # still left of the middle at the start of the work area
            self.assertGreater(last, 32)  # right of the middle at the end (x = 67)


class RealFootageTests(unittest.TestCase):
    """The same features with a real video file, through the preview player and the exporter."""

    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        os.environ["APPDATA"] = cls.dir.name
        cls.video = str(Path(cls.dir.name) / "clip.mp4")
        subprocess.run([ffmpeg.find_tool("ffmpeg"), "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=30:duration=4",
                        "-f", "lavfi", "-i", "sine=frequency=330:duration=4", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
                        "-shortest", cls.video], check=True)

    @classmethod
    def tearDownClass(cls):
        cls.dir.cleanup()

    def preview_image(self, editor, t, ready):
        s = editor.session
        s.player.seek(t)
        deadline = time.time() + 15
        image = s.player.image()
        while time.time() < deadline:
            pump(0.1)
            image = s.player.image()
            if ready(image):
                break
        return image

    def test_text_matte_over_real_video_in_the_preview(self):
        import numpy as np
        editor = EditorWindow(storage.create_project("Footage"))
        editor.show()
        editor.media.import_files([self.video])
        pump(0.5)
        s, project = editor.session, editor.session.project
        project.width, project.height = 640, 360
        asset = next(a for a in project.assets if a.kind == "video")
        video = Clip("media", 0.0, 4.0, asset_id=asset.id)
        text = Clip("text", 0.0, 4.0, text="HI")
        text.style.size = 150
        project.tracks[1].clips.append(text)
        project.tracks[0].clips.append(video)
        video.matte, video.matte_id = "alpha", text.id
        s.commit()

        def arr(img):
            return np.frombuffer(img.constBits(), dtype=np.uint8).reshape(img.height(), img.bytesPerLine() // 4, 4)[:, :img.width()]

        def lit(img):
            return int((arr(img)[..., :3].max(axis=2) > 40).sum())

        image = self.preview_image(editor, 1.0, lambda i: lit(i) > 500)
        total = image.width() * image.height()
        self.assertGreater(lit(image), 500, "the video does not show through the letters")
        self.assertLess(lit(image), total * 0.6, "the matte did not cut the video")
        # the corners (outside the letters) stay black
        self.assertEqual(int(arr(image)[2:6, 2:6, :3].max()), 0)

        # motion blur + a moving parent on real footage still draws (and differs from the sharp version)
        video.matte, video.matte_id = "none", ""
        null = Clip("null", 0.0, 4.0)
        null.transform.x.keys = [Key(0.0, -100), Key(4.0, 100)]
        project.tracks[2].clips.append(null)
        video.parent = null.id
        video.transform.scale.value = 50
        s.commit()
        sharp = raw(self.preview_image(editor, 2.0, lambda i: lit(i) > 500))
        video.motion_blur = 360
        s.commit()
        blurred = raw(self.preview_image(editor, 2.0, lambda i: lit(i) > 500))
        self.assertNotEqual(sharp, blurred)
        editor.close()

    def test_lock_and_mute(self):
        editor = EditorWindow(storage.create_project("LockMute"))
        editor.show()
        editor.media.import_files([self.video])
        pump(0.5)
        s, project = editor.session, editor.session.project
        asset = next(a for a in project.assets if a.kind == "video")
        clip = Clip("media", 1.0, 2.0, asset_id=asset.id)
        project.tracks[0].clips.append(clip)
        s.commit()
        canvas = editor.timeline.canvas
        controls = editor.right_tabs.widget(0)
        s.select(clip.id)
        pump(0.1)
        controls.lock_box.setChecked(True)
        self.assertTrue(clip.locked)
        # a locked clip survives delete and split, and cannot be dragged
        canvas.delete_selected()
        self.assertEqual(len(project.clips()), 1)
        s.player.seek(2.0)
        canvas.split()
        self.assertEqual(len(project.clips()), 1)
        x = canvas.x_of(2.0)
        y = canvas.lane_top(0) + 10
        QTest.mousePress(canvas, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(int(x), int(y)))
        QTest.mouseMove(canvas, QPoint(int(x) + 120, int(y)))
        QTest.mouseRelease(canvas, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(int(x) + 120, int(y)))
        self.assertEqual(clip.start, 1.0)
        controls.lock_box.setChecked(False)
        self.assertFalse(clip.locked)

        # mute: the export has no sound
        controls.mute_box.setChecked(True)
        self.assertTrue(clip.muted)
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            def export(name):
                out = str(Path(folder) / name)
                exporter = Exporter(project, out, 180, "Fast", workers=1)
                done = []
                exporter.finished_ok.connect(lambda p: done.append("ok"))
                exporter.failed.connect(lambda m: done.append(m))
                exporter.start()
                exporter.wait(120000)
                app.processEvents()
                self.assertEqual(done, ["ok"], done)
                return ffmpeg.probe(out)
            self.assertFalse(export("muted.mp4").has_audio)
            clip.muted = False
            self.assertTrue(export("sound.mp4").has_audio)
        editor.close()


if __name__ == "__main__":
    unittest.main()
