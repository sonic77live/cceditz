"""The visual easing-curve editor."""

import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPointF, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from cceditz import animation as an
from cceditz.ui.curve_editor import PRESETS, CurveEditor, parse
from cceditz.ui.theme import apply_theme

app = QApplication.instance() or QApplication([])
apply_theme(app)


class CurveEditorTests(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(parse("bezier:0.9,0,0.1,1"), (0.9, 0.0, 0.1, 1.0))
        self.assertEqual(parse("ease"), PRESETS["Ease"])
        self.assertEqual(parse("linear"), PRESETS["Linear"])
        self.assertEqual(parse("bezier:junk"), PRESETS["Linear"])

    def test_every_preset_is_a_valid_ease(self):
        for name, pts in PRESETS.items():
            spec = an.bezier_spec(*pts)
            self.assertAlmostEqual(an.ease_curve(spec, 0.0), 0.0, places=5, msg=name)
            self.assertAlmostEqual(an.ease_curve(spec, 1.0), 1.0, places=5, msg=name)
        self.assertGreater(an.ease_curve(an.bezier_spec(*PRESETS["Overshoot"]), 0.6), 1.0)
        self.assertLess(an.ease_curve(an.bezier_spec(*PRESETS["Anticipate"]), 0.2), 0.0)
        self.assertAlmostEqual(an.ease_curve(an.bezier_spec(*PRESETS["Linear"]), 0.3), 0.3, places=2)

    def test_dragging_a_handle_changes_the_curve(self):
        dialog = CurveEditor(None, "linear")
        dialog.show()
        canvas = dialog.canvas
        start = canvas.to_widget(canvas.points[0], canvas.points[1]).toPoint()
        target = canvas.to_widget(0.9, 0.0).toPoint()
        QTest.mousePress(canvas, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, start)
        QTest.mouseMove(canvas, target)
        QTest.mouseRelease(canvas, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, target)
        self.assertAlmostEqual(canvas.points[0], 0.9, delta=0.03)
        self.assertAlmostEqual(canvas.points[1], 0.0, delta=0.05)
        self.assertAlmostEqual(float(dialog.spec().split(":")[1].split(",")[0]), 0.9, delta=0.03)  # (to the pixel)
        # the second handle too, and overshoot beyond 1 is possible
        start = canvas.to_widget(canvas.points[2], canvas.points[3]).toPoint()
        target = canvas.to_widget(0.5, 1.5).toPoint()
        QTest.mousePress(canvas, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, start)
        QTest.mouseMove(canvas, target)
        QTest.mouseRelease(canvas, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, target)
        self.assertGreater(canvas.points[3], 1.3)
        self.assertGreater(an.ease_curve(dialog.spec(), 0.8), 1.0)
        dialog.close()

    def test_x_stays_between_zero_and_one(self):
        dialog = CurveEditor(None, "ease")
        dialog.show()
        canvas = dialog.canvas
        start = canvas.to_widget(canvas.points[0], canvas.points[1]).toPoint()
        QTest.mousePress(canvas, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, start)
        QTest.mouseMove(canvas, canvas.to_widget(3.0, 0.5).toPoint())
        QTest.mouseRelease(canvas, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, canvas.to_widget(3.0, 0.5).toPoint())
        self.assertLessEqual(canvas.points[0], 1.0)
        dialog.close()

    def test_a_preset_button_sets_the_handles_and_the_dialog_paints(self):
        dialog = CurveEditor(None, "linear")
        dialog.show()
        dialog.canvas.set_points(PRESETS["Whip"])
        self.assertEqual(dialog.spec(), an.bezier_spec(*PRESETS["Whip"]))
        self.assertFalse(dialog.grab().isNull())
        dialog.close()

    def test_applies_to_selected_keyframes_from_the_timeline(self):
        import tempfile

        from cceditz import storage
        from cceditz.model import Key
        from cceditz.ui.editor import EditorWindow

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            os.environ["APPDATA"] = folder
            editor = EditorWindow(storage.create_project("Curves"))
            editor.show()
            editor.timeline.canvas.add_solid()
            clip = editor.session.selected_clip
            clip.transform.x.keys = [Key(0.0, 0), Key(1.0, 100)]
            editor.session.commit()
            canvas = editor.timeline.canvas
            canvas.selected_keys = {k.id for k in clip.transform.x.keys}
            canvas.set_ease(an.bezier_spec(*PRESETS["Punch"]))
            self.assertTrue(all(k.ease.startswith("bezier:") for k in clip.transform.x.keys))
            self.assertGreater(an.value_at(clip.transform.x, 0.1), 40)  # a fast start
            editor.close()


if __name__ == "__main__":
    unittest.main()
