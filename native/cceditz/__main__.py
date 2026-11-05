"""Starts the editor:  python -m cceditz"""

from __future__ import annotations

import sys

from PySide6.QtWidgets import QApplication, QMessageBox

from . import ffmpeg
from .ui.editor import EditorWindow
from .ui.projects import ProjectsWindow
from .ui.theme import apply_theme


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("CCEditz")
    apply_theme(app)

    if not ffmpeg.ffmpeg_available():
        QMessageBox.critical(None, "CCEditz", "CCEditz needs ffmpeg and ffprobe.\n\nInstall them (for example with "
                             "'winget install Gyan.FFmpeg') and start the app again.")
        return 1

    projects = ProjectsWindow()
    editors: list[EditorWindow] = []

    def open_project(project) -> None:
        editor = EditorWindow(project)
        editors.append(editor)
        editor.back.connect(editor.close)
        editor.closed.connect(lambda: (editors.remove(editor) if editor in editors else None, projects.refresh(), projects.show()))
        projects.hide()
        editor.show()

    projects.open_project.connect(open_project)
    projects.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
