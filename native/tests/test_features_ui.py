"""Drives the new panels (Beats, Captions, YouTube, text and speed controls) through the real interface, offscreen."""

import os
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from cceditz import captions, ffmpeg, storage
from cceditz import edit_ops as ops
from cceditz.model import Clip
from cceditz.ui.editor import EditorWindow
from cceditz.ui.theme import apply_theme
from tests.test_features import make_clicks

app = QApplication.instance() or QApplication([])
apply_theme(app)
SHOTS = os.environ.get("CCEDITZ_SHOTS")


def shot(widget, name):
    if SHOTS:
        Path(SHOTS).mkdir(parents=True, exist_ok=True)
        widget.grab().save(str(Path(SHOTS) / name))


def pump(seconds=0.3):
    end = time.time() + seconds
    while time.time() < end:
        app.processEvents()
        time.sleep(0.01)


def wait_for(condition, seconds=30):
    end = time.time() + seconds
    while time.time() < end:
        app.processEvents()
        if condition():
            return True
        time.sleep(0.02)
    return False


class NewPanelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        os.environ["APPDATA"] = cls.dir.name
        cls.video = str(Path(cls.dir.name) / "clip.mp4")
        cls.song = str(Path(cls.dir.name) / "song.wav")
        subprocess.run([ffmpeg.find_tool("ffmpeg"), "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=1280x720:rate=30:duration=12",
                        "-f", "lavfi", "-i", "sine=frequency=330:duration=12", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
                        "-shortest", cls.video], check=True)
        make_clicks(cls.song, 140, 0.25, 20)

    @classmethod
    def tearDownClass(cls):
        cls.dir.cleanup()

    def editor(self):
        editor = EditorWindow(storage.create_project("New panels"))
        editor.show()
        editor.media.import_files([self.video, self.song])
        pump(0.3)
        return editor

    def test_beat_sync_workflow(self):
        editor = self.editor()
        s = editor.session
        project = s.project
        video = next(a for a in project.assets if a.kind == "video")
        song = next(a for a in project.assets if a.kind == "audio")
        s.project.tracks[0].clips.append(Clip("media", 0.0, 8.0, asset_id=video.id))
        music = Clip("media", 0.0, 12.0, asset_id=song.id)
        s.project.tracks[3].clips.append(music)
        s.commit()

        panel = editor.right_tabs.widget(4)
        editor.right_tabs.setCurrentIndex(4)
        panel.source.setCurrentIndex(panel.source.findData(song.id))
        self.assertTrue(panel.analyze_button.isEnabled())
        panel.analyze()
        self.assertTrue(wait_for(lambda: bool(song.beats)), "the beats were not found")
        self.assertAlmostEqual(song.bpm, 140.0, delta=0.3)
        pump(0.2)
        self.assertIn("140", panel.status.text())
        self.assertGreater(len(ops.project_beats(project)), 20)

        # the timeline paints the beat lines and the whole thing still draws
        pump(0.2)
        shot(editor, "beats.png")

        # cut the video on every second beat
        s.select(project.tracks[0].clips[0].id)
        self.assertTrue(panel.cut_button.isEnabled())
        panel.every.setValue(2)
        panel._cut_selected()
        self.assertGreater(len(project.tracks[0].clips), 5)
        # undo brings the single clip back
        s.undo()
        self.assertEqual(len(project.tracks[0].clips), 1)

        # half time halves the beats (undo restored copies of the project objects: look the song up again)
        song = project.asset(song.id)
        music = project.find_clip(music.id)
        count = len(song.beats)
        self.assertGreater(count, 40)
        panel._rebuild_sources()
        panel.source.setCurrentIndex(panel.source.findData(song.id))
        panel._rework(__import__("cceditz.beats", fromlist=["half_time"]).half_time)
        self.assertAlmostEqual(len(song.beats), count / 2, delta=1)

        # lock the tempo of the music clip to the frame grid
        s.select(music.id)
        panel._lock_tempo()
        self.assertFalse(music.transform.speed.keys)
        self.assertNotAlmostEqual(music.transform.speed.value, 100.0, places=2)
        editor.close()

    def test_captions_panel_builds_animated_text_clips(self):
        editor = self.editor()
        s = editor.session
        video = next(a for a in s.project.assets if a.kind == "video")
        clip = Clip("media", 1.0, 10.0, asset_id=video.id)
        s.project.tracks[2].clips.append(clip)
        s.commit()
        panel = editor.right_tabs.widget(3)
        editor.right_tabs.setCurrentIndex(3)
        pump(0.1)
        self.assertEqual(panel.source.currentData(), clip.id)
        words = [captions.Word(w, 0.3 + i * 0.5, 0.7 + i * 0.5) for i, w in enumerate("never gonna give you up".split())]
        panel._heard(clip.id, words)
        texts = [c for c in s.project.clips() if c.type == "text"]
        self.assertEqual([c.text for c in sorted(texts, key=lambda c: c.start)], ["never", "gonna", "give", "you", "up"])
        self.assertTrue(panel.remove.isEnabled())
        self.assertTrue(all(c.style.bg_color == "#000000" for c in texts))  # the default look is the clean subtitle plate

        # editing one caption in the effect controls restyles them all
        editor.right_tabs.setCurrentIndex(1)
        s.select(texts[0].id)
        pump(0.1)
        text_panel = editor.right_tabs.widget(1)
        self.assertTrue(text_panel.scroll.isVisibleTo(text_panel))
        text_panel._fields["size"][1].spin.setValue(77)
        self.assertTrue(all(abs(c.style.size - 77) < 0.1 for c in texts))
        text_panel.group_box.setChecked(False)
        text_panel.text_edit.setPlainText("fixed")
        self.assertEqual(texts[0].text, "fixed")
        self.assertEqual(texts[1].text, "gonna")

        # the intro preset works on a single clip
        editor.right_tabs.widget(0)._apply_intro()
        s.player.seek(texts[0].start + 0.05)
        pump(0.2)
        shot(editor, "captions.png")

        # rebuilding replaces the captions instead of adding more
        editor.right_tabs.setCurrentIndex(3)
        panel.words.setValue(2)
        panel._rebuild()
        self.assertEqual(len([c for c in s.project.clips() if c.type == "text"]), 3)
        panel._remove()
        self.assertEqual(len([c for c in s.project.clips() if c.type == "text"]), 0)
        editor.close()

    def test_speed_controls(self):
        editor = self.editor()
        s = editor.session
        video = next(a for a in s.project.assets if a.kind == "video")
        clip = Clip("media", 0.0, 6.0, asset_id=video.id)
        s.project.tracks[1].clips.append(clip)
        s.commit()
        s.select(clip.id)
        pump(0.1)
        controls = editor.right_tabs.widget(0)
        self.assertTrue(controls.rows["speed"].isVisibleTo(controls))
        controls.rows["speed"].spin.setValue(200)
        self.assertEqual(clip.transform.speed.value, 200)
        self.assertAlmostEqual(clip.duration, 6.0)   # 12 s of file are plenty for 6 s at 200 %
        controls.rows["speed"].spin.setValue(400)
        self.assertLessEqual(clip.duration, 3.0 + 1 / 30)  # 12 s of file last only 3 s at 400 %
        controls.rows["speed"].spin.setValue(100)

        s.player.seek(2.0)
        controls.ramp_combo.setCurrentText("Slow-mo dip at playhead")
        controls._apply_ramp()
        self.assertTrue(clip.transform.speed.keys)
        pump(0.2)
        shot(editor, "speed.png")
        controls.ramp_combo.setCurrentText("Reset speed")
        controls._apply_ramp()
        self.assertFalse(clip.transform.speed.keys)

        # an unanalyzed project has no beats: the beat effect explains instead of failing
        box_texts = []
        import cceditz.ui.effect_controls as module
        original = module.QMessageBox.information
        module.QMessageBox.information = lambda *a: box_texts.append(a[2])
        try:
            controls._apply_beat_effect()
        finally:
            module.QMessageBox.information = original
        self.assertTrue(box_texts and "beats" in box_texts[0])
        editor.close()

    def test_youtube_panel_searches_and_imports(self):
        from cceditz import youtube
        from cceditz.ui import youtube_panel

        editor = self.editor()
        panel = editor.left_tabs.widget(1)
        editor.left_tabs.setCurrentIndex(1)
        fake = [youtube.Result("a1", "Phonk mix", "Some channel", 125, "https://example.invalid/a1"),
                youtube.Result("b2", "Another one", "Channel two", 3700, "https://example.invalid/b2")]
        original_search, original_thumb, original_download = youtube.search, youtube.fetch_thumbnail, youtube.download
        youtube.search = lambda text: fake
        youtube.fetch_thumbnail = lambda r: None
        downloaded = Path(self.dir.name) / "dl.mp4"
        downloaded.write_bytes(Path(self.video).read_bytes())
        youtube.download = lambda result, audio_only=False, progress=None: (progress and progress(0.5), str(downloaded))[1]
        try:
            panel.query.setText("phonk")
            panel.search()
            self.assertTrue(wait_for(lambda: panel.list.count() == 2))
            self.assertIn("Phonk mix", panel.list.item(0).text())
            self.assertFalse(panel.video_button.isEnabled())
            panel.list.setCurrentRow(0)
            self.assertTrue(panel.video_button.isEnabled())
            before = len(editor.session.project.assets)
            panel.download(False)
            self.assertTrue(wait_for(lambda: len(editor.session.project.assets) == before + 1))
            pump(0.2)
            shot(editor, "youtube.png")
        finally:
            youtube.search, youtube.fetch_thumbnail, youtube.download = original_search, original_thumb, original_download
        editor.close()


if __name__ == "__main__":
    unittest.main()
