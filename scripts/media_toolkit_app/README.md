# YouTube Shorts Toolkit — macOS App

One desktop app for the three existing workflows. The original apps remain
available separately.

1. Select **Create 9:16 video**, **Extract transcript**, **Convert to YouCut WAV**,
   or **Download YouTube video**.
2. Enter one YouTube URL, or drag local files onto the drop area or use **Add files**.
3. Set the start and duration for video, or the Whisper model for transcripts,
   then select **Run operation**. Progress and errors appear in the log.

   For a YouTube URL, the app downloads one video to `~/Downloads`. Choose
   **Download YouTube video** to keep it without further processing, or choose
   another operation to process it automatically. It uses the original pipeline's up-to-1080p format
   selection and saves outputs beside the downloaded video. The downloaded video
   is kept even if processing fails. Use only videos you have permission to download.
   Clear the URL before processing local files, or clear the file list before
   processing a URL.

Files are processed individually and outputs are saved next to their sources:

- 16:9 video: `_9_16.mp4`, reframed to 1080x1920 with a blurred background.
- Video/audio transcript: `_transcript.json` and `_transcript.txt`, with timestamps.
- Video/audio to YouCut: `_YouCut.wav`, mono 48 kHz 16-bit PCM.

Existing outputs are not overwritten; a numeric suffix is added. Both transcript
files receive the same suffix. The video workflow validates the aspect ratio
and requested segment. Supported inputs match the corresponding original app.
The output-folder button opens the folder of the first successful result.

## Setup and run

On macOS, with Homebrew installed:

```bash
cd scripts/media_toolkit_app
bash setup_mac.sh
.venv/bin/python media_toolkit.py
```

Setup reuses Python and FFmpeg already on your PATH; it installs missing tools
with Homebrew. If Python lacks Tkinter or FFmpeg lacks ffprobe, install or link
the matching components and rerun setup. FFmpeg and ffprobe must remain installed
for the app to run. Rerun setup after updating the app to install `yt-dlp`.
YouTube downloads require an internet connection and a current Deno or Node.js
runtime (`brew install deno` or `brew install node`). Whisper downloads
its selected model on first use and can require substantial disk space and time.
The GUI reuses the pipeline in `../extract_transcript_app/auto_shorts.py`.

Downloads verify HTTPS certificates using macOS system trust, including trusted
certificates installed for managed networks. If verification still fails, ask
your network administrator to check the Mac's trusted certificates; do not
disable certificate verification.

## Build a macOS app

After setup, run `bash build_mac.sh`. The app is created at
`dist/YouTube Shorts Toolkit.app`; yt-dlp and its YouTube components are bundled,
while FFmpeg and the JavaScript runtime are external dependencies. Rebuild the
app after updating it.
