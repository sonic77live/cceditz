"""Smart guides, the motion path and the grid in the preview."""

import os
import tempfile
import time
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPointF, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from cceditz import storage
from cceditz.model import Clip, Key, Project
from cceditz.ui import gizmo
from cceditz.ui.editor import EditorWindow
from cceditz.ui.theme import apply_theme

app = QApplication.instance() or QApplication([])
apply_theme(app)


def pump(seconds=0.2):
    end = time.time() + seconds
    while time.time() < end:
        app.processEvents()
        time.sleep(0.01)


def project_with_box(x=0.0, y=0.0, scale=20.0):
    p = Project(name="v", width=640, height=360, fps=30)
    c = Clip("solid", 0.0, 4.0, color="#ffffff")
    c.transform.scale.value = scale
    c.transform.x.value, c.transform.y.value = x, y
    p.tracks[0].clips.append(c)
    return p, c


class SnapTests(unittest.TestCase):
    def drag(self, p, c, dx, dy, snap=8.0):
        geo = gizmo.Geometry(p, c, 1.0)
        d = gizmo.GizmoDrag("move", geo, geo.center, False)
        d.snap = snap
        d.update(QPointF(geo.center.x() + dx, geo.center.y() + dy))
        return d

    def test_the_middle_snaps_to_the_center(self):
        p, c = project_with_box()
        d = self.drag(p, c, 5, -4)  # almost in the center
        self.assertEqual((c.transform.x.value, c.transform.y.value), (0.0, 0.0))
        self.assertIn(("v", 320.0), d.guides)
        self.assertIn(("h", 180.0), d.guides)

    def test_far_from_a_guide_nothing_snaps(self):
        p, c = project_with_box()
        d = self.drag(p, c, 100, 60)
        self.assertEqual((c.transform.x.value, c.transform.y.value), (100.0, 60.0))
        self.assertEqual(d.guides, [])

    def test_edges_snap_to_the_edges_of_the_frame(self):
        p, c = project_with_box(scale=20)         # the box is 128 wide: its right edge at x = 320 + 64 + shift
        d = self.drag(p, c, 250, 0)               # the right edge would be at 634: 6 px from the edge at 640
        self.assertEqual(c.transform.x.value, 256.0)  # the edge sits exactly on the frame
        self.assertIn(("v", 640.0), d.guides)

    def test_snapping_can_be_switched_off(self):
        p, c = project_with_box()
        self.drag(p, c, 5, -4, snap=0.0)
        self.assertEqual((c.transform.x.value, c.transform.y.value), (5.0, -4.0))

    def test_a_layer_with_a_parent_is_not_snapped(self):
        p, c = project_with_box()
        null = Clip("null", 0.0, 4.0)
        p.tracks[1].clips.append(null)
        c.parent = null.id
        self.drag(p, c, 5, -4)
        self.assertEqual((c.transform.x.value, c.transform.y.value), (5.0, -4.0))


class MotionPathTests(unittest.TestCase):
    def test_no_path_without_animation(self):
        p, c = project_with_box()
        self.assertEqual(gizmo.motion_path(p, c), ([], []))

    def test_the_path_follows_the_keyframes(self):
        p, c = project_with_box()
        c.transform.x.keys = [Key(0.0, -200), Key(2.0, 200)]
        c.transform.y.keys = [Key(0.0, 0), Key(2.0, 100)]
        path, keys = gizmo.motion_path(p, c)
        self.assertGreater(len(path), 50)
        self.assertAlmostEqual(path[0].x(), 320 - 200, delta=0.5)
        self.assertAlmostEqual(path[-1].x(), 320 + 200, delta=0.5)   # holds after the last key
        self.assertEqual(len(keys), 2)
        self.assertAlmostEqual(keys[1].y(), 180 + 100, delta=0.5)

    def test_the_path_follows_the_parent(self):
        p, c = project_with_box()
        null = Clip("null", 0.0, 4.0)
        null.transform.x.value = 50
        p.tracks[1].clips.append(null)
        c.parent = null.id
        c.transform.x.keys = [Key(0.0, 0), Key(1.0, 100)]
        path, _ = gizmo.motion_path(p, c)
        self.assertAlmostEqual(path[0].x(), 320 + 50, delta=0.5)

    def test_wiggle_shows_as_a_path(self):
        from cceditz import animation as an

        p, c = project_with_box()
        an.set_wiggle(c.transform.x, 80, 2)
        path, _ = gizmo.motion_path(p, c)
        self.assertGreater(max(q.x() for q in path) - min(q.x() for q in path), 20)


class ViewerToolTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        os.environ["APPDATA"] = cls.dir.name

    @classmethod
    def tearDownClass(cls):
        cls.dir.cleanup()

    def test_dragging_in_the_viewer_snaps_to_the_center_and_draws_guides(self):
        editor = EditorWindow(storage.create_project("Snap"))
        editor.resize(1500, 920)
        editor.show()
        s = editor.session
        s.project.width, s.project.height = 640, 360
        editor.timeline.canvas.add_solid()
        clip = s.selected_clip
        clip.transform.scale.value = 20
        clip.transform.x.value = 120
        s.commit()
        s.player.seek(1.0)
        pump(0.2)
        view = editor.preview.preview
        start = view._to_widget(QPointF(320 + 120, 180)).toPoint()
        QTest.mousePress(view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, start)
        near_center = view._to_widget(QPointF(320 + 3, 180 + 2)).toPoint()
        QTest.mouseMove(view, near_center)
        self.assertEqual(clip.transform.x.value, 0.0)
        self.assertTrue(view._drag.guides)
        view.grab()  # paints the guide lines without error
        QTest.mouseRelease(view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, near_center)
        self.assertEqual(clip.transform.x.value, 0.0)
        # Ctrl moves freely
        start = view._to_widget(QPointF(320, 180)).toPoint()
        QTest.mousePress(view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.ControlModifier, start)
        free = view._to_widget(QPointF(320 + 4, 180)).toPoint()
        QTest.mouseMove(view, free)
        QTest.mouseRelease(view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.ControlModifier, free)
        self.assertNotEqual(clip.transform.x.value, 0.0)
        editor.close()

    def test_grid_and_motion_path_paint(self):
        editor = EditorWindow(storage.create_project("Grid"))
        editor.resize(1500, 920)
        editor.show()
        s = editor.session
        s.project.width, s.project.height = 640, 360
        editor.timeline.canvas.add_solid()
        clip = s.selected_clip
        clip.transform.x.keys = [Key(0.0, -100), Key(2.0, 100)]
        s.commit()
        s.player.seek(1.0)
        editor.preview.grid_button.setChecked(True)
        pump(0.2)
        self.assertTrue(editor.preview.preview.grid)
        image = editor.preview.preview.grab().toImage()
        self.assertFalse(image.isNull())
        editor.preview.grid_button.setChecked(False)
        self.assertFalse(editor.preview.preview.grid)
        editor.close()


class PreviewQualityTests(unittest.TestCase):
    def test_sizes(self):
        from cceditz.player import preview_size

        p = Project(name="q", width=1920, height=1080)
        self.assertEqual(preview_size(p), (960, 540))
        self.assertEqual(preview_size(p, "Full"), (1920, 1080))
        self.assertEqual(preview_size(p, "Half"), (960, 540))
        self.assertEqual(preview_size(p, "Quarter"), (480, 270))
        big = Project(name="q", width=3840, height=2160)
        self.assertEqual(preview_size(big, "Full"), (1920, 1080))
        vertical = Project(name="q", width=1080, height=1920)
        self.assertEqual(preview_size(vertical), (540, 960))
        self.assertEqual(preview_size(vertical, "Third"), (360, 640))

    def test_the_menu_changes_the_size_the_preview_is_drawn_at(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            os.environ["APPDATA"] = folder
            editor = EditorWindow(storage.create_project("Quality"))
            editor.show()
            s = editor.session
            s.project.width, s.project.height = 1280, 720
            editor.timeline.canvas.add_solid()
            s.player.seek(1.0)
            auto = s.player.image().width()
            editor.preview._set_quality("Quarter")
            self.assertEqual(s.player.quality, "Quarter")
            self.assertEqual(s.player.image().width(), 320)
            editor.preview._set_quality("Full")
            self.assertEqual(s.player.image().width(), 1280)
            self.assertNotEqual(auto, 1280)
            self.assertIn("Full", editor.preview.quality_button.text())
            editor.close()


if __name__ == "__main__":
    unittest.main()
