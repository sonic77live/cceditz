"""Masks through the real interface: the Clip tab section and the handles in the preview."""

import os
import tempfile
import time
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from cceditz import storage
from cceditz.compositor import compose
from cceditz.ui.editor import EditorWindow
from cceditz.ui.theme import apply_theme

app = QApplication.instance() or QApplication([])
apply_theme(app)


def pump(seconds=0.2):
    end = time.time() + seconds
    while time.time() < end:
        app.processEvents()
        time.sleep(0.01)


class MaskUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        os.environ["APPDATA"] = cls.dir.name

    @classmethod
    def tearDownClass(cls):
        cls.dir.cleanup()

    def editor(self):
        editor = EditorWindow(storage.create_project("Masks"))
        editor.resize(1500, 920)
        editor.show()
        project = editor.session.project
        project.width, project.height = 640, 360
        editor.timeline.canvas.add_solid()
        clip = editor.session.selected_clip
        clip.color = "#ffffff"
        editor.session.commit()
        editor.session.player.seek(1.0)
        pump(0.2)
        return editor, clip

    def drag(self, view, a, b, modifiers=Qt.KeyboardModifier.NoModifier):
        start, end = view._to_widget(QPointF(*a)).toPoint(), view._to_widget(QPointF(*b)).toPoint()
        QTest.mousePress(view, Qt.MouseButton.LeftButton, modifiers, start)
        QTest.mouseMove(view, end)
        QTest.mouseRelease(view, Qt.MouseButton.LeftButton, modifiers, end)

    def test_add_edit_and_delete_masks_in_the_clip_tab(self):
        editor, clip = self.editor()
        s = editor.session
        controls = editor.right_tabs.widget(0)
        self.assertTrue(controls.mask_section.isVisibleTo(controls))
        self.assertFalse(controls.mask_body.isVisibleTo(controls))
        controls._add_mask("ellipse")
        self.assertEqual(len(clip.masks), 1)
        self.assertEqual(clip.masks[0].shape, "ellipse")
        self.assertIs(s.selected_mask, clip.masks[0])
        pump(0.1)
        self.assertTrue(controls.mask_body.isVisibleTo(controls))
        # numbers
        controls.mask_rows["feather"].spin.setValue(30)
        self.assertEqual(clip.masks[0].feather.value, 30)
        controls.mask_rows["x"].spin.setValue(50)
        self.assertEqual(clip.masks[0].x.value, 50)
        # animate the width: stopwatch, then a change at another time sets a second key
        controls.mask_rows["width"].stopwatch.click()
        self.assertEqual(len(clip.masks[0].width.keys), 1)
        s.player.seek(clip.start + 2.0)
        pump(0.1)
        controls.mask_rows["width"].spin.setValue(100)
        self.assertEqual(len(clip.masks[0].width.keys), 2)
        # mode and invert
        controls.mask_mode.setCurrentIndex(controls.mask_mode.findData("subtract"))
        controls._set_mask_attr("mode", "subtract")
        controls.mask_invert.setChecked(True)
        self.assertEqual((clip.masks[0].mode, clip.masks[0].invert), ("subtract", True))
        # duplicate, then delete both
        controls._duplicate_mask()
        self.assertEqual(len(clip.masks), 2)
        controls._delete_mask()
        controls.mask_box.setCurrentIndex(1)
        s.select_mask(clip.masks[0].id)
        controls._delete_mask()
        self.assertEqual(clip.masks, [])
        # one undo brings the last one back
        s.undo()
        self.assertEqual(len(s.selected_clip.masks), 1)
        editor.close()

    def test_drag_the_mask_in_the_preview(self):
        editor, clip = self.editor()
        s = editor.session
        controls = editor.right_tabs.widget(0)
        controls._add_mask("rect")
        mask = clip.masks[0]
        mask.width.value, mask.height.value = 200, 100
        s.commit()
        view = editor.preview.preview
        pump(0.1)
        self.assertIsNotNone(view.mask_geometry())
        # move
        self.drag(view, (320, 180), (420, 230))
        self.assertAlmostEqual(mask.x.value, 100, delta=3)
        self.assertAlmostEqual(mask.y.value, 50, delta=3)
        self.assertEqual(clip.transform.x.value, 0)  # the layer itself did not move
        # the picture follows: the masked area is where we put it
        image = compose(s.project, 1.0, 640, 360, lambda c, l: None)
        self.assertEqual(image.pixelColor(420, 230).red(), 255)
        self.assertEqual(image.pixelColor(100, 100).red(), 0)
        # resize by a corner: dragging the bottom-right corner outwards makes it bigger
        geo = view.mask_geometry()
        corner = geo.corners[2]
        self.drag(view, (corner.x(), corner.y()), (corner.x() + 40, corner.y() + 30))
        self.assertGreater(mask.width.value, 240)
        self.assertGreater(mask.height.value, 140)
        # a click outside the mask leaves mask editing (and does not break anything)
        self.drag(view, (20, 20), (22, 22))
        self.assertIsNone(s.selected_mask)
        editor.close()

    def test_polygon_points_can_be_dragged_added_and_removed(self):
        editor, clip = self.editor()
        s = editor.session
        controls = editor.right_tabs.widget(0)
        controls._add_mask("polygon")
        mask = clip.masks[0]
        count = len(mask.points)
        view = editor.preview.preview
        pump(0.1)
        geo = view.mask_geometry()
        v = geo.vertices[0]
        before = list(mask.points[0])
        self.drag(view, (v.x(), v.y()), (v.x() + 30, v.y() + 20))
        self.assertNotEqual(mask.points[0], before)
        self.assertEqual(len(mask.points), count)
        # double-click on an edge adds a point
        geo = view.mask_geometry()
        a, b = geo.vertices[1], geo.vertices[2]
        mid = QPointF((a.x() + b.x()) / 2, (a.y() + b.y()) / 2)
        QTest.mouseDClick(view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, view._to_widget(mid).toPoint())
        self.assertEqual(len(mask.points), count + 1)
        # shift-click on a point removes it
        geo = view.mask_geometry()
        w = geo.vertices[3]
        QTest.mouseClick(view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.ShiftModifier, view._to_widget(w).toPoint())
        self.assertEqual(len(mask.points), count)
        editor.close()

    def test_a_star_mask_renders_a_star(self):
        editor, clip = self.editor()
        controls = editor.right_tabs.widget(0)
        controls._add_mask("star")
        self.assertEqual(len(clip.masks[0].points), 10)
        image = compose(editor.session.project, 1.0, 640, 360, lambda c, l: None)
        self.assertEqual(image.pixelColor(320, 180).red(), 255)
        self.assertEqual(image.pixelColor(5, 5).red(), 0)
        editor.close()

    def test_locked_layer_mask_cannot_be_dragged(self):
        editor, clip = self.editor()
        controls = editor.right_tabs.widget(0)
        controls._add_mask("rect")
        clip.locked = True
        view = editor.preview.preview
        pump(0.1)
        before = clip.masks[0].x.value
        self.drag(view, (320, 180), (400, 180))
        self.assertEqual(clip.masks[0].x.value, before)
        editor.close()


if __name__ == "__main__":
    unittest.main()
