#!/bin/sh
# One-time setup on macOS / Linux: creates a private Python environment and installs the editor's libraries.
cd "$(dirname "$0")" || exit 1
python3 -m venv .venv && .venv/bin/python -m pip install --quiet -r requirements.txt || {
    echo "Setup failed. Make sure Python 3.10 or newer is installed (macOS: brew install python)."
    exit 1
}
command -v ffmpeg >/dev/null || echo "Also install ffmpeg (macOS: brew install ffmpeg)."
echo "Done. Start the editor with ./run.sh"
