"""Selecting several clips at once: click, rubber band, moving them together and editing what they share."""

import os
import tempfile
import time
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from cceditz import storage
from cceditz.model import Clip
from cceditz.ui.editor import EditorWindow
from cceditz.ui.theme import apply_theme
from cceditz.ui.timeline import LANE_H

app = QApplication.instance() or QApplication([])
apply_theme(app)


def pump(seconds=0.2):
    end = time.time() + seconds
    while time.time() < end:
        app.processEvents()
        time.sleep(0.01)


class MultiSelectTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        os.environ["APPDATA"] = self.dir.name
        self.editor = EditorWindow(storage.create_project("Multi"))
        self.editor.show()
        pump(0.3)
        self.session = self.editor.session
        self.canvas = self.editor.timeline.canvas
        p = self.session.project
        # lane 0: A at 0..1 and B at 2..3; lane 1: C at 0.5..1.5; lane 2: D at 6..7 (stays where it is)
        self.a, self.b = Clip("solid", 0.0, 1.0, color="#204060"), Clip("solid", 2.0, 1.0, color="#406020")
        self.c, self.d = Clip("solid", 0.5, 1.0, color="#602040"), Clip("solid", 6.0, 1.0, color="#606020")
        p.tracks[0].clips += [self.a, self.b]
        p.tracks[1].clips.append(self.c)
        p.tracks[2].clips.append(self.d)
        self.session.commit()
        pump(0.1)

    def tearDown(self):
        self.editor.close()
        self.dir.cleanup()

    def centre(self, clip):
        lane = self.session.project.lane_of(clip.id)
        return self.canvas.x_of(clip.start + clip.duration / 2), self.canvas.lane_top(lane) + LANE_H / 2

    def click(self, clip, modifiers=Qt.KeyboardModifier.NoModifier):
        x, y = self.centre(clip)
        QTest.mouseClick(self.canvas, Qt.MouseButton.LeftButton, modifiers, QPoint(int(x), int(y)))
        app.processEvents()

    def drag(self, x0, y0, x1, y1, modifiers=Qt.KeyboardModifier.NoModifier):
        QTest.mousePress(self.canvas, Qt.MouseButton.LeftButton, modifiers, QPoint(int(x0), int(y0)))
        for i in range(1, 7):
            QTest.mouseMove(self.canvas, QPoint(int(x0 + (x1 - x0) * i / 6), int(y0 + (y1 - y0) * i / 6)))
        QTest.mouseRelease(self.canvas, Qt.MouseButton.LeftButton, modifiers, QPoint(int(x1), int(y1)))
        app.processEvents()

    def test_ctrl_and_shift_click_add_and_remove(self):
        self.click(self.a)
        self.click(self.b, Qt.KeyboardModifier.ControlModifier)
        self.click(self.c, Qt.KeyboardModifier.ShiftModifier)
        self.assertEqual(set(self.session.selected_ids), {self.a.id, self.b.id, self.c.id})
        self.assertEqual(self.session.selected_id, self.c.id)  # the last one clicked leads
        self.click(self.b, Qt.KeyboardModifier.ControlModifier)  # clicking again takes it out
        self.assertEqual(set(self.session.selected_ids), {self.a.id, self.c.id})
        self.click(self.d)  # a plain click selects only that clip
        self.assertEqual(self.session.selected_ids, [self.d.id])

    def test_select_all_and_rubber_band(self):
        self.canvas.setFocus()
        QTest.keyClick(self.canvas, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
        self.assertEqual(len(self.session.selected_ids), 4)
        # a rectangle from empty space around A and C only
        top = self.canvas.lane_top(0) - 2
        x0 = self.canvas.x_of(-0.4)
        self.drag(x0, top, self.canvas.x_of(1.2), self.canvas.lane_top(1) + LANE_H - 2)
        self.assertEqual(set(self.session.selected_ids), {self.a.id, self.c.id})
        self.assertIsNone(self.canvas.band)  # the rectangle is gone after the mouse is released
        # a click on empty space clears the selection
        self.canvas.setFocus()
        QTest.mouseClick(self.canvas, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                         QPoint(int(self.canvas.x_of(4.5)), int(self.canvas.lane_top(0) + LANE_H / 2)))
        self.assertEqual(self.session.selected_ids, [])

    def test_dragging_moves_all_selected_clips_together(self):
        self.session.select_many([self.a.id, self.b.id, self.c.id])
        x, y = self.centre(self.a)
        self.drag(x, y, x + self.canvas.pps * 1.0, y)
        self.assertAlmostEqual(self.a.start, 1.0, delta=0.05)
        self.assertAlmostEqual(self.b.start, 3.0, delta=0.05)
        self.assertAlmostEqual(self.c.start, 1.5, delta=0.05)  # same distance for everyone
        self.assertEqual([self.session.project.lane_of(c.id) for c in (self.a, self.b, self.c)], [0, 0, 1])
        self.assertAlmostEqual(self.d.start, 6.0)  # not selected: untouched
        # one undo puts them all back
        self.session.undo()
        restored = {c.id: c.start for c in self.session.project.clips()}
        self.assertAlmostEqual(restored[self.a.id], 0.0, delta=0.01)
        self.assertAlmostEqual(restored[self.b.id], 2.0, delta=0.01)

    def test_group_keeps_its_lanes_when_dragged_down_and_never_overlaps_others(self):
        self.session.select_many([self.a.id, self.c.id])
        x, y = self.centre(self.a)
        self.drag(x, y, x, y + (LANE_H + 4))  # one lane down: A to lane 1, C to lane 2
        project = self.session.project
        self.assertEqual((project.lane_of(self.a.id), project.lane_of(self.c.id)), (1, 2))
        # a group may not be dropped on a clip that stays: B (2..3) is in lane 0, so pushing C far right in lane 2 is fine,
        # but pushing A (lane 1) over nothing and C (lane 2) over D (6..7) must be refused
        self.session.select_many([self.a.id, self.c.id])
        before = (self.a.start, self.c.start)
        x, y = self.centre(self.a)
        self.drag(x, y, x + self.canvas.pps * 5.8, y)  # C would land on D, so the group stops in front of it
        self.assertLessEqual(self.c.end, self.d.start + 1e-6)
        self.assertGreater(self.a.start, before[0])
        self.assertAlmostEqual(self.c.start - self.a.start, 0.5, delta=0.01)  # still the same distance apart

    def test_group_cannot_go_before_zero(self):
        self.session.select_many([self.a.id, self.b.id])
        x, y = self.centre(self.b)
        self.drag(x, y, x - self.canvas.pps * 4, y)
        self.assertGreaterEqual(self.a.start, 0.0)
        self.assertAlmostEqual(self.b.start - self.a.start, 2.0, delta=0.05)

    def test_properties_in_common_change_together(self):
        self.session.select_many([self.a.id, self.b.id, self.c.id])
        pump(0.1)
        controls = self.editor.right_tabs.widget(0)
        self.assertIn("3 clips", controls.header_name.text())
        controls.rows["scale"].spin.setValue(150)
        controls.rows["opacity"].spin.setValue(40)
        for clip in (self.a, self.b, self.c):
            self.assertEqual(clip.transform.scale.value, 150)
            self.assertEqual(clip.transform.opacity.value, 40)
        self.assertNotEqual(self.d.transform.scale.value, 150)
        # blend mode is shared by pictures too
        controls._set_attr("blend", "screen")
        self.assertEqual({self.a.blend, self.b.blend, self.c.blend}, {"screen"})
        self.assertNotEqual(self.d.blend, "screen")
        # one undo step reverts it for everybody
        self.session.undo()  # (undo brings back fresh copies of the clips)
        fresh = [self.session.project.find_clip(c.id) for c in (self.a, self.b, self.c)]
        self.assertEqual({c.blend for c in fresh}, {"normal"})
        self.assertEqual({c.transform.scale.value for c in fresh}, {150})

    def test_what_only_some_have_is_not_shown(self):
        text = Clip("text", 8.0, 1.0, text="HI")
        self.session.project.tracks[3].clips.append(text)
        self.session.commit()
        self.session.select_many([self.a.id, text.id])
        pump(0.1)
        controls = self.editor.right_tabs.widget(0)
        self.assertTrue(controls.layer_section.isVisibleTo(controls))   # both are pictures
        self.assertFalse(controls.audio_section.isVisibleTo(controls))  # neither has sound
        self.assertFalse(controls.color_row.isVisibleTo(controls))      # only A is a solid

    def test_fx_and_delete_and_split_use_every_selected_clip(self):
        self.session.select_many([self.a.id, self.b.id])
        fx_panel = self.editor.right_tabs.widget(2)
        fx_panel._add("Shake")
        self.assertEqual([len(c.effects) for c in (self.a, self.b, self.c)], [1, 1, 0])
        self.session.player.seek(0.5)
        self.session.select_many([self.a.id, self.c.id])
        self.canvas.split()
        self.assertEqual(len(self.session.project.tracks[0].clips), 3)  # A was cut, B was not selected
        self.assertEqual(len(self.session.project.tracks[1].clips), 1)  # C starts at 0.5, so there is nothing to cut
        self.session.select_many([self.b.id, self.d.id])
        self.canvas.delete_selected()
        ids = {c.id for c in self.session.project.clips()}
        self.assertNotIn(self.b.id, ids)
        self.assertNotIn(self.d.id, ids)
        self.assertEqual(self.session.selected_ids, [])


if __name__ == "__main__":
    unittest.main()
