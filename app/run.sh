#!/bin/sh
# Starts the editor (macOS / Linux). Run ./setup.sh once first.
cd "$(dirname "$0")" || exit 1
if [ ! -x .venv/bin/python ]; then
    echo "The editor is not set up yet. Run ./setup.sh first."
    exit 1
fi
exec .venv/bin/python -m cceditz "$@"
