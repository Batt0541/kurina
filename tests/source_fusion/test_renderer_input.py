"""Renderer transport controls independent of local FFmpeg and font availability."""
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from kurina.source_fusion import renderer_input as ri


class RendererInputTests(unittest.TestCase):
    def invoke(self, code=0, frames=b"rgb", stderr=b"", timestamps=None, timeout=False):
        data = b"\xef\xbb\xbf[Script Info]\r\n; trailing spaces  \r\n"
        env = {"FFREPORT": "file=report.log"}
        with tempfile.TemporaryDirectory(prefix="Kurina's test [a],b:") as folder:
            parent = Path(folder)
            source = parent / "source.ass"
            source.write_bytes(data)

            def child(args, **opts):
                cwd = Path(opts["cwd"])
                self.assertEqual(cwd.parent, parent)
                self.assertFalse(cwd.stat().st_mode & 0o077)
                path = cwd / "input.ass"
                self.assertEqual(path.read_bytes(), data)
                self.assertFalse(path.stat().st_mode & 0o077)
                self.assertFalse(opts["shell"])
                self.assertEqual(opts["stdin"], subprocess.DEVNULL)
                self.assertNotIn("FFREPORT", opts["env"])
                self.assertNotIn(folder, " ".join(args))
                self.assertIn("subtitles=filename=input.ass", args[args.index("-i")+1])
                self.assertEqual(args[-1], "pipe:1")
                if timeout:
                    raise subprocess.TimeoutExpired(args, 30)
                return subprocess.CompletedProcess(args, code, frames, stderr)

            with patch.object(tempfile, "tempdir", folder), patch.object(
                    subprocess, "run", side_effect=child) as run:
                try:
                    return ri.render("/test path/ffmpeg", data, "color", (1, 1), env,
                                     timestamps=timestamps)
                finally:
                    run.assert_called_once()
                    self.assertEqual(list(parent.iterdir()), [source])
                    self.assertEqual(source.read_bytes(), data)

    def test_exact_private_input_and_cleanup(self):
        self.assertEqual(self.invoke(), (b"rgb", ""))

    def test_process_failure_bounded_and_cleaned(self):
        with self.assertRaisesRegex(ValueError, "process failure .*exit 8.*failed encoder") as err:
            self.invoke(8, stderr=b"failed encoder\n" + b"noise\n"*5000)
        self.assertLess(len(str(err.exception)), 800)

    def test_subtitles_input_failure(self):
        with self.assertRaisesRegex(ValueError, "subtitles filter input failure.*Unable to open"):
            self.invoke(1, stderr=b"[Parsed_subtitles_1] Unable to open input.ass")

    def test_missing_filter_stderr(self):
        with self.assertRaisesRegex(ValueError, "Renderer unavailable.*exit 8.*No such filter"):
            self.invoke(8, stderr=b"No such filter: 'subtitles'")

    def test_timeout_cleanup(self):
        with self.assertRaisesRegex(ValueError, "timed out"):
            self.invoke(timeout=True)

    def test_frame_count(self):
        with self.assertRaisesRegex(ValueError, "frame count mismatch"):
            self.invoke(frames=b"")

    def test_timestamp(self):
        with self.assertRaisesRegex(ValueError, "timestamp mismatch"):
            self.invoke(stderr=b"time_base: 1/1000\n[showinfo] n: 0 pts: 42", timestamps=(41,))

    def test_missing_binary(self):
        with patch.object(ri.shutil, "which", return_value=None):
            with self.assertRaisesRegex(ValueError, "executable not found"):
                ri.renderer({})

    def test_linux_missing_filter(self):
        with patch.object(ri.sys, "platform", "linux"), patch.object(
                ri.shutil, "which", return_value="/usr/bin/ffmpeg"), patch.object(
                ri, "_run", return_value=(b"... ass V->V", "")):
            with self.assertRaisesRegex(ValueError, "lacks the libass subtitles filter"):
                ri.renderer({})

    def test_homebrew_full_when_standard_lacks_subtitles(self):
        full = "/opt/homebrew/opt/ffmpeg-full/bin/ffmpeg"
        with patch.object(ri.sys, "platform", "darwin"), patch.object(
                ri.shutil, "which", side_effect=["/opt/homebrew/bin/ffmpeg", full]), patch.object(
                ri, "_run", side_effect=[(b"", ""), (b" .. subtitles V->V", "")]):
            self.assertEqual(ri.renderer({}), full)
