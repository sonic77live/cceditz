import os
import subprocess
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from cceditz import ffmpeg
from cceditz.export import Exporter
from cceditz.model import Clip, Key, Project, Prop

app = QApplication.instance() or QApplication([])


class ExportTests(unittest.TestCase):
    def test_export_video_solid_and_sound(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            source = str(Path(folder) / "src.mp4")
            subprocess.run(
                [ffmpeg.find_tool("ffmpeg"), "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=30:duration=2",
                 "-f", "lavfi", "-i", "sine=frequency=440:duration=2", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", source],
                check=True)
            project = Project(name="e", width=640, height=360)
            asset = ffmpeg.probe(source)
            project.assets.append(asset)
            project.tracks[1].clips.append(Clip("media", 0.0, 2.0, asset_id=asset.id))
            solid = Clip("solid", 0.5, 1.0, color="#ff0000")
            solid.transform.opacity = Prop(100, [Key(0, 100), Key(1.0, 0)])
            project.tracks[0].clips.append(solid)

            out = str(Path(folder) / "out.mp4")
            exporter = Exporter(project, out, 180, "Fast")
            results = []
            exporter.finished_ok.connect(lambda p: results.append(("ok", p)))
            exporter.failed.connect(lambda m: results.append(("failed", m)))
            exporter.start()
            exporter.wait(120000)
            app.processEvents()
            self.assertEqual(results, [("ok", out)], results)

            info = ffmpeg.probe(out)
            self.assertEqual((info.width, info.height), (320, 180))
            self.assertAlmostEqual(info.duration, 2.0, delta=0.15)
            self.assertTrue(info.has_audio)

            # the red solid at its full opacity is visible at 0.5 s, gone by 1.5 s
            def red_at(t):
                data = ffmpeg.grab_frame(out, t, 32, 18)
                px = data[(9 * 32 + 16) * 4: (9 * 32 + 16) * 4 + 4]  # bgr0 at the middle
                return px[2] - px[0]  # red minus blue
            self.assertGreater(red_at(0.55), 100)
            self.assertLess(red_at(1.8), 100)


    def test_other_codecs_single_and_parallel(self):
        project = Project(name="c", width=640, height=360, fps=30)
        project.tracks[0].clips.append(Clip("solid", 0.0, 2.0, color="#ff3300"))
        for codec, ext, expected in (("H.265", ".mp4", "hevc"), ("ProRes", ".mov", "prores")):
            for workers in (1, 2):
                with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
                    out = str(Path(folder) / f"out{ext}")
                    exporter = Exporter(project, out, 180, "Fast", workers=workers, codec=codec)
                    results = []
                    exporter.finished_ok.connect(lambda p: results.append("ok"))
                    exporter.failed.connect(lambda m: results.append(m))
                    exporter.start()
                    exporter.wait(180000)
                    app.processEvents()
                    self.assertEqual(results, ["ok"], (codec, workers, results))
                    name = subprocess.run([ffmpeg.find_tool("ffprobe"), "-v", "error", "-select_streams", "v:0", "-show_entries",
                                           "stream=codec_name", "-of", "csv=p=0", out], capture_output=True, text=True).stdout.strip()
                    self.assertEqual(name, expected)
                    self.assertAlmostEqual(ffmpeg.probe(out).duration, 2.0, delta=0.2)

    def test_the_export_dialog_follows_the_format(self):
        import tempfile as _t

        from cceditz import storage
        from cceditz.ui.dialogs import ExportDialog
        from cceditz.session import Session

        with _t.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            os.environ["APPDATA"] = folder
            session = Session(storage.create_project("Fmt"))
            dialog = ExportDialog(session)
            dialog.path_edit.setText(str(Path(folder) / "video.mp4"))
            dialog.codec.setCurrentIndex(dialog.codec.findData("ProRes"))
            self.assertTrue(dialog.path_edit.text().endswith(".mov"))
            dialog.codec.setCurrentIndex(dialog.codec.findData("H.265"))
            self.assertTrue(dialog.path_edit.text().endswith(".mp4"))
            session.close()


if __name__ == "__main__":
    unittest.main()
