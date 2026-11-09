"""Number fields that are dragged sideways and typed into, like After Effects."""

import os
import tempfile
import time
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from cceditz import storage
from cceditz.model import Clip
from cceditz.ui.editor import EditorWindow
from cceditz.ui.scrub import ScrubField, evaluate
from cceditz.ui.theme import apply_theme

app = QApplication.instance() or QApplication([])
apply_theme(app)
NONE = Qt.KeyboardModifier.NoModifier


def pump(seconds=0.1):
    end = time.time() + seconds
    while time.time() < end:
        app.processEvents()
        time.sleep(0.01)


class EvaluateTests(unittest.TestCase):
    def test_plain_numbers_and_units(self):
        self.assertEqual(evaluate("120", 5), 120)
        self.assertEqual(evaluate("  -30 ", 5), -30)          # a minus sign alone means a negative number
        self.assertEqual(evaluate("12,5 px", 5), 12.5)
        self.assertEqual(evaluate("85 %", 5), 85)
        self.assertEqual(evaluate("45°", 5), 45)

    def test_working_on_the_value_that_is_there(self):
        self.assertEqual(evaluate("+50", 100), 150)
        self.assertEqual(evaluate("+=50", 100), 150)
        self.assertEqual(evaluate("-=30", 100), 70)
        self.assertEqual(evaluate("*2", 100), 200)
        self.assertEqual(evaluate("/4", 100), 25)
        self.assertIsNone(evaluate("/0", 100))

    def test_sums_and_rubbish(self):
        self.assertEqual(evaluate("960/2+10", 0), 490)
        self.assertEqual(evaluate("(1+2)*3", 0), 9)
        self.assertIsNone(evaluate("", 0))
        self.assertIsNone(evaluate("abc", 0))
        self.assertIsNone(evaluate("__import__('os')", 0))  # only arithmetic is ever evaluated


class ScrubFieldTests(unittest.TestCase):
    def setUp(self):
        self.field = ScrubField(-100000, 100000, 1, " px", 1.0)
        self.field.resize(80, 24)
        self.field.show()
        self.field.setValue(100)
        self.final, self.live = [], []
        self.field.valueChanged.connect(self.final.append)
        self.field.scrubbing.connect(self.live.append)

    def tearDown(self):
        self.field.close()

    def drag(self, dx, modifiers=NONE, y=12, release=True):
        x0 = 40
        QTest.mousePress(self.field, Qt.MouseButton.LeftButton, modifiers, QPoint(x0, y))
        for i in range(1, 6):  # (QTest.mouseMove cannot carry Shift / Ctrl, so the move events are made by hand)
            here = QPoint(x0 + int(dx * i / 5), y)
            move = QMouseEvent(QEvent.Type.MouseMove, QPointF(here), QPointF(self.field.mapToGlobal(here)), Qt.MouseButton.NoButton,
                               Qt.MouseButton.LeftButton, modifiers)
            app.sendEvent(self.field, move)
        if release:
            QTest.mouseRelease(self.field, Qt.MouseButton.LeftButton, modifiers, QPoint(x0 + dx, y))
        app.processEvents()

    def test_drag_changes_live_and_commits_once(self):
        self.drag(40)
        self.assertAlmostEqual(self.field.value(), 140.0)
        self.assertGreaterEqual(len(self.live), 3)       # it followed the mouse
        self.assertEqual(self.final, [140.0])             # but is final only once, at the end

    def test_drag_left_goes_down_and_has_no_limit_in_width(self):
        self.drag(-300)                                   # far more than the width of the field
        self.assertAlmostEqual(self.field.value(), -200.0)

    def test_shift_is_faster_and_ctrl_is_finer(self):
        self.drag(10, Qt.KeyboardModifier.ShiftModifier)
        self.assertAlmostEqual(self.field.value(), 200.0)
        self.drag(10, Qt.KeyboardModifier.ControlModifier)
        self.assertAlmostEqual(self.field.value(), 201.0)

    def test_small_movements_are_a_click_not_a_drag(self):
        self.drag(2)
        self.assertEqual(self.field.value(), 100)
        self.assertEqual(self.final, [])
        self.assertTrue(self.field._edit is not None and self.field._edit.isVisible())  # the text box opened

    def test_values_stay_inside_the_range(self):
        self.field.setRange(0, 100)
        self.field.setValue(90)
        self.drag(60)
        self.assertEqual(self.field.value(), 100)
        self.drag(-400)
        self.assertEqual(self.field.value(), 0)

    def test_click_and_type(self):
        for typed, expected in (("250", 250), ("+50", 300), ("*2", 600), ("960/2", 480)):
            self.field.open_editor()
            self.field._edit.setText(typed)
            QTest.keyClick(self.field._edit, Qt.Key.Key_Return)
            self.assertEqual(self.field.value(), expected, typed)
            self.assertFalse(self.field._edit.isVisible())
        self.assertEqual(self.final[-1], 480)

    def test_escape_cancels_and_rubbish_changes_nothing(self):
        self.field.open_editor()
        self.field._edit.setText("999")
        QTest.keyClick(self.field._edit, Qt.Key.Key_Escape)
        self.assertEqual(self.field.value(), 100)
        self.field.open_editor()
        self.field._edit.setText("nonsense")
        QTest.keyClick(self.field._edit, Qt.Key.Key_Return)
        self.assertEqual(self.field.value(), 100)

    def test_arrow_keys_nudge_while_typing(self):
        self.field.open_editor()
        QTest.keyClick(self.field._edit, Qt.Key.Key_Up)
        self.assertEqual(self.field.value(), 101)
        QTest.keyClick(self.field._edit, Qt.Key.Key_Up, Qt.KeyboardModifier.ShiftModifier)
        self.assertEqual(self.field.value(), 111)
        QTest.keyClick(self.field._edit, Qt.Key.Key_Down, Qt.KeyboardModifier.ControlModifier)
        self.assertAlmostEqual(self.field.value(), 110.9)

    def test_slow_drags_add_up_instead_of_rounding_away(self):
        self.field = ScrubField(0, 10, 2, "", 0.05)       # five hundredths per pixel
        self.field.resize(80, 24)
        self.field.show()
        self.field.setValue(1.0)
        self.drag(10, Qt.KeyboardModifier.ControlModifier)  # ten pixels, ten times finer: 0.05
        self.assertAlmostEqual(self.field.value(), 1.05, places=2)


class ClipRowTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        os.environ["APPDATA"] = self.dir.name
        self.editor = EditorWindow(storage.create_project("Scrub"))
        self.editor.show()
        pump(0.2)
        self.session = self.editor.session
        self.clip = Clip("solid", 0.0, 2.0, color="#204060")
        self.session.project.tracks[0].clips.append(self.clip)
        self.session.commit()
        self.session.select(self.clip.id)
        pump(0.1)
        self.controls = self.editor.right_tabs.widget(0)

    def tearDown(self):
        self.editor.close()
        self.dir.cleanup()

    def test_dragging_a_property_previews_live_and_is_one_undo_step(self):
        spin = self.controls.rows["x"].spin
        steps_before = len(self.session.history._snapshots)
        QTest.mousePress(spin, Qt.MouseButton.LeftButton, NONE, QPoint(30, 12))
        for i in range(1, 7):
            QTest.mouseMove(spin, QPoint(30 + i * 20, 12))
            if i == 3:  # in the middle of the drag: the clip has moved, nothing has been saved yet
                self.assertAlmostEqual(self.session.project.find_clip(self.clip.id).transform.x.value, 60.0)
                self.assertEqual(len(self.session.history._snapshots), steps_before)
        QTest.mouseRelease(spin, Qt.MouseButton.LeftButton, NONE, QPoint(150, 12))
        app.processEvents()
        self.assertAlmostEqual(self.clip.transform.x.value, 120.0)
        self.assertEqual(len(self.session.history._snapshots), steps_before + 1)   # one step for the whole drag
        self.session.undo()
        self.assertEqual(self.session.project.find_clip(self.clip.id).transform.x.value, 0.0)

    def test_typing_an_expression_into_a_property(self):
        spin = self.controls.rows["scale"].spin
        spin.open_editor()
        spin._edit.setText("*1.5")
        QTest.keyClick(spin._edit, Qt.Key.Key_Return)
        self.assertAlmostEqual(self.clip.transform.scale.value, 150.0)

    def test_animated_property_gets_a_key_at_the_playhead_from_a_drag(self):
        self.session.player.seek(1.0)
        pump(0.1)
        self.controls.rows["opacity"].stopwatch.click()
        spin = self.controls.rows["opacity"].spin
        QTest.mousePress(spin, Qt.MouseButton.LeftButton, NONE, QPoint(30, 12))
        for i in range(1, 5):
            QTest.mouseMove(spin, QPoint(30 - i * 10, 12))
        QTest.mouseRelease(spin, Qt.MouseButton.LeftButton, NONE, QPoint(-10, 12))
        app.processEvents()
        keys = self.session.project.find_clip(self.clip.id).transform.opacity.keys
        self.assertTrue(keys)
        self.assertAlmostEqual(keys[0].value, 60.0, delta=0.5)


if __name__ == "__main__":
    unittest.main()
