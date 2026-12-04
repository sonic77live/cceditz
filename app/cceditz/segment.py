"""One worker of a parallel export:  python -m cceditz.segment <project.json> <out.mp4> <height> <first> <last> <preset> <crf>

Draws and encodes the frames first .. last-1 of the project (without sound) and prints how many are done."""

from __future__ import annotations

import json
import subprocess
import sys
import traceback
from pathlib import Path

from PySide6.QtGui import QGuiApplication

from . import ffmpeg
from .export import FrameRenderer, encoder_command, export_size
from .model import Project


def main(argv: list[str]) -> int:
    project_file, out, height, first, last, preset, crf, *rest = argv
    codec = rest[0] if rest else "H.264"
    app = QGuiApplication([])  # (fonts and painting need it)
    from .ui.theme import load_fonts
    load_fonts()  # the same fonts as the app, so every worker draws text exactly like the preview
    project = Project.from_dict(json.loads(Path(project_file).read_text(encoding="utf-8")))
    size = export_size(project, int(height))
    process = subprocess.Popen(encoder_command(size, project.fps, preset, crf, out, codec), stdin=subprocess.PIPE,
                               stderr=subprocess.PIPE, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    renderer = FrameRenderer(project, size)
    failure = ""
    try:
        for n in range(int(first), int(last)):
            image = renderer.frame(n)  # (kept in a variable: the bytes written point into the image)
            process.stdin.write(image.constBits())
            if (n - int(first)) % 4 == 3:
                print(n - int(first) + 1, flush=True)
    except Exception:  # (also a broken pipe: the encoder stopped)
        failure = traceback.format_exc()
    finally:
        renderer.close()
        try:
            process.stdin.close()  # the encoder only finishes once its input ends
        except Exception:
            pass
    try:
        process.wait(timeout=120)
    except subprocess.TimeoutExpired:
        process.kill()
        failure = failure or "The encoder did not finish."
    if failure:
        sys.stderr.write(failure)
        return 1
    if process.returncode != 0:
        sys.stderr.write((process.stderr.read() or b"").decode(errors="replace"))
        return 1
    print(int(last) - int(first), flush=True)
    del app
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
