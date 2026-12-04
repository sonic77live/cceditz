"""Starts the editor:  python -m cceditz"""

from __future__ import annotations

import sys

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices, QIcon
from PySide6.QtWidgets import QApplication, QMessageBox

from . import ffmpeg
from . import updates
from .paths import FFMPEG_HINT
from .ui.job import Job
from .ui.editor import EditorWindow, LogoTile
from .ui.projects import ProjectsWindow
from .ui.theme import apply_theme
from .version import VERSION


def main() -> int:
    if len(sys.argv) > 1 and sys.argv[1] == "--segment":  # a render worker of a parallel export (see export.py)
        from .segment import main as run_segment
        return run_segment(sys.argv[2:])
    if sys.platform == "win32":  # its own taskbar identity, so the icon is not grouped with Python
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("CCEditz.Editor")
    app = QApplication(sys.argv)
    app.setApplicationName("CCEditz")
    app.setApplicationVersion(VERSION)
    apply_theme(app)
    app.setWindowIcon(QIcon(LogoTile(256).grab()))

    if not ffmpeg.ffmpeg_available():
        QMessageBox.critical(None, "CCEditz", "CCEditz needs ffmpeg and ffprobe.\n\nInstall them (for example with "
                             f"'{FFMPEG_HINT}') and start the app again.")
        return 1

    projects = ProjectsWindow()
    editors: list[EditorWindow] = []

    def open_project(project) -> None:
        editor = EditorWindow(project)
        editors.append(editor)
        editor.back.connect(editor.close)
        editor.closed.connect(lambda: (editors.remove(editor) if editor in editors else None, projects.refresh(), projects.show()))
        if projects.pending_start == "beats":  # auto edit: the beat tools are where it starts
            editor.right_tabs.setCurrentWidget(editor.beats_panel)
        elif projects.pending_start == "youtube":
            editor.rail_buttons[1].click()
        projects.pending_start = ""
        projects.hide()
        editor.show()

    projects.open_project.connect(open_project)
    if updates.parse(VERSION):
        projects.setWindowTitle(f"CCEditz {VERSION}")
    projects.show()
    checker = Job(lambda report: updates.check())  # in the background, so a slow network never holds up the start
    checker.done.connect(lambda release: release and offer_update(QApplication.activeWindow() or projects, release))
    checker.start()
    return app.exec()


def offer_update(parent, release: dict) -> None:
    """Tells about a newer version; "Download" opens its GitHub page (installing it keeps all projects)."""
    box = QMessageBox(parent)
    box.setWindowTitle("Update available")
    box.setIcon(QMessageBox.Icon.Information)
    box.setText(f"CCEditz {release['version']} is available. You have {VERSION}.")
    box.setInformativeText("Download it and install it over this version. Your projects are kept.")
    download = box.addButton("Download", QMessageBox.ButtonRole.AcceptRole)
    box.addButton("Later", QMessageBox.ButtonRole.RejectRole)
    box.setDefaultButton(download)
    box.exec()
    if box.clickedButton() is download:
        QDesktopServices.openUrl(QUrl(release["url"]))


if __name__ == "__main__":
    raise SystemExit(main())
