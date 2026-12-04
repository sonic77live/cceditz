"""Starts the editor:  python -m cceditz"""

from __future__ import annotations

import sys

from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QMessageBox

from . import ffmpeg
from .paths import FFMPEG_HINT
from .ui.editor import EditorWindow, LogoTile
from .ui.projects import ProjectsWindow
from .ui.theme import apply_theme


def main() -> int:
    if len(sys.argv) > 1 and sys.argv[1] == "--segment":  # a render worker of a parallel export (see export.py)
        from .segment import main as run_segment
        return run_segment(sys.argv[2:])
    if sys.platform == "win32":  # its own taskbar identity, so the icon is not grouped with Python
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("CCEditz.Editor")
    app = QApplication(sys.argv)
    app.setApplicationName("CCEditz")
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
    projects.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
