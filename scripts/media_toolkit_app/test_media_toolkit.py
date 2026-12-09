import json
import os
import queue
import shutil
import ssl
import subprocess
import tempfile
import threading
import unittest
import wave
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest.mock import patch

ServerSSLContext = ssl.SSLContext

import media_toolkit as app


class MediaToolkitTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)
        self.source = self.directory / "source.wav"
        with wave.open(str(self.source), "wb") as audio:
            audio.setnchannels(2)
            audio.setsampwidth(2)
            audio.setframerate(16000)
            audio.writeframes(b"\0" * 6400)

    def test_settings_reject_nonfinite_and_nonpositive_values(self):
        for start, duration in (("nan", "45"), ("0", "inf"), ("-1", "2"), ("0", "0")):
            with self.subTest(start=start, duration=duration), self.assertRaises(ValueError):
                app.parse_settings(start, duration)
        self.assertEqual(app.parse_settings("1.5", "2"), (1.5, 2.0))

    def test_transcript_uses_shared_suffix_and_preserves_existing_text(self):
        old_text = self.directory / "source_transcript.txt"
        old_text.write_text("existing", encoding="utf-8")
        segment = app.auto_shorts.TranscriptSegment(2.2, 65.9, "hello")
        with patch.object(app.auto_shorts, "extract_audio", return_value=self.source), \
             patch.object(app.auto_shorts, "transcribe_audio", return_value=[segment]) as transcribe:
            paths = app.process_file(self.source, app.MODES[1], "ffmpeg", model="small")
        self.assertEqual([p.name for p in paths], ["source_transcript_1.json", "source_transcript_1.txt"])
        self.assertEqual(old_text.read_text(encoding="utf-8"), "existing")
        self.assertEqual(json.loads(paths[0].read_text(encoding="utf-8"))[0]["text"], "hello")
        self.assertEqual(paths[1].read_text(encoding="utf-8"), "[00:00:02 - 00:01:05] hello\n")
        transcribe.assert_called_once_with(self.source, model_size="small")

    @unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg is required")
    def test_audio_conversion_and_existing_output(self):
        existing = self.directory / "source_YouCut.wav"
        existing.write_bytes(b"existing")
        output = app.process_file(self.source, app.MODES[2], shutil.which("ffmpeg"))[0]
        self.assertEqual(output.name, "source_YouCut_1.wav")
        self.assertEqual(existing.read_bytes(), b"existing")
        with wave.open(str(output), "rb") as audio:
            self.assertEqual((audio.getnchannels(), audio.getframerate(), audio.getsampwidth()), (1, 48000, 2))

    def test_video_validates_duration_before_calling_pipeline(self):
        with patch.object(app, "probe_video", return_value=10), \
             patch.object(app.auto_shorts, "cut_and_format_clip") as convert:
            with self.assertRaises(ValueError):
                app.process_file(self.source, app.MODES[0], "ffmpeg", "ffprobe", start=8, duration=3)
            convert.assert_not_called()

    def test_video_calls_pipeline_and_saves_next_to_input(self):
        def fake_cut(source, clip, output_dir, output_filename):
            self.assertEqual((clip.start, clip.end), (1, 3))
            result = output_dir / output_filename
            result.write_bytes(b"video")
            return result

        with patch.object(app, "probe_video", return_value=10), \
             patch.object(app.auto_shorts, "cut_and_format_clip", side_effect=fake_cut):
            output = app.process_file(self.source, app.MODES[0], "ffmpeg", "ffprobe", start=1, duration=2)[0]
        self.assertEqual(output, self.directory / "source_9_16.mp4")
        self.assertEqual(output.read_bytes(), b"video")

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "ffmpeg/ffprobe required")
    def test_probe_rejects_non_16_9_video(self):
        video = self.directory / "square.mp4"
        subprocess.run(
            [shutil.which("ffmpeg"), "-loglevel", "error", "-f", "lavfi", "-i", "color=size=64x64:duration=1",
             "-c:v", "libx264", str(video)], check=True,
        )
        with self.assertRaisesRegex(ValueError, "not approximately 16:9"):
            app.probe_video(video, shutil.which("ffprobe"))

    def test_youtube_url_validation(self):
        for url in ("https://www.youtube.com/watch?v=abc&list=xyz", "https://youtu.be/abc",
                    "https://youtube.com/shorts/abc"):
            app.validate_youtube_url(url)
        for url in ("https://youtube.com.example.org/watch?v=abc", "file:///tmp/video",
                    "https://user@youtube.com/watch?v=abc", "https://youtube.com/playlist?list=xyz"):
            with self.subTest(url=url), self.assertRaises(ValueError):
                app.validate_youtube_url(url)

    def test_download_uses_pipeline_format_and_preserves_existing_file(self):
        existing = self.directory / "YouTube_abc123.mp4"
        existing.write_bytes(b"existing")
        observed_options = {}

        class FakeDownloader:
            def __init__(self, options):
                observed_options.update(options)

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def extract_info(self, url, download):
                self_url = "https://youtu.be/abc123"
                if url != self_url or not download:
                    raise AssertionError("Unexpected download request")
                Path(observed_options["outtmpl"].replace("%(ext)s", "mp4")).write_bytes(b"video")
                return {"id": "abc123"}

        with patch.object(app.yt_dlp, "YoutubeDL", FakeDownloader), \
             patch.object(app, "find_tool", side_effect=lambda name: "/path/node" if name == "node" else None):
            output = app.download_youtube("https://youtu.be/abc123", self.directory, "/path/to/ffmpeg")
        self.assertEqual(output.name, "YouTube_abc123_1.mp4")
        self.assertEqual(output.read_bytes(), b"video")
        self.assertEqual(existing.read_bytes(), b"existing")
        self.assertEqual(observed_options["format"], "bestvideo[height<=1080]+bestaudio/best[height<=1080]")
        self.assertEqual(observed_options["ffmpeg_location"], "/path/to/ffmpeg")
        self.assertEqual(observed_options["js_runtimes"], {"node": {"path": "/path/node"}})
        self.assertTrue(observed_options["noplaylist"])

    def test_download_requires_javascript_runtime(self):
        with patch.object(app, "find_tool", return_value=None), \
             patch.object(app.yt_dlp, "YoutubeDL") as downloader:
            with self.assertRaisesRegex(RuntimeError, "Deno or Node.js"):
                app.download_youtube("https://youtu.be/abc", self.directory, "ffmpeg")
            downloader.assert_not_called()

    @unittest.skipUnless(shutil.which("openssl"), "openssl is required")
    def test_downloader_rejects_untrusted_https_certificate(self):
        class Handler(BaseHTTPRequestHandler):
            def handle(self):
                try:
                    super().handle()
                except ConnectionResetError:
                    pass

        key = self.directory / "server.key"
        certificate = self.directory / "server.pem"
        subprocess.run(
            ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
             "-subj", "/CN=localhost", "-keyout", str(key), "-out", str(certificate)],
            check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        context = ServerSSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(str(certificate), str(key))
        server = HTTPServer(("127.0.0.1", 0), Handler)
        server.socket = context.wrap_socket(server.socket, server_side=True)
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        try:
            with app.yt_dlp.YoutubeDL({"quiet": True, "socket_timeout": 5, "prefer_system_certs": True}) as downloader:
                request = app.yt_dlp.networking.Request(f"https://localhost:{server.server_port}/", method="HEAD")
                with self.assertRaises(app.yt_dlp.networking.exceptions.SSLError):
                    downloader.urlopen(request)
        finally:
            server.shutdown()
            server.server_close()
            thread.join()

    def test_youtube_download_only_and_processing(self):
        url = "https://youtu.be/abc123"
        downloaded = self.directory / "YouTube_abc123.mp4"
        for mode in (app.MODES[3], app.MODES[1]):
            with self.subTest(mode=mode):
                gui = app.MediaToolkit.__new__(app.MediaToolkit)
                gui.events = queue.Queue()
                with patch.object(app, "download_youtube", return_value=downloaded) as download, \
                     patch.object(app, "process_file", return_value=[self.directory / "transcript.txt"]) as process:
                    gui._worker((), mode, "/path/ffmpeg", None, 0, 45, "base", url)
                download.assert_called_once_with(url, Path.home() / "Downloads", "/path/ffmpeg")
                if mode == app.MODES[3]:
                    process.assert_not_called()
                else:
                    process.assert_called_once_with(downloaded, mode, "/path/ffmpeg", None, 0, 45, "base")
                events = list(gui.events.queue)
                self.assertIn(("outputs", [downloaded]), events)
                self.assertIn(("finished", (1, 0)), events)

    def test_download_failure_does_not_run_processing(self):
        gui = app.MediaToolkit.__new__(app.MediaToolkit)
        gui.events = queue.Queue()
        with patch.object(app, "download_youtube", side_effect=RuntimeError("download failed")), \
             patch.object(app, "process_file") as process:
            gui._worker((), app.MODES[1], "ffmpeg", None, 0, 45, "base", "https://youtu.be/abc")
        process.assert_not_called()
        events = list(gui.events.queue)
        self.assertIn(("finished", (0, 1)), events)
        self.assertTrue(any(kind == "log" and "download failed" in value for kind, value in events))


class SetupTests(unittest.TestCase):
    def test_existing_ffmpeg_is_not_reinstalled(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            shutil.copyfile(Path(app.__file__).parent / "setup_mac.sh", root / "setup_mac.sh")
            commands = root / "bin"
            commands.mkdir()
            scripts = {
                "brew": "#!/bin/sh\nexit 42\n",
                "ffmpeg": "#!/bin/sh\necho 'ffmpeg test'\n",
                "ffprobe": "#!/bin/sh\nexit 0\n",
                "python3": (
                    "#!/bin/sh\n"
                    "if [ \"$1\" = -m ]; then\n"
                    "  mkdir -p .venv/bin\n"
                    "  printf '#!/bin/sh\\nexit 0\\n' > .venv/bin/python\n"
                    "  chmod +x .venv/bin/python\n"
                    "fi\n"
                ),
            }
            for name, content in scripts.items():
                executable = commands / name
                executable.write_text(content, encoding="utf-8")
                executable.chmod(0o755)
            env = dict(os.environ, PATH=f"{commands}:/usr/bin:/bin")
            result = subprocess.run(["bash", str(root / "setup_mac.sh")], env=env, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("ffmpeg test", result.stdout)
            self.assertTrue((root / ".venv/bin/python").exists())


if __name__ == "__main__":
    unittest.main()
