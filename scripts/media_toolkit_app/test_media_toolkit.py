import json
import os
import shutil
import subprocess
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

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
