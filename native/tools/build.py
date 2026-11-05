"""Builds the packaged app into dist/CCEditz/ (run with the project's Python):  python tools/build.py

Needs PyInstaller (installed on demand). The result is a folder with CCEditz.exe; ffmpeg and ffprobe are copied into
its `ffmpeg` folder, taken from the PATH or from CCEDITZ_FFMPEG."""

import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DIST, BUILD = ROOT / "dist", ROOT / "build"
EXCLUDES = ["PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.QtWebEngineQuick", "PySide6.QtPdf", "PySide6.QtPdfWidgets",
            "PySide6.QtQml", "PySide6.QtQuick", "PySide6.QtQuickWidgets", "PySide6.Qt3DCore", "PySide6.QtCharts", "PySide6.QtDataVisualization",
            "PySide6.QtBluetooth", "PySide6.QtSensors", "PySide6.QtSql", "PySide6.QtTest", "PySide6.QtDesigner", "PySide6.QtHelp",
            "PySide6.QtNetworkAuth", "PySide6.QtLocation", "PySide6.QtPositioning", "PySide6.QtRemoteObjects", "PySide6.QtSerialPort",
            "PySide6.QtWebChannel", "PySide6.QtWebSockets", "PySide6.QtNfc", "PySide6.QtSvgWidgets", "PySide6.QtOpenGL",
            "PySide6.QtOpenGLWidgets", "tkinter", "matplotlib", "IPython", "pytest"]


def tool(name: str) -> Path:
    folder = os.environ.get("CCEDITZ_FFMPEG")
    found = shutil.which(str(Path(folder) / name)) if folder else None
    found = found or shutil.which(name)
    if not found:
        sys.exit(f"{name} was not found. Install ffmpeg (winget install Gyan.FFmpeg) or set CCEDITZ_FFMPEG.")
    return Path(found)


def main() -> None:
    py = sys.executable
    try:
        import PyInstaller  # noqa: F401
    except ImportError:
        subprocess.run([py, "-m", "pip", "install", "--quiet", "pyinstaller"], check=True)
    icon = BUILD / "cceditz.ico"
    BUILD.mkdir(exist_ok=True)
    env = {**os.environ, "QT_QPA_PLATFORM": "offscreen"}
    subprocess.run([py, str(ROOT / "tools" / "make_icon.py"), str(icon)], check=True, env=env, cwd=ROOT)

    shutil.rmtree(DIST / "CCEditz", ignore_errors=True)
    command = [py, "-m", "PyInstaller", "--noconfirm", "--clean", "--windowed", "--name", "CCEditz", "--icon", str(icon),
               "--distpath", str(DIST), "--workpath", str(BUILD / "pyinstaller"), "--specpath", str(BUILD),
               "--paths", str(ROOT),
               "--add-data", f"{ROOT / 'cceditz' / 'ui' / 'check.svg'}{os.pathsep}cceditz/ui",
               "--collect-all", "onnxruntime", "--collect-all", "faster_whisper", "--collect-all", "ctranslate2",
               "--collect-all", "yt_dlp", "--collect-submodules", "cceditz",
               "--hidden-import", "PySide6.QtMultimedia"]
    for module in EXCLUDES:
        command += ["--exclude-module", module]
    command.append(str(ROOT / "tools" / "launcher.py"))
    subprocess.run(command, check=True, cwd=ROOT)

    app = DIST / "CCEditz"
    beside = app / "ffmpeg"
    beside.mkdir(exist_ok=True)
    for name in ("ffmpeg.exe", "ffprobe.exe"):
        shutil.copy2(tool(name), beside / name)
    size = sum(f.stat().st_size for f in app.rglob("*") if f.is_file()) / 1e6
    print(f"\nBuilt {app / 'CCEditz.exe'}  ({size:.0f} MB in total)")


if __name__ == "__main__":
    main()
