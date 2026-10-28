#!/bin/bash
set -e
PROJECT_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$PROJECT_DIR"
source .venv/bin/activate
rm -rf build dist "Transcript Extractor.spec"
pyinstaller \
  --windowed \
  --clean \
  --noconfirm \
  --name "Transcript Extractor" \
  --collect-all tkinterdnd2 \
  --collect-all whisper \
  --collect-data whisper \
  TranscriptExtractorApp.py
printf '\nBuilt: %s\n' "$PROJECT_DIR/dist/Transcript Extractor.app"
