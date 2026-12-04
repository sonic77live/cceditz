import os
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from cceditz import updates  # noqa: E402


class VersionTests(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(updates.parse("v1.0.12"), (1, 0, 12))
        self.assertEqual(updates.parse("1.2"), (1, 2))
        self.assertIsNone(updates.parse("dev"))
        self.assertIsNone(updates.parse("1.0.3-beta"))

    def test_is_newer(self):
        self.assertTrue(updates.is_newer("1.0.10", "1.0.9"))  # numbers, not text
        self.assertFalse(updates.is_newer("1.0.9", "1.0.9"))
        self.assertFalse(updates.is_newer("1.0.8", "1.0.9"))
        self.assertFalse(updates.is_newer("1.0.9", "dev"))


class CheckTests(unittest.TestCase):
    release = {"version": "1.0.5", "url": "https://example.invalid/r", "notes": ""}

    def test_newer_release_is_offered(self):
        with mock.patch.object(updates, "latest_release", return_value=self.release):
            self.assertEqual(updates.check("1.0.4"), self.release)
            self.assertIsNone(updates.check("1.0.5"))

    def test_source_copies_never_ask(self):
        with mock.patch.object(updates, "latest_release", side_effect=AssertionError("must not be called")):
            self.assertIsNone(updates.check("dev"))

    def test_offline_is_quiet(self):
        with mock.patch.object(updates, "latest_release", side_effect=OSError("offline")):
            self.assertIsNone(updates.check("1.0.1"))


class MessageTests(unittest.TestCase):
    def test_message_opens_the_release_page(self):
        from PySide6.QtWidgets import QApplication, QMessageBox
        from cceditz import __main__ as entry
        QApplication.instance() or QApplication([])
        shown = {}

        def fake_exec(box):
            shown["text"] = box.text()
            shown["clicked"] = next(b for b in box.buttons() if b.text() == "Download")  # the user clicks Download
            return 0

        with mock.patch.object(QMessageBox, "exec", fake_exec), \
             mock.patch.object(QMessageBox, "clickedButton", lambda box: shown["clicked"]), \
             mock.patch.object(entry.QDesktopServices, "openUrl") as open_url:
            entry.offer_update(None, {"version": "9.9.9", "url": "https://example.invalid/r"})
        self.assertIn("9.9.9", shown["text"])
        self.assertEqual(open_url.call_args[0][0].toString(), "https://example.invalid/r")


if __name__ == "__main__":
    unittest.main()
