"""Where CCEditz keeps its own files (projects, models, downloads), on every operating system."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path


def app_dir(*parts: str) -> Path:
    """A folder inside CCEditz's data folder, created if needed:
    Windows  %APPDATA%\\CCEditz,  macOS  ~/Library/Application Support/CCEditz,  Linux  ~/.config/CCEditz.
    APPDATA wins on every system when it is set (the tests point it at a temporary folder)."""
    base = os.environ.get("APPDATA")
    if not base:
        if sys.platform == "darwin":
            base = str(Path.home() / "Library" / "Application Support")
        else:
            base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    folder = Path(base, "CCEditz", *parts)
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def reveal(path: str) -> None:
    """Shows a file in the system's file manager (Explorer, Finder, or the folder on Linux)."""
    if sys.platform == "win32":
        subprocess.Popen(["explorer", "/select,", os.path.normpath(path)])
    elif sys.platform == "darwin":
        subprocess.Popen(["open", "-R", path])
    else:
        subprocess.Popen(["xdg-open", str(Path(path).parent)])


FFMPEG_HINT = ("brew install ffmpeg" if sys.platform == "darwin"
               else "winget install Gyan.FFmpeg" if sys.platform == "win32"
               else "sudo apt install ffmpeg")
