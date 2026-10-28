# Transcript Extractor — macOS App

A macOS GUI around the existing `auto_shorts.py` transcription pipeline
(the same logic used by `--transcript-only`), for example:

```bash
python auto_shorts.py --local-video "/path/to/video.mp4" --transcript-only
```

## Features

- Drag and drop one or more video or audio files into the window
  (MP4, MOV, M4V, MKV, AVI, WEBM, MP3, WAV, M4A).
- Choose the Whisper model size (`tiny` / `base` / `small` / `medium` / `large`).
- Extracts audio with FFmpeg and transcribes it with Whisper, exactly like
  `auto_shorts.py --transcript-only`.
- Saves the transcript beside the source file as both:
  - `OriginalName_transcript.json` (list of `{start, end, text}`, same format
    as `_auto_shorts_work/transcript.json`, ready to feed back into
    `auto_shorts.py --clips-json`)
  - `OriginalName_transcript.txt` (human-readable, with `HH:MM:SS` timestamps)
- Does not overwrite an existing output; it creates `_transcript_1`, `_transcript_2`, etc.
- Shows the real Whisper/FFmpeg output in an in-app **Transcription log**.
- Saves a `.transcript_extractor.log` beside the first source file for troubleshooting.
- Includes **Open Output Folder** and **Open log file** buttons.
- Works when launched from Finder because the GUI discovers an absolute
  FFmpeg path and the GUI imports `auto_shorts.py` directly instead of
  spawning `python3`, avoiding interpreter/venv mismatches.

## Setup on a new Mac

Run:

```bash
./setup_mac.sh
```

Activate the venv and test:

```bash
source .venv/bin/activate
python TranscriptExtractorApp.py
```

Build the app:

```bash
./build_mac.sh
```

The app will be created at:

```text
dist/Transcript Extractor.app
```

## Expected input/output

Example source:

```text
/Users/me/Videos/Vacation.mp4
```

With model `base`, the app produces:

```text
/Users/me/Videos/Vacation_transcript.json
/Users/me/Videos/Vacation_transcript.txt
```

The `.json` file can be handed to a free AI to pick Shorts segments, then
fed back into `auto_shorts.py` with `--clips-json`, mirroring the manual
two-step workflow described in `auto_shorts.py`.
