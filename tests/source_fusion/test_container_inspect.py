"""Portable MKVToolNix identity, parsing and subprocess guard tests."""
from contextlib import redirect_stdout
from dataclasses import FrozenInstanceError, replace
from hashlib import sha256
from io import StringIO
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from kurina.source_fusion import container_inspect as ci


def metadata():
    return dict(container=dict(type="Matroska", recognized=True, supported=True),
                tracks=[dict(id=4, type="subtitles", codec="SubStationAlpha", properties=dict(
                    uid=123, codec_id="S_TEXT/ASS", language="eng", language_ietf="en-US",
                    track_name="Forced in title", default_track=True, forced_track=False,
                    compression="zlib", encoding="UTF-8", content_encoding="test",
                    codec_private_data="Dialogue: invisible"))],
                attachments=[dict(id=1, file_name="font.ttf", content_type="font/ttf",
                                  description="display", size=512, properties=dict(uid=432))])


def encoded(data):
    return json.dumps(data).encode()


class InspectionTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.source = self.root / "episode ; $.mkv"
        self.source.write_bytes(b"synthetic test bytes")
        self.info = metadata()
        self.tool = ci.Tool(Path(sys.executable).resolve(), "a"*64, "mkvmerge v1")

    def inspect(self):
        with patch.object(ci, "discover", return_value=self.tool), \
                patch.object(ci, "invoke", return_value=encoded(self.info)):
            return ci.inspect(self.source)

    def test_merge_discovery(self):
        with patch("shutil.which", return_value=sys.executable), patch.object(
                ci, "_run", return_value=b"mkvmerge v1\n"):
            self.assertEqual(ci.discover("mkvmerge").digest, ci._tool_hash(self.tool.path))

    def test_extract_homebrew(self):
        with patch.object(sys, "platform", "darwin"), patch("shutil.which", side_effect=[
                None, None, sys.executable]) as which, patch.object(ci, "_run", return_value=b"mkvextract v2"):
            self.assertEqual(ci.discover("mkvextract").version, "mkvextract v2")
            which.assert_called_with("/usr/local/bin/mkvextract")

    def test_no_merge(self):
        with patch("shutil.which", return_value=None), self.assertRaisesRegex(ci.ContainerError, "missing_mkvmerge"):
            ci.discover("mkvmerge")

    def test_no_extract(self):
        with patch("shutil.which", return_value=None), self.assertRaisesRegex(ci.ContainerError, "missing_mkvextract"):
            ci.discover("mkvextract")

    def test_wrong_version(self):
        with patch("shutil.which", return_value=sys.executable), patch.object(
                ci, "_run", return_value=b"other v1"), self.assertRaises(ci.ContainerError):
            ci.discover("mkvmerge")

    def test_binary_changed(self):
        with patch("shutil.which", return_value=sys.executable), patch.object(
                ci, "_tool_hash", side_effect=["a", "b"]), patch.object(ci, "_run", return_value=b"mkvmerge v1"), \
                self.assertRaises(ci.Stale):
            ci.discover("mkvmerge")

    def test_immutable(self):
        with self.assertRaises(FrozenInstanceError):
            self.inspect().tracks[0].id = 2

    def test_exact_hash(self):
        result = self.inspect()
        self.assertEqual(result.identity.digest, sha256(self.source.read_bytes()).hexdigest())
        self.assertEqual(result.identity.size, self.source.stat().st_size)
        self.assertEqual(result.identity.device, self.source.stat().st_dev)
        self.assertEqual(result.identity.inode, self.source.stat().st_ino)

    def test_track_metadata(self):
        t, = self.inspect().tracks
        self.assertEqual((t.id, t.uid, t.type, t.codec_id), (4, 123, "subtitles", "S_TEXT/ASS"))
        self.assertEqual((t.language, t.language_ietf, t.title), ("eng", "en-US", "Forced in title"))
        self.assertEqual((t.encoding, t.compression, t.content_encoding), ("UTF-8", "zlib", "test"))

    def test_flags_ignore_title(self):
        t, = self.inspect().tracks
        self.assertFalse(t.forced)
        self.assertTrue(t.default)

    def test_attachment_fields(self):
        self.assertEqual(self.inspect().attachments, (
            ci.Attachment(1, 432, "font.ttf", "font/ttf", 512, "display"),))

    def test_uid_absent(self):
        del self.info["attachments"][0]["properties"]
        del self.info["tracks"][0]["properties"]["uid"]
        result = self.inspect()
        self.assertIsNone(result.tracks[0].uid)
        self.assertIsNone(result.attachments[0].uid)

    def test_malformed(self):
        for data in (b"{", b'{"a":1,"a":2}', b'{"x":NaN}', b"null", b"[]", b"\xff"):
            with self.subTest(data=data), self.assertRaises(ci.ContainerError):
                ci.parse(data)

    def test_wrong_container(self):
        self.info["container"]["type"] = "AVI"
        with self.assertRaises(ci.ContainerError):
            self.inspect()

    def test_warning(self):
        self.info["warnings"] = ["problem"]
        with self.assertRaises(ci.ContainerError):
            self.inspect()

    def test_track_limit(self):
        self.info["tracks"] *= 257
        with self.assertRaisesRegex(ci.ContainerError, "count"):
            self.inspect()

    def test_attachment_limit(self):
        self.info["attachments"] *= 513
        with self.assertRaisesRegex(ci.ContainerError, "count"):
            self.inspect()

    def test_total_limit(self):
        self.info["attachments"] = [dict(id=i, file_name="x", content_type="a", size=64 << 20)
                                    for i in range(9)]
        with self.assertRaisesRegex(ci.ContainerError, "size"):
            self.inspect()

    def test_size_limit(self):
        for size in (0, -1, True, 1.5, (64 << 20)+1):
            self.info["attachments"][0]["size"] = size
            with self.assertRaises(ci.ContainerError):
                self.inspect()

    def test_duplicate_track(self):
        self.info["tracks"] *= 2
        with self.assertRaisesRegex(ci.ContainerError, "duplicate"):
            self.inspect()

    def test_duplicate_uid(self):
        self.info["attachments"].append(dict(self.info["attachments"][0], id=2))
        with self.assertRaisesRegex(ci.ContainerError, "duplicate"):
            self.inspect()

    def test_duplicate_attachment_id(self):
        self.info["attachments"] *= 2
        with self.assertRaisesRegex(ci.ContainerError, "duplicate"):
            self.inspect()

    def test_nul(self):
        self.info["attachments"][0]["file_name"] = "x\x00y"
        with self.assertRaises(ci.ContainerError):
            self.inspect()

    def test_invalid_flag(self):
        self.info["tracks"][0]["properties"]["forced_track"] = "false"
        with self.assertRaises(ci.ContainerError):
            self.inspect()

    def test_portable(self):
        a = self.inspect()
        b = replace(a, path=Path("elsewhere"), identity=replace(a.identity, inode=44, modified=2))
        self.assertEqual(encoded(a.portable()), encoded(b.portable()))
        self.assertNotIn(str(self.root), json.dumps(a.portable()))

    def test_identity_change(self):
        a = self.inspect()
        for change in (dict(version="other"), dict(digest="0"*64)):
            self.assertNotEqual(a.portable(), replace(a, tool=replace(a.tool, **change)).portable())

    def test_inspection_only(self):
        before = self.source.stat()
        result = self.inspect()
        with patch.object(ci, "inspect", return_value=result), redirect_stdout(StringIO()) as out:
            self.assertEqual(ci.main([str(self.source), "--json"]), 0)
        self.assertEqual(json.loads(out.getvalue()), result.portable())
        self.assertNotIn("Dialogue", out.getvalue())
        self.assertEqual(list(self.root.iterdir()), [self.source])
        self.assertEqual(ci._stat(before), ci._stat(self.source.stat()))

    def test_symlink(self):
        p = self.root / "alias.mkv"
        p.symlink_to(self.source)
        with self.assertRaises(OSError):
            ci.snapshot(p)

    def test_replacement_during_inspection(self):
        def replace_file(*args):
            other = self.root / "replacement"
            other.write_bytes(self.source.read_bytes())
            other.replace(self.source)
            return encoded(self.info)
        with patch.object(ci, "discover", return_value=self.tool), patch.object(
                ci, "invoke", replace_file), self.assertRaises(ci.Stale):
            ci.inspect(self.source)

    def test_no_output_arguments(self):
        tool = replace(self.tool, digest=ci._tool_hash(self.tool.path))
        with patch.object(ci, "_run", return_value=b"") as run:
            ci.invoke(tool, self.source, ci.snapshot(self.source), ())
        argv = run.call_args.args[0][-3:]
        self.assertEqual(argv[1], "-J")
        self.assertEqual(len(argv), 3)
        self.assertTrue(argv[2].startswith("/dev/fd/"))

    def test_timeout(self):
        with self.assertRaisesRegex(ci.ContainerError, "timeout"):
            ci._run([sys.executable, "-c", "import time; time.sleep(2)"], .05, 32)

    def test_stdout_limit(self):
        with self.assertRaisesRegex(ci.ContainerError, "limit"):
            ci._run([sys.executable, "-c", "print('x'*2000)"], 5, 32)

    def test_stderr_limit(self):
        with self.assertRaisesRegex(ci.ContainerError, "limit"):
            ci._run([sys.executable, "-c", "import sys; sys.stderr.write('x'*5000000)"], 5, 32)

    def test_no_shell(self):
        with patch("subprocess.Popen", wraps=subprocess.Popen) as proc:
            ci._run([sys.executable, "-c", "pass"], 5, 32)
        self.assertFalse(proc.call_args.kwargs.get("shell"))
        self.assertIsInstance(proc.call_args.args[0], list)
