#!/bin/bash
set -e
PROJECT_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$PROJECT_DIR"
.venv/bin/pyinstaller \
  --windowed \
  --clean \
  --noconfirm \
  --name "YouTube Shorts Toolkit" \
  --paths "$PROJECT_DIR/../extract_transcript_app" \
  --collect-all tkinterdnd2 \
  --collect-all whisper \
  --collect-all yt_dlp \
  --collect-all yt_dlp_ejs \
  --collect-all truststore \
  media_toolkit.py
printf '\nBuilt: %s\n' "$PROJECT_DIR/dist/YouTube Shorts Toolkit.app"
