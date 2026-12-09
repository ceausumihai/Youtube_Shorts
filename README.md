# YouTube Shorts Toolkit

Scripts to turn a vlog into ready-to-upload YouTube Shorts, plus helper apps
for reframing clips, extracting transcripts, and preparing audio for YouCut.

## Scripts

- [`scripts/media_toolkit_app/`](scripts/media_toolkit_app/README.md) —
  combined macOS app for 9:16 reframing, transcript extraction, and YouCut WAV
  conversion. The individual apps below remain available.
- [`scripts/create_youtube_shorts/`](scripts/create_youtube_shorts/README.md) —
  `auto_shorts.py` takes a video (from YouTube or a local file), transcribes it
  with Whisper, picks the best moments (automatically with Claude or manually
  from a JSON file), and cuts/reframes them into vertical 9:16 clips.
- [`scripts/16_9_videoto_9_16_convertor_app/`](scripts/16_9_videoto_9_16_convertor_app/README.md) —
  "Auto Shorts 9:16" macOS GUI app: drag in a 16:9 video, pick a start time and
  duration, and it uses the `auto_shorts.py` pipeline to cut and reframe it
  into a 9:16 clip saved beside the source.
- [`scripts/extract_transcript_app/`](scripts/extract_transcript_app/README.md) —
  "Transcript Extractor" macOS GUI app: drag in a video or audio file, pick a
  Whisper model size, and it extracts a timestamped transcript (`.json` and
  `.txt`) saved beside the source, reusing the same `auto_shorts.py`
  transcription pipeline as `--transcript-only`.
- [`scripts/convert_audiofile_to_wav/`](scripts/convert_audiofile_to_wav/README.md) —
  `audio_converter.py` is a drag-and-drop desktop app that extracts audio from
  video/audio files and re-encodes it as a WAV file compatible with YouCut.

See each subfolder's README for installation, configuration, and usage details.
