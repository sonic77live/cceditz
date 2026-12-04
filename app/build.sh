#!/bin/sh
# Builds the Mac app: dist/CCEditz.app and dist/CCEditz.dmg. Needs a static ffmpeg + ffprobe on the PATH or in
# CCEDITZ_FFMPEG (Homebrew's ffmpeg depends on other Homebrew libraries and would not work on other Macs).
cd "$(dirname "$0")" || exit 1
[ -x .venv/bin/python ] || ./setup.sh || exit 1
exec .venv/bin/python tools/build.py
