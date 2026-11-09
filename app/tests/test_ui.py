"""Drives the real interface (offscreen) with simulated mouse and keyboard input."""

import os
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QMimeData, QPoint, QPointF, Qt
from PySide6.QtGui import QDragEnterEvent, QDropEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from cceditz import ffmpeg, storage
from cceditz.model import Clip, Key, Project, Prop
from cceditz.ui.editor import EditorWindow
from cceditz.ui.theme import apply_theme
from cceditz.ui.timeline import ASSET_MIME, LANE_H, RULER_H

app = QApplication.instance() or QApplication([])
apply_theme(app)
SHOTS = os.environ.get("CCEDITZ_SHOTS")  # a folder: screenshots are written there


def shot(widget, name):
    if SHOTS:
        Path(SHOTS).mkdir(parents=True, exist_ok=True)
        widget.grab().save(str(Path(SHOTS) / name))


def pump(seconds=0.3):
    end = time.time() + seconds
    while time.time() < end:
        app.processEvents()
        time.sleep(0.01)


class EditorUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        os.environ["APPDATA"] = cls.dir.name  # projects go to a temporary folder
        cls.video = str(Path(cls.dir.name) / "clip.mp4")
        subprocess.run(
            [ffmpeg.find_tool("ffmpeg"), "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=1280x720:rate=30:duration=4",
             "-f", "lavfi", "-i", "sine=frequency=330:duration=4", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", cls.video],
            check=True)

    @classmethod
    def tearDownClass(cls):
        cls.dir.cleanup()

    def make_editor(self):
        project = storage.create_project("UI test")
        editor = EditorWindow(project)
        editor.show()
        pump(0.3)
        return editor

    # --- helpers that use the real widgets ------------------------------------------------------

    def timeline(self, editor):
        return editor.timeline.canvas

    def click(self, widget, x, y, button=Qt.MouseButton.LeftButton):
        QTest.mouseClick(widget, button, Qt.KeyboardModifier.NoModifier, QPoint(int(x), int(y)))

    def drag(self, widget, x0, y0, x1, y1):
        QTest.mousePress(widget, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(int(x0), int(y0)))
        steps = 6
        for i in range(1, steps + 1):
            QTest.mouseMove(widget, QPoint(int(x0 + (x1 - x0) * i / steps), int(y0 + (y1 - y0) * i / steps)))
        QTest.mouseRelease(widget, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(int(x1), int(y1)))
        app.processEvents()

    def import_video(self, editor):
        browser = editor.findChild(type(editor.centralWidget().findChildren(object)[0])) if False else None
        from cceditz.ui.media_browser import MediaBrowser
        browser = editor.findChild(MediaBrowser)
        browser.import_files([self.video])
        pump(0.6)
        return editor.session.project.assets[0]

    def drop_asset(self, editor, asset, x, y):
        canvas = self.timeline(editor)
        mime = QMimeData()
        mime.setData(ASSET_MIME, asset.id.encode())
        enter = QDragEnterEvent(QPoint(int(x), int(y)), Qt.DropAction.CopyAction, mime, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
        app.sendEvent(canvas, enter)
        from PySide6.QtGui import QDragMoveEvent
        move = QDragMoveEvent(QPoint(int(x), int(y)), Qt.DropAction.CopyAction, mime, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
        app.sendEvent(canvas, move)
        drop = QDropEvent(QPointF(x, y), Qt.DropAction.CopyAction, mime, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
        app.sendEvent(canvas, drop)
        pump(0.2)

    # --- tests ----------------------------------------------------------------------------------------

    def test_import_drop_move_trim_split_delete_undo(self):
        editor = self.make_editor()
        session, canvas = editor.session, self.timeline(editor)
        project = session.project
        asset = self.import_video(editor)
        self.assertEqual((asset.kind, asset.width, asset.height, asset.has_audio), ("video", 1280, 720, True))

        # drop the video on lane 1 at the playhead (second 1)
        session.player.seek(1.0)
        lane1_y = canvas.lane_top(1) + LANE_H / 2
        self.drop_asset(editor, asset, canvas.x_of(1.0) + 2, lane1_y)
        self.assertEqual(len(project.tracks[1].clips), 1)
        clip = project.tracks[1].clips[0]
        self.assertAlmostEqual(clip.start, 1.0, delta=0.05)
        self.assertAlmostEqual(clip.duration, 4.0, delta=0.05)
        self.assertEqual(session.selected_id, clip.id)

        # move it: drag the body 1 s to the right and up to lane 0
        start0 = clip.start
        x = canvas.x_of(clip.start + 1.0)
        self.drag(canvas, x, lane1_y, x + canvas.pps * 1.0, canvas.lane_top(0) + LANE_H / 2)
        self.assertEqual(project.lane_of(clip.id), 0)
        self.assertAlmostEqual(clip.start, start0 + 1.0, delta=0.05)
        # all times are on the frame grid
        self.assertAlmostEqual(clip.start * 30, round(clip.start * 30), places=6)

        # trim the right edge 1 s shorter, then the left edge 0.5 s later
        end_x = canvas.x_of(clip.end) - 3
        y = canvas.lane_top(0) + LANE_H / 2
        self.drag(canvas, end_x, y, end_x - canvas.pps * 1.0, y)
        self.assertAlmostEqual(clip.duration, 3.0, delta=0.1)
        start_x = canvas.x_of(clip.start) + 3
        before_in, before_start = clip.source_in, clip.start
        self.drag(canvas, start_x, y, start_x + canvas.pps * 0.5, y)
        self.assertAlmostEqual(clip.start - before_start, 0.5, delta=0.1)
        self.assertAlmostEqual(clip.source_in - before_in, 0.5, delta=0.1)  # the file position moved with it

        # split at the playhead with the S key
        session.player.seek(clip.start + 1.0)
        canvas.setFocus()
        QTest.keyClick(canvas, Qt.Key.Key_S)
        self.assertEqual(len(project.tracks[0].clips), 2)
        left, right = sorted(project.tracks[0].clips, key=lambda c: c.start)
        self.assertAlmostEqual(right.start, left.end, places=6)

        # delete the selected clip with the Delete key, then undo and redo with Ctrl+Z / Ctrl+Y
        session.select(right.id)
        QTest.keyClick(canvas, Qt.Key.Key_Delete)
        self.assertEqual(len(project.tracks[0].clips), 1)
        QTest.keyClick(editor, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
        self.assertEqual(len(project.tracks[0].clips), 2)
        QTest.keyClick(editor, Qt.Key.Key_Y, Qt.KeyboardModifier.ControlModifier)
        self.assertEqual(len(project.tracks[0].clips), 1)

        # the project was saved to disk after every edit
        self.assertEqual(len(storage.load_project(project.id).tracks[0].clips), 1)
        editor.close()

    def test_keyframes_in_the_effect_controls_and_timeline(self):
        editor = self.make_editor()
        session, canvas = editor.session, self.timeline(editor)
        project = session.project
        solid = Clip("solid", 0.0, 4.0, color="#7c6cff")
        project.tracks[0].clips.append(solid)
        session.commit()
        session.select(solid.id)

        from cceditz.ui.effect_controls import EffectControls
        controls = editor.findChild(EffectControls)
        opacity = controls.rows["opacity"]

        session.player.seek(0.0)
        opacity.stopwatch.click()                       # animate: key at 0 with value 100
        self.assertEqual(len(solid.transform.opacity.keys), 1)
        session.player.seek(2.0)
        opacity.spin.setFocus()
        opacity.spin.setValue(0)                        # sets a key at 2 s
        self.assertEqual([round(k.time, 2) for k in solid.transform.opacity.keys], [0.0, 2.0])
        session.player.seek(1.0)
        self.assertAlmostEqual(opacity.spin.value(), 50, delta=1)  # interpolated

        # navigator buttons jump between keys
        opacity.next.click()
        self.assertAlmostEqual(session.player.time, 2.0, places=2)
        opacity.prev.click()
        self.assertAlmostEqual(session.player.time, 0.0, places=2)

        # drag the second key in the timeline's keyframe row 0.5 s to the right
        pump(0.1)
        row_y = canvas._keys_top() + 12
        key_x = canvas.x_of(2.0)
        self.drag(canvas, key_x, row_y, key_x + canvas.pps * 0.5, row_y)
        self.assertAlmostEqual(solid.transform.opacity.keys[1].time, 2.5, delta=0.05)

        # F9 makes the selected key ease, Delete removes it
        QTest.keyClick(canvas, Qt.Key.Key_F9)
        self.assertEqual(solid.transform.opacity.keys[1].ease, "ease")
        QTest.keyClick(canvas, Qt.Key.Key_Delete)
        self.assertEqual(len(solid.transform.opacity.keys), 1)
        self.assertEqual(len(project.tracks[0].clips), 1)  # the clip itself stays
        editor.close()

    def test_screenshot_of_a_busy_project(self):
        editor = self.make_editor()
        session = editor.session
        project = session.project
        from cceditz.ui.media_browser import MediaBrowser
        editor.findChild(MediaBrowser).import_files([self.video])
        pump(0.8)
        asset = project.assets[0]
        for lane, start in ((2, 0.0), (2, 4.0), (3, 1.0)):
            project.tracks[lane].clips.append(Clip("media", start, 4.0, asset_id=asset.id))
        solid = Clip("solid", 1.0, 5.0, color="#7c6cff")
        solid.transform.opacity = Prop(100, [Key(0, 100), Key(2.0, 20, "ease"), Key(4.0, 80)])
        solid.transform.scale = Prop(60)
        project.tracks[0].clips.append(solid)
        session.commit()
        session.select(solid.id)
        session.player.seek(2.0)
        pump(1.2)
        shot(editor, "editor.png")
        self.assertFalse(editor.session.player.image().isNull())
        from cceditz.ui.effect_controls import EffectControls
        # at 2.0 s the solid is 1.0 s into the clip: 100 -> 20 is 60 % of the way there
        self.assertAlmostEqual(editor.findChild(EffectControls).rows["opacity"].spin.value(), 60.0, places=1)
        editor.close()


class WindowShotTests(unittest.TestCase):
    def test_other_windows_open(self):
        from cceditz.ui.dialogs import CompositionDialog, ExportDialog
        from cceditz.ui.projects import ProjectsWindow
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            os.environ["APPDATA"] = folder
            storage.create_project("My first video")
            storage.create_project("Holiday 2026")
            projects = ProjectsWindow()
            projects.show()
            projects.list.setCurrentRow(0)
            pump(0.2)
            self.assertEqual(projects.list.count(), 2)
            shot(projects, "projects.png")

            editor = EditorWindow(storage.create_project("Dialogs"))
            for dialog_class, name in ((CompositionDialog, "composition.png"), (ExportDialog, "export.png")):
                dialog = dialog_class(editor.session, editor)
                dialog.show()
                pump(0.2)
                shot(dialog, name)
                dialog.close()
            editor.close()
            projects.close()


if __name__ == "__main__":
    unittest.main()
