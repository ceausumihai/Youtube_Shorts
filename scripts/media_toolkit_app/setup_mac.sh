#!/bin/bash
set -e
PROJECT_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$PROJECT_DIR"
if ! command -v brew >/dev/null 2>&1; then
  echo "Homebrew is required: https://brew.sh"
  exit 1
fi
brew install python ffmpeg tcl-tk
PYTHON="$(command -v python3)"
if ! "$PYTHON" -c 'import tkinter' >/dev/null 2>&1; then
  echo "Tkinter is unavailable in $PYTHON. Install the matching Homebrew python-tk package, then rerun."
  exit 1
fi
"$PYTHON" -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -c 'import tkinterdnd2, whisper; print("Dependencies OK")'
ffmpeg -version | head -1
