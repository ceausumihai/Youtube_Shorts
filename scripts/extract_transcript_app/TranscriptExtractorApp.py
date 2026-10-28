#!/usr/bin/env python3
"""Transcript Extractor macOS GUI.

Drag a video into the app, pick a Whisper model size, and extract the
timestamped transcript using the existing auto_shorts.py pipeline
(extract_audio + transcribe_audio).
"""

import io
import json
import multiprocessing
import os
import shutil
import subprocess
import sys
import threading
import traceback
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import asdict
from pathlib import Path
from tkinter import messagebox, ttk

from tkinterdnd2 import DND_FILES, TkinterDnD
import tkinter as tk

SUPPORTED_EXTENSIONS = {".mp4", ".mov", ".m4v", ".mkv", ".avi", ".webm", ".mp3", ".wav", ".m4a"}
WHISPER_MODELS = ["tiny", "base", "small", "medium", "large"]

# Make the bundled/source copy of auto_shorts.py importable.
APP_DIR = Path(__file__).resolve().parent
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

import auto_shorts  # noqa: E402


class TranscriptExtractorApp:
    def __init__(self, root):
        self.root = root
        self.root.title("Transcript Extractor")
        self.root.geometry("920x820")
        self.root.minsize(820, 720)
        self.root.resizable(True, True)

        self.files = []
        self.processing = False
        self.successful_outputs = []

        self.model_var = tk.StringVar(value="base")
        self.status_var = tk.StringVar(value="Drop a video or audio file above to begin.")
        self.log_path = None

        self._configure_theme()
        self._build_ui()
        self._bind_window_drop()

    def _configure_theme(self):
        try:
            self.root.tk.call("tk", "scaling", 1.2)
        except Exception:
            pass

        style = ttk.Style(self.root)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure("Title.TLabel", font=("Helvetica", 26, "bold"))
        style.configure("Subtitle.TLabel", font=("Helvetica", 12))
        style.configure("Section.TLabel", font=("Helvetica", 12, "bold"))

    def _build_ui(self):
        main = ttk.Frame(self.root, padding=(28, 22))
        main.pack(fill="both", expand=True)
        main.columnconfigure(0, weight=1)
        main.rowconfigure(4, weight=1)
        main.rowconfigure(7, weight=2)

        ttk.Label(main, text="📝 Transcript Extractor", style="Title.TLabel").grid(
            row=0, column=0, pady=(0, 4)
        )
        ttk.Label(
            main,
            text="Extract a timestamped transcript from a video or audio file (Whisper)",
            style="Subtitle.TLabel",
        ).grid(row=1, column=0, pady=(0, 18))

        # Drop zone
        drop = tk.Frame(main, height=145, relief="groove", borderwidth=2, bg="#f3f3f3")
        drop.grid(row=2, column=0, sticky="ew", pady=(0, 16))
        drop.grid_propagate(False)
        self.drop_label = tk.Label(
            drop,
            text="DROP VIDEO / AUDIO FILES HERE\n\nMP4 • MOV • M4V • MKV • WEBM • MP3 • WAV • M4A",
            font=("Helvetica", 16),
            bg="#f3f3f3",
            justify="center",
        )
        self.drop_label.pack(fill="both", expand=True)
        for w in (drop, self.drop_label):
            w.drop_target_register(DND_FILES)
            w.dnd_bind("<<Drop>>", self.handle_drop)
            w.dnd_bind("<<DragEnter>>", self._drag_enter)
            w.dnd_bind("<<DragLeave>>", self._drag_leave)

        # Settings card
        settings = ttk.LabelFrame(main, text="Transcription settings", padding=(14, 10))
        settings.grid(row=3, column=0, sticky="ew", pady=(0, 14))
        settings.columnconfigure(4, weight=1)

        ttk.Label(settings, text="Whisper model", style="Section.TLabel").grid(row=0, column=0, sticky="w")
        model_combo = ttk.Combobox(
            settings, textvariable=self.model_var, values=WHISPER_MODELS, width=10, state="readonly"
        )
        model_combo.grid(row=1, column=0, sticky="w", pady=(5, 0))
        ttk.Label(settings, text="tiny = fastest, large = most accurate", foreground="#666").grid(
            row=2, column=0, sticky="w"
        )

        ttk.Label(settings, text="Output", style="Section.TLabel").grid(row=0, column=2, sticky="w", padx=(35, 0))
        ttk.Label(settings, text="OriginalName_transcript.json / .txt").grid(
            row=1, column=2, sticky="w", padx=(35, 0), pady=(5, 0)
        )
        ttk.Label(settings, text="Saved next to the source file", foreground="#666").grid(
            row=2, column=2, sticky="w", padx=(35, 0)
        )

        # Files
        files_frame = ttk.LabelFrame(main, text="Files", padding=8)
        files_frame.grid(row=4, column=0, sticky="nsew")
        files_frame.columnconfigure(0, weight=1)
        files_frame.rowconfigure(0, weight=1)

        self.listbox = tk.Listbox(files_frame, font=("Helvetica", 11), selectmode=tk.EXTENDED)
        self.listbox.grid(row=0, column=0, sticky="nsew")
        sb = ttk.Scrollbar(files_frame, orient="vertical", command=self.listbox.yview)
        sb.grid(row=0, column=1, sticky="ns")
        self.listbox.config(yscrollcommand=sb.set)

        # Log panel
        log_frame = ttk.LabelFrame(main, text="Transcription log", padding=8)
        log_frame.grid(row=5, column=0, sticky="ew", pady=(14, 0))
        log_frame.columnconfigure(0, weight=1)
        self.log_text = tk.Text(
            log_frame,
            height=11,
            wrap="word",
            font=("Menlo", 10),
            state="disabled",
        )
        self.log_text.grid(row=0, column=0, sticky="ew")
        log_sb = ttk.Scrollbar(log_frame, orient="vertical", command=self.log_text.yview)
        log_sb.grid(row=0, column=1, sticky="ns")
        self.log_text.config(yscrollcommand=log_sb.set)

        log_buttons = ttk.Frame(log_frame)
        log_buttons.grid(row=1, column=0, sticky="w", pady=(7, 0))
        self.open_log_btn = ttk.Button(log_buttons, text="Open log file", command=self.open_log_file, state="disabled")
        self.open_log_btn.grid(row=0, column=0, padx=(0, 8))
        ttk.Button(log_buttons, text="Clear log", command=self.clear_log).grid(row=0, column=1)

        # Progress + status
        self.progress = ttk.Progressbar(main, mode="determinate", maximum=100)
        self.progress.grid(row=6, column=0, sticky="ew", pady=(14, 5))
        ttk.Label(main, textvariable=self.status_var).grid(row=6, column=0, sticky="w", pady=(14, 5))

        # Bottom buttons
        buttons = ttk.Frame(main)
        buttons.grid(row=8, column=0, pady=(13, 0))
        self.extract_btn = tk.Button(
            buttons,
            text="Extract Transcript",
            width=18,
            height=2,
            font=("Helvetica", 12, "bold"),
            command=self.start_extraction,
        )
        self.extract_btn.grid(row=0, column=0, padx=8)
        self.clear_btn = tk.Button(
            buttons,
            text="Clear",
            width=18,
            height=2,
            font=("Helvetica", 12),
            command=self.clear_files,
        )
        self.clear_btn.grid(row=0, column=1, padx=8)
        self.open_output_btn = tk.Button(
            buttons,
            text="Open Output Folder",
            width=18,
            height=2,
            font=("Helvetica", 12),
            command=self.open_output_folder,
            state=tk.DISABLED,
        )
        self.open_output_btn.grid(row=0, column=2, padx=8)

    def _bind_window_drop(self):
        # Register the root too, so dropping anywhere in the app works.
        self.root.drop_target_register(DND_FILES)
        self.root.dnd_bind("<<Drop>>", self.handle_drop)
        self.root.dnd_bind("<<DragEnter>>", self._drag_enter)
        self.root.dnd_bind("<<DragLeave>>", self._drag_leave)

    def _drag_enter(self, _event):
        try:
            self.drop_label.config(bg="#e8f1ff")
        except tk.TclError:
            pass

    def _drag_leave(self, _event):
        try:
            self.drop_label.config(bg="#f3f3f3")
        except tk.TclError:
            pass

    def handle_drop(self, event):
        self._drag_leave(event)
        self.add_files(self.root.tk.splitlist(event.data))

    def add_files(self, files):
        added = 0
        skipped = []
        for value in files:
            p = Path(value)
            if not p.is_file() or p.suffix.lower() not in SUPPORTED_EXTENSIONS:
                skipped.append(p.name)
                continue
            if str(p) in self.files:
                continue
            self.files.append(str(p))
            self.listbox.insert(tk.END, p.name)
            added += 1

        if added:
            self.status_var.set(f"{len(self.files)} file(s) ready.")
            self._append_log(f"Added {added} file(s).")
        elif skipped:
            self.status_var.set("No supported video/audio files were added.")
            self._append_log("Skipped unsupported items: " + ", ".join(skipped))

    def clear_files(self):
        if self.processing:
            return
        self.files.clear()
        self.listbox.delete(0, tk.END)
        self.progress["value"] = 0
        self.successful_outputs.clear()
        self.open_output_btn.config(state=tk.DISABLED)
        self.status_var.set("Drop a video or audio file above to begin.")

    @staticmethod
    def _tool_path(name):
        found = shutil.which(name)
        if found:
            return found
        candidates = [f"/opt/homebrew/bin/{name}", f"/usr/local/bin/{name}"]
        for candidate in candidates:
            if Path(candidate).is_file():
                return candidate
        return None

    def _ffmpeg_path(self):
        return self._tool_path("ffmpeg")

    def start_extraction(self):
        if self.processing:
            return
        if not self.files:
            messagebox.showwarning("Transcript Extractor", "Please add at least one video or audio file.")
            return
        if not self._ffmpeg_path():
            messagebox.showerror(
                "FFmpeg not found",
                "FFmpeg is required.\n\nInstall it with:\n\nbrew install ffmpeg",
            )
            return

        self.processing = True
        self.successful_outputs.clear()
        self.progress["value"] = 0
        self.extract_btn.config(state=tk.DISABLED)
        self.clear_btn.config(state=tk.DISABLED)
        self.open_output_btn.config(state=tk.DISABLED)
        self._append_log("\n=== New transcription job ===")
        self._append_log(f"Whisper model: {self.model_var.get()}")
        threading.Thread(target=self._worker, args=(self.model_var.get(),), daemon=True).start()

    def _transcript_json_path(self, input_path):
        output = input_path.with_name(f"{input_path.stem}_transcript.json")
        counter = 1
        while output.exists():
            output = input_path.with_name(f"{input_path.stem}_transcript_{counter}.json")
            counter += 1
        return output

    def _transcript_txt_path(self, input_path):
        return input_path.with_name(f"{input_path.stem}_transcript.txt")

    @staticmethod
    def _format_timestamp(seconds):
        minutes, secs = divmod(int(seconds), 60)
        hours, minutes = divmod(minutes, 60)
        return f"{hours:02d}:{minutes:02d}:{secs:02d}"

    def _write_txt_transcript(self, segments, txt_path):
        lines = [
            f"[{self._format_timestamp(seg.start)} - {self._format_timestamp(seg.end)}] {seg.text}"
            for seg in segments
        ]
        txt_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    def _worker(self, model_size):
        total = len(self.files)
        success = 0
        failed = 0
        ffmpeg = self._ffmpeg_path()
        old_ffmpeg_path = os.environ.get("FFMPEG_PATH")
        os.environ["FFMPEG_PATH"] = ffmpeg
        # FFMPEG_BIN is read once at import time, so the env var alone is too late.
        auto_shorts.FFMPEG_BIN = ffmpeg
        # whisper's own audio.py shells out to the bare "ffmpeg" name via PATH,
        # so make sure its directory is on PATH too (Finder-launched apps get a
        # minimal PATH without /opt/homebrew/bin or /usr/local/bin).
        old_path = os.environ.get("PATH", "")
        ffmpeg_dir = str(Path(ffmpeg).parent)
        if ffmpeg_dir not in old_path.split(os.pathsep):
            os.environ["PATH"] = ffmpeg_dir + os.pathsep + old_path

        cache_dir = Path(os.path.expanduser("~/Library/Caches/TranscriptExtractor"))
        cache_dir.mkdir(parents=True, exist_ok=True)

        try:
            for idx, input_value in enumerate(self.files, 1):
                input_path = Path(input_value)
                self._ui_log(f"\n[{idx}/{total}] {input_path.name}")
                try:
                    workdir = cache_dir / f"job_{threading.get_ident()}_{idx}"
                    workdir.mkdir(parents=True, exist_ok=True)

                    buffer = io.StringIO()
                    with redirect_stdout(buffer), redirect_stderr(buffer):
                        audio_path = auto_shorts.extract_audio(input_path, workdir)
                        segments = auto_shorts.transcribe_audio(audio_path, model_size=model_size)
                    captured = buffer.getvalue().strip()
                    if captured:
                        self._ui_log(captured)

                    json_path = self._transcript_json_path(input_path)
                    json_path.write_text(
                        json.dumps([asdict(s) for s in segments], ensure_ascii=False, indent=2),
                        encoding="utf-8",
                    )
                    txt_path = self._transcript_txt_path(input_path)
                    self._write_txt_transcript(segments, txt_path)

                    shutil.rmtree(workdir, ignore_errors=True)

                    success += 1
                    self.successful_outputs.append(json_path)
                    self._ui_log(f"-> {len(segments)} segments transcribed.")
                    self._ui_log(f"Saved: {json_path}")
                    self._ui_log(f"Saved: {txt_path}")
                    self._ui_status(f"Transcribed {idx}/{total}: {input_path.name}")
                except Exception as exc:
                    failed += 1
                    self._ui_log(f"ERROR: {exc}")
                    self._ui_log(traceback.format_exc())
                    self._ui_status(f"Failed {idx}/{total}: {input_path.name}")
                finally:
                    self.root.after(0, self._set_progress, idx / total * 100)
        finally:
            if old_ffmpeg_path is None:
                os.environ.pop("FFMPEG_PATH", None)
            else:
                os.environ["FFMPEG_PATH"] = old_ffmpeg_path
            os.environ["PATH"] = old_path
            self.root.after(0, self._finished, success, failed)

    def _set_progress(self, value):
        self.progress["value"] = value

    def _ui_log(self, text):
        self.root.after(0, self._append_log, text)

    def _ui_status(self, text):
        self.root.after(0, self.status_var.set, text)

    def _append_log(self, text):
        self.log_text.config(state="normal")
        self.log_text.insert(tk.END, text.rstrip() + "\n")
        self.log_text.see(tk.END)
        self.log_text.config(state="disabled")

    def clear_log(self):
        self.log_text.config(state="normal")
        self.log_text.delete("1.0", tk.END)
        self.log_text.config(state="disabled")
        self.log_path = None
        self.open_log_btn.config(state="disabled")

    def _finished(self, success, failed):
        self.processing = False
        self.extract_btn.config(state=tk.NORMAL)
        self.clear_btn.config(state=tk.NORMAL)
        self.progress["value"] = 100 if success else 0
        self.open_output_btn.config(state=tk.NORMAL if success else tk.DISABLED)
        self.status_var.set(f"Finished — {success} succeeded, {failed} failed.")

        # Persist the visible log so the user can inspect it without Terminal.
        try:
            if self.files:
                log_dir = Path(self.files[0]).parent
                self.log_path = log_dir / ".transcript_extractor.log"
                content = self.log_text.get("1.0", tk.END)
                self.log_path.write_text(content, encoding="utf-8")
                self.open_log_btn.config(state=tk.NORMAL)
        except Exception:
            pass

        if success and failed == 0:
            messagebox.showinfo(
                "Transcription complete",
                f"Extracted {success} transcript(s).\n\nOutput files are beside the source "
                "files with _transcript.json / .txt in the name.",
            )
        elif success:
            messagebox.showwarning(
                "Transcription completed with errors",
                f"Extracted {success} transcript(s).\nFailed: {failed}.\n\nSee the log in the app for details.",
            )
        else:
            messagebox.showerror(
                "Transcription failed",
                "No transcripts were extracted.\n\nSee the log in this window for the exact error.",
            )

    def open_log_file(self):
        if not self.log_path:
            return
        try:
            subprocess.run(["open", str(self.log_path)], check=False)
        except Exception as exc:
            messagebox.showerror("Unable to open log", str(exc))

    def open_output_folder(self):
        outputs = self.successful_outputs
        if not outputs:
            return
        folder = outputs[0].parent
        try:
            subprocess.run(["open", str(folder)], check=False)
        except Exception as exc:
            messagebox.showerror("Unable to open folder", str(exc))


def main():
    root = TkinterDnD.Tk()
    TranscriptExtractorApp(root)
    root.mainloop()


if __name__ == "__main__":
    # Required so that torch/whisper workers spawned via multiprocessing
    # (which re-exec this frozen app on macOS) run as workers instead of
    # relaunching the whole GUI.
    multiprocessing.freeze_support()
    main()
