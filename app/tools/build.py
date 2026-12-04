"""Builds the packaged app (run with the project's Python):  python tools/build.py

Needs PyInstaller (installed on demand). ffmpeg and ffprobe are taken from CCEDITZ_FFMPEG or the PATH and travel with
the app, so they must be self-contained (static) builds: the app is copied to other computers.
  Windows: dist/CCEditz/ with CCEditz.exe and an `ffmpeg` folder.
  macOS:   dist/CCEditz.app (ffmpeg inside the bundle) and dist/CCEditz.dmg to hand out."""

import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DIST, BUILD = ROOT / "dist", ROOT / "build"
MAC = sys.platform == "darwin"
EXE = ".exe" if sys.platform == "win32" else ""
EXCLUDES = ["PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.QtWebEngineQuick", "PySide6.QtPdf", "PySide6.QtPdfWidgets",
            "PySide6.QtQml", "PySide6.QtQuick", "PySide6.QtQuickWidgets", "PySide6.Qt3DCore", "PySide6.QtCharts", "PySide6.QtDataVisualization",
            "PySide6.QtBluetooth", "PySide6.QtSensors", "PySide6.QtSql", "PySide6.QtTest", "PySide6.QtDesigner", "PySide6.QtHelp",
            "PySide6.QtNetworkAuth", "PySide6.QtLocation", "PySide6.QtPositioning", "PySide6.QtRemoteObjects", "PySide6.QtSerialPort",
            "PySide6.QtWebChannel", "PySide6.QtWebSockets", "PySide6.QtNfc", "PySide6.QtSvgWidgets", "PySide6.QtOpenGL",
            "PySide6.QtOpenGLWidgets", "tkinter", "matplotlib", "IPython", "pytest"]


def tool(name: str) -> Path:
    name += EXE
    folder = os.environ.get("CCEDITZ_FFMPEG")
    found = shutil.which(str(Path(folder) / name)) if folder else None
    found = found or shutil.which(name)
    if not found:
        sys.exit(f"{name} was not found. Put a static ffmpeg build on the PATH or set CCEDITZ_FFMPEG to its folder.")
    return Path(found)


def main() -> None:
    py = sys.executable
    try:
        import PyInstaller  # noqa: F401
    except ImportError:
        subprocess.run([py, "-m", "pip", "install", "--quiet", "pyinstaller"], check=True)
    if MAC:  # PyInstaller needs Pillow to turn the .ico into the .icns of a Mac app
        subprocess.run([py, "-m", "pip", "install", "--quiet", "pillow"], check=True)
    icon = BUILD / "cceditz.ico"
    BUILD.mkdir(exist_ok=True)
    env = {**os.environ, "QT_QPA_PLATFORM": "offscreen"}
    subprocess.run([py, str(ROOT / "tools" / "make_icon.py"), str(icon)], check=True, env=env, cwd=ROOT)

    shutil.rmtree(DIST / "CCEditz", ignore_errors=True)
    shutil.rmtree(DIST / "CCEditz.app", ignore_errors=True)
    command = [py, "-m", "PyInstaller", "--noconfirm", "--clean", "--windowed", "--name", "CCEditz", "--icon", str(icon),
               "--distpath", str(DIST), "--workpath", str(BUILD / "pyinstaller"), "--specpath", str(BUILD),
               "--paths", str(ROOT),
               "--add-data", f"{ROOT / 'cceditz' / 'ui' / 'check.svg'}{os.pathsep}cceditz/ui",
               "--add-data", f"{ROOT / 'cceditz' / 'ui' / 'fonts'}{os.pathsep}cceditz/ui/fonts",
               "--collect-all", "onnxruntime", "--collect-all", "faster_whisper", "--collect-all", "ctranslate2",
               "--collect-all", "yt_dlp", "--collect-submodules", "cceditz",
               "--hidden-import", "PySide6.QtMultimedia"]
    if MAC:  # ffmpeg goes inside the bundle, so the app is signed as one piece; ffmpeg.find_tool looks in _MEIPASS/ffmpeg
        command += ["--osx-bundle-identifier", "app.cceditz.editor"]
        for name in ("ffmpeg", "ffprobe"):
            command += ["--add-binary", f"{tool(name)}{os.pathsep}ffmpeg"]
    for module in EXCLUDES:
        command += ["--exclude-module", module]
    command.append(str(ROOT / "tools" / "launcher.py"))
    subprocess.run(command, check=True, cwd=ROOT)

    if MAC:
        make_dmg(DIST / "CCEditz.app", DIST / "CCEditz.dmg")
        return
    app = DIST / "CCEditz"
    beside = app / "ffmpeg"
    beside.mkdir(exist_ok=True)
    for name in ("ffmpeg", "ffprobe"):
        shutil.copy2(tool(name), beside / (name + EXE))
    size = sum(f.stat().st_size for f in app.rglob("*") if f.is_file()) / 1e6
    print(f"\nBuilt {app / ('CCEditz' + EXE)}  ({size:.0f} MB in total)")


def make_dmg(app: Path, dmg: Path) -> None:
    """A disk image with the app and a link to /Applications: open it and drag the app onto the link to install."""
    stage = BUILD / "dmg"
    shutil.rmtree(stage, ignore_errors=True)
    stage.mkdir(parents=True)
    subprocess.run(["ditto", str(app), str(stage / app.name)], check=True)
    (stage / "Applications").symlink_to("/Applications")
    dmg.unlink(missing_ok=True)
    subprocess.run(["hdiutil", "create", "-volname", "CCEditz", "-srcfolder", str(stage), "-ov", "-format", "UDZO", str(dmg)],
                   check=True)
    print(f"\nBuilt {app} and {dmg}  ({dmg.stat().st_size / 1e6:.0f} MB)")


if __name__ == "__main__":
    main()
