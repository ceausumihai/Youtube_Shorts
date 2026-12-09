#!/usr/bin/env python3
"""Combined desktop interface for shorts, transcripts, and YouCut audio."""

import io
import json
import math
import multiprocessing
import os
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import traceback
from urllib.parse import parse_qs, urlsplit
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import asdict
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from tkinterdnd2 import DND_FILES, TkinterDnD
import truststore

if sys.platform == "darwin":
    truststore.inject_into_ssl()

import yt_dlp

PIPELINE_DIR = Path(__file__).resolve().parent.parent / "extract_transcript_app"
sys.path.insert(0, str(PIPELINE_DIR))
import auto_shorts

VIDEO_EXTENSIONS = {".mp4", ".mov", ".m4v", ".mkv", ".avi", ".webm"}
TRANSCRIPT_EXTENSIONS = VIDEO_EXTENSIONS | {".mp3", ".wav", ".m4a"}
AUDIO_EXTENSIONS = {".mp4", ".m4a", ".mov", ".aac", ".mp3", ".wav", ".mkv", ".flac", ".ogg"}
MODES = ("Create 9:16 video", "Extract transcript", "Convert to YouCut WAV", "Download YouTube video")
MODE_EXTENSIONS = {
    MODES[0]: VIDEO_EXTENSIONS,
    MODES[1]: TRANSCRIPT_EXTENSIONS,
    MODES[2]: AUDIO_EXTENSIONS,
}


def find_tool(name):
    found = shutil.which(name)
    if found:
        return found
    for folder in ("/opt/homebrew/bin", "/usr/local/bin"):
        candidate = Path(folder) / name
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate)
    return None


def output_paths(source, suffix, extensions):
    """Choose one unused suffix for every output in a set."""
    counter = 0
    while True:
        numbered = f"_{counter}" if counter else ""
        paths = [source.with_name(f"{source.stem}{suffix}{numbered}{ext}") for ext in extensions]
        if not any(path.exists() for path in paths):
            return paths
        counter += 1


def parse_settings(start_text, duration_text):
    try:
        start, duration = float(start_text), float(duration_text)
    except ValueError as exc:
        raise ValueError("Start time and duration must be numbers.") from exc
    if not math.isfinite(start) or not math.isfinite(duration) or start < 0 or duration <= 0:
        raise ValueError("Start time must be non-negative and duration must be positive, finite numbers.")
    return start, duration


def probe_video(source, ffprobe):
    result = subprocess.run(
        [ffprobe, "-v", "error", "-select_streams", "v:0", "-show_entries",
         "stream=width,height,duration:format=duration", "-of", "json", str(source)],
        capture_output=True, text=True, check=True,
    )
    data = json.loads(result.stdout)
    if not data.get("streams"):
        raise ValueError("No video stream was found.")
    stream = data["streams"][0]
    width, height = int(stream["width"]), int(stream["height"])
    if height <= 0 or abs(width / height - 16 / 9) > 0.02:
        raise ValueError(f"Source is {width}x{height}, not approximately 16:9.")
    raw_duration = stream.get("duration") or data.get("format", {}).get("duration")
    return float(raw_duration) if raw_duration and raw_duration != "N/A" else None


def format_timestamp(seconds):
    minutes, seconds = divmod(int(seconds), 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}"


def copy_new_file(source, destination):
    with source.open("rb") as src, destination.open("xb") as dst:
        shutil.copyfileobj(src, dst)


def validate_youtube_url(url):
    try:
        parsed = urlsplit(url)
        hostname = parsed.hostname
        port = parsed.port
    except ValueError as exc:
        raise ValueError("Enter a valid YouTube URL.") from exc
    allowed_hosts = {"youtube.com", "www.youtube.com", "m.youtube.com", "youtu.be", "www.youtu.be"}
    if (parsed.scheme not in {"http", "https"} or hostname not in allowed_hosts
            or parsed.username or parsed.password or port is not None):
        raise ValueError("Enter a valid YouTube URL.")
    parts = parsed.path.strip("/").split("/")
    if hostname in {"youtu.be", "www.youtu.be"}:
        video_id = parts[0] if len(parts) == 1 else ""
    elif parts == ["watch"]:
        video_id = parse_qs(parsed.query).get("v", [""])[0]
    elif len(parts) == 2 and parts[0] in {"shorts", "live", "embed", "v"}:
        video_id = parts[1]
    else:
        video_id = ""
    if not video_id or not all(c.isascii() and (c.isalnum() or c in "-_") for c in video_id):
        raise ValueError("Enter a link to a single YouTube video, not a playlist.")


def download_youtube(url, destination, ffmpeg):
    """Download one video using the existing pipeline's format selection."""
    validate_youtube_url(url)
    runtimes = {name: {"path": path} for name in ("deno", "node") if (path := find_tool(name))}
    if not runtimes:
        raise RuntimeError("YouTube downloads require Deno or Node.js. Install one and try again.")
    with tempfile.TemporaryDirectory(prefix="media-toolkit-download-") as workdir:
        options = {
            "format": "bestvideo[height<=1080]+bestaudio/best[height<=1080]",
            "merge_output_format": "mp4",
            "outtmpl": str(Path(workdir) / "source.%(ext)s"),
            "ffmpeg_location": ffmpeg,
            "noplaylist": True,
            "js_runtimes": runtimes,
            "prefer_system_certs": sys.platform == "darwin",
        }
        with yt_dlp.YoutubeDL(options) as downloader:
            info = downloader.extract_info(url, download=True)
        if not info or not info.get("id"):
            raise RuntimeError("The downloader did not return a video ID.")
        video_id = info["id"]
        if not all(c.isascii() and (c.isalnum() or c in "-_") for c in video_id):
            raise ValueError("The downloaded video has an invalid ID.")
        files = [p for p in Path(workdir).glob("source.*")
                 if p.is_file() and p.suffix.lower() in VIDEO_EXTENSIONS]
        if len(files) != 1:
            raise RuntimeError("The downloader did not produce exactly one supported video file.")
        destination.mkdir(parents=True, exist_ok=True)
        source = destination / f"YouTube_{video_id}{files[0].suffix.lower()}"
        output = source
        counter = 1
        while output.exists():
            output = source.with_name(f"{source.stem}_{counter}{source.suffix}")
            counter += 1
        copy_new_file(files[0], output)
        return output


def process_file(source, mode, ffmpeg, ffprobe=None, start=0, duration=45, model="base"):
    """Run one existing workflow and return its output paths."""
    auto_shorts.FFMPEG_BIN = ffmpeg
    if mode == MODES[0]:
        if not ffprobe:
            raise ValueError("ffprobe is required for video conversion.")
        source_duration = probe_video(source, ffprobe)
        if source_duration is not None and (start >= source_duration or start + duration > source_duration + 0.05):
            raise ValueError(f"The requested segment exceeds the video duration ({source_duration:.2f}s).")
        output = output_paths(source, "_9_16", [".mp4"])[0]
        clip = auto_shorts.ClipCandidate(start, start + duration, source.stem, "Selected in GUI")
        with tempfile.TemporaryDirectory(prefix="media-toolkit-") as workdir:
            result = auto_shorts.cut_and_format_clip(source, clip, Path(workdir), output_filename=output.name)
            copy_new_file(result, output)
        return [output]
    if mode == MODES[1]:
        with tempfile.TemporaryDirectory(prefix="media-toolkit-") as workdir:
            audio = auto_shorts.extract_audio(source, Path(workdir))
            segments = auto_shorts.transcribe_audio(audio, model_size=model)
        json_path, txt_path = output_paths(source, "_transcript", [".json", ".txt"])
        lines = [f"[{format_timestamp(s.start)} - {format_timestamp(s.end)}] {s.text}" for s in segments]
        with json_path.open("x", encoding="utf-8") as output:
            json.dump([asdict(s) for s in segments], output, ensure_ascii=False, indent=2)
        with txt_path.open("x", encoding="utf-8") as output:
            output.write("\n".join(lines) + "\n")
        return [json_path, txt_path]
    if mode == MODES[2]:
        output = output_paths(source, "_YouCut", [".wav"])[0]
        with tempfile.TemporaryDirectory(prefix="media-toolkit-") as workdir:
            temporary_output = Path(workdir) / "audio.wav"
            subprocess.run(
                [ffmpeg, "-hide_banner", "-loglevel", "error", "-n", "-i", str(source),
                 "-vn", "-map", "0:a:0", "-c:a", "pcm_s16le", "-ar", "48000", "-ac", "1", str(temporary_output)],
                capture_output=True, text=True, check=True,
            )
            copy_new_file(temporary_output, output)
        return [output]
    raise ValueError(f"Unknown operation: {mode}")


class MediaToolkit:
    def __init__(self, root):
        self.root = root
        self.root.title("YouTube Shorts Toolkit")
        self.root.geometry("860x760")
        self.root.minsize(720, 620)
        self.files = []
        self.outputs = []
        self.processing = False
        self.events = queue.Queue()
        self.mode = tk.StringVar(value=MODES[0])
        self.start = tk.StringVar(value="0")
        self.duration = tk.StringVar(value="45")
        self.model = tk.StringVar(value="base")
        self.youtube_url = tk.StringVar()
        self.status = tk.StringVar(value="Choose an operation and add files.")
        self._build_ui()
        self.root.after(100, self._poll_events)

    def _build_ui(self):
        main = ttk.Frame(self.root, padding=20)
        main.pack(fill="both", expand=True)
        main.columnconfigure(0, weight=1)
        main.rowconfigure(4, weight=1)
        main.rowconfigure(6, weight=1)
        ttk.Label(main, text="YouTube Shorts Toolkit", font=("Helvetica", 24, "bold")).grid(row=0, column=0, pady=(0, 12))
        settings = ttk.LabelFrame(main, text="Operation", padding=10)
        settings.grid(row=1, column=0, sticky="ew")
        self.mode_combo = ttk.Combobox(settings, textvariable=self.mode, values=MODES, state="readonly", width=25)
        self.mode_combo.grid(row=0, column=0, padx=(0, 14))
        self.mode_combo.bind("<<ComboboxSelected>>", self._change_mode)
        self.options = ttk.Frame(settings)
        self.options.grid(row=0, column=1, sticky="w")
        self._change_mode()

        url_frame = ttk.Frame(main)
        url_frame.grid(row=2, column=0, sticky="ew", pady=(12, 0))
        url_frame.columnconfigure(1, weight=1)
        ttk.Label(url_frame, text="YouTube URL").grid(row=0, column=0, padx=(0, 8))
        self.url_entry = ttk.Entry(url_frame, textvariable=self.youtube_url)
        self.url_entry.grid(row=0, column=1, sticky="ew")
        ttk.Label(url_frame, text="or add local files below").grid(row=0, column=2, padx=(8, 0))
        drop = tk.Label(main, text="DROP VIDEO OR AUDIO FILES HERE", relief="groove",
                        bg="#f3f3f3", height=3, font=("Helvetica", 14))
        drop.grid(row=3, column=0, sticky="ew", pady=12)
        drop.drop_target_register(DND_FILES)
        drop.dnd_bind("<<Drop>>", self._drop)
        self.listbox = tk.Listbox(main, selectmode=tk.EXTENDED, height=5)
        self.listbox.grid(row=4, column=0, sticky="nsew")
        controls = ttk.Frame(main)
        controls.grid(row=5, column=0, sticky="ew", pady=8)
        self.add_button = ttk.Button(controls, text="Add files", command=self._browse)
        self.add_button.pack(side="left", padx=(0, 8))
        self.clear_button = ttk.Button(controls, text="Clear files", command=self._clear)
        self.clear_button.pack(side="left")
        self.open_button = ttk.Button(controls, text="Open output folder", command=self._open_output, state="disabled")
        self.open_button.pack(side="right")
        self.log = tk.Text(main, height=9, wrap="word", state="disabled")
        self.log.grid(row=6, column=0, sticky="nsew")
        self.progress = ttk.Progressbar(main, maximum=100)
        self.progress.grid(row=7, column=0, sticky="ew", pady=(10, 4))
        ttk.Label(main, textvariable=self.status).grid(row=8, column=0, sticky="w")
        self.run_button = ttk.Button(main, text="Run operation", command=self._start)
        self.run_button.grid(row=9, column=0, pady=(10, 0))

    def _change_mode(self, _event=None):
        for child in self.options.winfo_children():
            child.destroy()
        if self.mode.get() == MODES[0]:
            ttk.Label(self.options, text="Start (s)").pack(side="left")
            ttk.Entry(self.options, textvariable=self.start, width=7).pack(side="left", padx=5)
            ttk.Label(self.options, text="Duration (s)").pack(side="left")
            ttk.Entry(self.options, textvariable=self.duration, width=7).pack(side="left", padx=5)
        elif self.mode.get() == MODES[1]:
            ttk.Label(self.options, text="Whisper model").pack(side="left")
            ttk.Combobox(self.options, textvariable=self.model, values=("tiny", "base", "small", "medium", "large"),
                         state="readonly", width=8).pack(side="left", padx=5)
        elif self.mode.get() == MODES[2]:
            ttk.Label(self.options, text="Mono, 48 kHz, 16-bit PCM").pack(side="left")
        else:
            ttk.Label(self.options, text="Save video to Downloads").pack(side="left")

    def _append_log(self, text):
        self.log.config(state="normal")
        self.log.insert(tk.END, text.rstrip() + "\n")
        self.log.see(tk.END)
        self.log.config(state="disabled")

    def _drop(self, event):
        self._add_files(self.root.tk.splitlist(event.data))

    def _browse(self):
        self._add_files(filedialog.askopenfilenames())

    def _add_files(self, paths):
        if self.processing:
            return
        for value in paths:
            path = Path(value)
            if not path.is_file() or path.suffix.lower() not in set.union(*MODE_EXTENSIONS.values()):
                self._append_log(f"Unsupported file: {path}")
            elif path not in self.files:
                self.files.append(path)
                self.listbox.insert(tk.END, str(path))
        self.status.set(f"{len(self.files)} file(s) ready.")

    def _clear(self):
        self.files.clear()
        self.listbox.delete(0, tk.END)
        self.progress["value"] = 0
        self.status.set("Choose an operation and add files.")

    def _start(self):
        if self.processing:
            return
        mode = self.mode.get()
        url = self.youtube_url.get().strip()
        if mode == MODES[3] and not url:
            messagebox.showwarning("No YouTube URL", "Enter a YouTube URL to download.")
            return
        if url and self.files:
            messagebox.showwarning("Choose an input", "Use a YouTube URL or local files, not both. Clear one input and retry.")
            return
        if not self.files and not url:
            messagebox.showwarning("No input", "Enter a YouTube URL or add at least one file.")
            return
        if url:
            try:
                validate_youtube_url(url)
            except ValueError as exc:
                messagebox.showerror("Invalid YouTube URL", str(exc))
                return
        unsupported = [p.name for p in self.files if p.suffix.lower() not in MODE_EXTENSIONS[mode]] if self.files else []
        if unsupported:
            messagebox.showerror("Unsupported files", "Not supported for this operation:\n" + "\n".join(unsupported))
            return
        try:
            start, duration = parse_settings(self.start.get(), self.duration.get()) if mode == MODES[0] else (0, 45)
        except ValueError as exc:
            messagebox.showerror("Invalid settings", str(exc))
            return
        ffmpeg = find_tool("ffmpeg")
        ffprobe = find_tool("ffprobe") if mode == MODES[0] else None
        if not ffmpeg or (mode == MODES[0] and not ffprobe):
            messagebox.showerror("FFmpeg not found", "Install FFmpeg and ffprobe with: brew install ffmpeg")
            return
        # Whisper invokes ffmpeg by name, including when launched from Finder.
        os.environ["PATH"] = str(Path(ffmpeg).parent) + os.pathsep + os.environ.get("PATH", "")
        self.processing = True
        self.outputs = []
        self.open_button.config(state="disabled")
        self.progress["value"] = 0
        for widget in (self.run_button, self.add_button, self.clear_button, self.url_entry):
            widget.config(state="disabled")
        self.mode_combo.config(state="disabled")
        self._append_log(f"\n=== {mode} ===")
        threading.Thread(target=self._worker, args=(tuple(self.files), mode, ffmpeg, ffprobe, start, duration, self.model.get(), url),
                         daemon=True).start()

    def _worker(self, files, mode, ffmpeg, ffprobe, start, duration, model, url):
        succeeded = failed = 0
        if url:
            self.events.put(("status", "Downloading YouTube video..."))
            captured = io.StringIO()
            try:
                with redirect_stdout(captured), redirect_stderr(captured):
                    source = download_youtube(url, Path.home() / "Downloads", ffmpeg)
                self.events.put(("outputs", [source]))
                self.events.put(("log", captured.getvalue() + f"Downloaded: {source}"))
                if mode == MODES[3]:
                    self.events.put(("progress", 100))
                    self.events.put(("finished", (1, 0)))
                    return
                files = (source,)
            except Exception as exc:
                self.events.put(("log", captured.getvalue() + f"ERROR downloading video: {exc}\n{traceback.format_exc()}"))
                self.events.put(("finished", (0, 1)))
                return
        for index, source in enumerate(files, 1):
            self.events.put(("status", f"Processing {index}/{len(files)}: {source.name}"))
            captured = io.StringIO()
            try:
                with redirect_stdout(captured), redirect_stderr(captured):
                    outputs = process_file(source, mode, ffmpeg, ffprobe, start, duration, model)
                succeeded += 1
                self.events.put(("outputs", outputs))
                message = "\n".join(f"Created: {path}" for path in outputs)
            except Exception as exc:
                failed += 1
                detail = exc.stderr if isinstance(exc, subprocess.CalledProcessError) and exc.stderr else traceback.format_exc()
                message = f"ERROR processing {source.name}: {exc}\n{detail}"
            self.events.put(("log", captured.getvalue() + message))
            self.events.put(("progress", index / len(files) * 100))
        self.events.put(("finished", (succeeded, failed)))

    def _poll_events(self):
        try:
            while True:
                kind, value = self.events.get_nowait()
                if kind == "status":
                    self.status.set(value)
                elif kind == "log":
                    self._append_log(value)
                elif kind == "progress":
                    self.progress["value"] = value
                elif kind == "outputs":
                    self.outputs.extend(value)
                elif kind == "finished":
                    self._finished(*value)
        except queue.Empty:
            pass
        self.root.after(100, self._poll_events)

    def _finished(self, succeeded, failed):
        self.processing = False
        for widget in (self.run_button, self.add_button, self.clear_button, self.url_entry):
            widget.config(state="normal")
        self.mode_combo.config(state="readonly")
        self.open_button.config(state="normal" if self.outputs else "disabled")
        self.status.set(f"Finished: {succeeded} succeeded, {failed} failed.")
        if failed:
            messagebox.showwarning("Finished with errors", f"{succeeded} succeeded, {failed} failed. See the log.")
        elif self.mode.get() == MODES[3]:
            messagebox.showinfo("Finished", "Video downloaded to your Downloads folder.")
        else:
            messagebox.showinfo("Finished", f"{succeeded} file(s) processed. Outputs are beside the source files.")

    def _open_output(self):
        try:
            subprocess.run(["open", str(self.outputs[0].parent)], check=True)
        except (OSError, subprocess.CalledProcessError) as exc:
            messagebox.showerror("Unable to open output folder", str(exc))


def main():
    multiprocessing.freeze_support()
    root = TkinterDnD.Tk()
    MediaToolkit(root)
    root.mainloop()


if __name__ == "__main__":
    main()
