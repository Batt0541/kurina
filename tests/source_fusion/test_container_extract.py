"""Simulated stage boundaries with real temporary files and production readiness."""
from contextlib import ExitStack, redirect_stderr, redirect_stdout
from dataclasses import FrozenInstanceError, replace
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
import stat
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from kurina.source_fusion import cli, cli_evidence, collector as c, collector_cli, publish, orchestrator
from kurina.source_fusion import container_inspect as ci, container_extract as ce
from .test_container_inspect import metadata, encoded
from .test_font_authority import collection, sfnt
from .test_publication import fixture
from .test_render_validation import FONT, script


class ExtractionTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.root = Path(stack.enter_context(TemporaryDirectory())).resolve()
        self.mkv = self.root / "source.mkv"
        self.mkv.write_bytes(b"synthetic immutable input")
        self.raw = script().encode()
        self.font = sfnt(family=FONT)
        self.data = metadata()
        self.data["attachments"][0]["size"] = len(self.font)
        self.out = self.root / "result.json"
        self.req = c.LiveRequest(self.mkv, 4, "E1", label="one", language="eng", output=self.out)
        self.work = None
        self.commands = []
        self.after = lambda mode: None
        def discover(name):
            return ci.Tool(Path(name), "b"*64, name + " v1")
        stack.enter_context(patch.object(ci, "discover", discover))
        stack.enter_context(patch.object(ci, "invoke", self.invoke))
        stack.enter_context(patch.object(c, "_tool", return_value="c"*64))
        self.base = fixture(script())
        self.host = stack.enter_context(patch.object(c.render_validation, "validate",
                                                     return_value=self.base.host))
        def control(raw, candidate, plan, root, pins, **options):
            result = replace(self.base.controlled, provenance=pins)
            if not pins[0].track:
                return replace(result, associated=False, verdict=c.controlled_render.Verdict.PROVENANCE_UNVERIFIED)
            return result
        self.control = stack.enter_context(patch.object(c.controlled_render, "validate", side_effect=control))

    def invoke(self, tool, path, identity, options, *, workspace=None, **kwargs):
        if not options:
            return encoded(self.data)
        self.commands.append(options)
        self.work = workspace
        for item in options[1:]:
            target = workspace / item.split(":", 1)[1]
            target.write_bytes(self.raw if options[0] == "tracks" else self.font)
        self.after(options[0])

    def extract(self, track=4):
        return ce.extract(ci.inspect(self.mkv), track)

    def rejected(self):
        with self.assertRaises((ValueError, OSError)):
            c.collect(self.req)
        self.assertFalse(self.out.exists())
        if self.work:
            self.assertFalse(self.work.exists())

    def test_explicit_id(self):
        with redirect_stderr(StringIO()), self.assertRaises(SystemExit):
            collector_cli.main(["--episode", "E1", "--container", str(self.mkv)])
        self.assertFalse(self.commands)

    def test_repeated_id(self):
        with redirect_stderr(StringIO()), self.assertRaises(SystemExit):
            collector_cli.main(["--episode", "E1", "--container", str(self.mkv),
                                "--track-id", "4", "--track-id", "4"])

    def test_no_unknown_track(self):
        self.req = replace(self.req, track_id=7)
        self.rejected()
        self.assertFalse(self.commands)

    def test_no_automatic_fallback(self):
        self.req = replace(self.req, track_id=None)
        self.rejected()
        self.assertFalse(self.commands)

    def test_non_subtitle(self):
        self.data["tracks"][0]["type"] = "video"
        self.rejected()

    def test_other_subtitle(self):
        self.data["tracks"][0]["properties"]["codec_id"] = "S_TEXT/UTF8"
        self.rejected()

    def test_ssa_identified_but_not_transformed(self):
        self.data["tracks"][0]["properties"]["codec_id"] = "S_TEXT/SSA"
        self.raw = self.raw.replace(b"V4+ Styles", b"V4 Styles")
        with self.extract() as extraction:
            self.assertEqual(extraction.subtitle.suffix, ".ssa")
        self.rejected()

    def test_codec_mismatch(self):
        self.raw = self.raw.replace(b"V4+ Styles", b"V4 Styles")
        self.rejected()

    def test_exact_bytes(self):
        self.raw = b"\xef\xbb\xbf" + self.raw.replace(b"\n", b"\r\n")
        with self.extract() as extraction:
            self.assertEqual(extraction.digest, sha256(self.raw).hexdigest())
            self.assertEqual(extraction.subtitle.read_bytes(), self.raw)

    def test_binding(self):
        with self.extract() as live:
            binding = live.binding()
            self.assertEqual(binding["track"]["uid"], 123)
            self.assertEqual(binding["track"]["title"], "Forced in title")
            self.assertEqual(binding["track"]["language"], "eng")
            self.assertEqual(binding["container"], sha256(self.mkv.read_bytes()).hexdigest())
            self.assertEqual(binding["mkvextract"]["version"], "mkvextract v1")

    def test_wrong_digest(self):
        self.req = replace(self.req, expected_digest="0"*64)
        self.rejected()
        self.assertFalse(self.commands)

    def test_wrong_uid(self):
        self.req = replace(self.req, expected_uid=321)
        self.rejected()
        self.assertFalse(self.commands)

    def test_unavailable_uid(self):
        del self.data["tracks"][0]["properties"]["uid"]
        self.req = replace(self.req, expected_uid=123)
        self.rejected()

    def test_wrong_language(self):
        self.req = replace(self.req, language="fr")
        self.rejected()

    def test_wrong_flag(self):
        self.req = replace(self.req, role="Forced")
        self.rejected()

    def test_asset_pin(self):
        with self.extract() as live:
            item, = live.attachments
            self.assertEqual(item.digest, sha256(self.font).hexdigest())
            self.assertEqual(item.asset.digest, item.digest)
            self.assertEqual(item.length, len(self.font))
            self.assertEqual(len(item.asset.faces), 1)

    def test_ttf(self):
        with self.extract() as live:
            self.assertTrue(live.attachments[0].asset.path.endswith(".ttf"))

    def test_otf(self):
        self.font = b"OTTO" + self.font[4:]
        with self.extract() as live:
            self.assertTrue(live.attachments[0].asset.path.endswith(".otf"))

    def test_ttc(self):
        self.font = collection()
        self.data["attachments"][0]["size"] = len(self.font)
        with self.extract() as live:
            self.assertEqual(len(live.attachments[0].asset.faces), 2)
            self.assertTrue(live.attachments[0].asset.path.endswith(".ttc"))

    def test_otc(self):
        self.font = collection()
        self.font = self.font[:20] + b"OTTO" + self.font[24:]
        self.data["attachments"][0]["size"] = len(self.font)
        with self.extract() as live:
            self.assertTrue(live.attachments[0].asset.path.endswith(".otc"))

    def test_non_font(self):
        self.font = b"image"
        self.data["attachments"][0].update(file_name="poster.png", content_type="image/png", size=5)
        with self.extract() as live:
            self.assertIsNone(live.attachments[0].asset)
        self.assertEqual(c.collect(self.req).verdict, "BLOCKED")
        self.control.assert_not_called()

    def test_fake_font(self):
        self.font = b"x"*len(self.font)
        self.rejected()

    def test_invalid_sfnt(self):
        self.font = b"OTTO" + b"x"*(len(self.font)-4)
        self.rejected()

    def test_wrong_attachment_size(self):
        self.data["attachments"][0]["size"] += 1
        self.rejected()

    def test_duplicate_names_and_bytes(self):
        item = self.data["attachments"][0]
        self.data["attachments"].append(dict(item, id=2, properties={"uid": 777}))
        with self.extract() as live:
            a, b = live.attachments
            self.assertEqual(a.digest, b.digest)
            self.assertNotEqual(a.asset.path, b.asset.path)
            self.assertNotEqual(a.attachment.uid, b.attachment.uid)

    def test_metadata_never_controls_paths(self):
        for name in ("../../outside.ttf", "/etc/file.ttf", "@args", "weird\\path"):
            self.data["attachments"][0].update(file_name=name)
            with self.extract() as live:
                self.assertEqual(live.attachments[0].attachment.filename, name)
                self.assertEqual(self.commands[-1], ["attachments", "1:attachment-1.bin"])

    def test_private(self):
        with self.extract() as live:
            self.assertEqual(stat.S_IMODE(self.work.stat().st_mode), 0o700)
            self.assertFalse(self.work.is_relative_to(self.root))
            self.assertEqual(list(self.root.iterdir()), [self.mkv])
        self.assertFalse(live.subtitle.parent.exists())

    def test_child_failure(self):
        def fail(mode):
            raise ci.ContainerError("tool_timeout")
        self.after = fail
        self.rejected()

    def test_missing_extraction(self):
        def missing(mode):
            (self.work / "track.ass").unlink()
        self.after = missing
        self.rejected()

    def test_symlink_output(self):
        def substitute(mode):
            if mode == "tracks":
                (self.work / "track.ass").unlink()
                (self.work / "track.ass").symlink_to(self.mkv)
        self.after = substitute
        self.rejected()

    def test_replaced_during_subtitle(self):
        def substitute(mode):
            other = self.root / "new"
            other.write_bytes(self.mkv.read_bytes())
            other.replace(self.mkv)
        self.after = substitute
        self.rejected()
        self.assertEqual(len(self.commands), 1)

    def test_modified_during_subtitle(self):
        self.after = lambda mode: self.mkv.write_bytes(b"changed")
        self.rejected()

    def test_modified_during_attachment(self):
        def change(mode):
            if mode == "attachments":
                self.mkv.write_bytes(b"changed")
        self.after = change
        self.rejected()

    def test_replaced_during_attachment(self):
        def change(mode):
            if mode == "attachments":
                p = self.root / "other"
                p.write_bytes(self.mkv.read_bytes())
                p.replace(self.mkv)
        self.after = change
        self.rejected()

    def test_mutation_before_gate(self):
        def change(*args, **kwargs):
            self.mkv.write_bytes(b"changed")
            return self.base.host
        self.host.side_effect = change
        with patch.object(c.publication, "evaluate_publication_readiness", side_effect=AssertionError):
            self.rejected()

    def test_replaced_after_gate(self):
        original = c.publication.evaluate_publication_readiness
        def replace_input(*args):
            decision = original(*args)
            new = self.root / "copy"
            new.write_bytes(self.mkv.read_bytes())
            new.replace(self.mkv)
            return decision
        with patch.object(c.publication, "evaluate_publication_readiness", replace_input):
            self.rejected()

    def test_mutated_extracted_attachment(self):
        def change(*args, **kwargs):
            (self.work / "attachment-1.bin").write_bytes(b"changed")
            return self.base.host
        self.host.side_effect = change
        self.rejected()

    def test_source_mismatch(self):
        other = self.root / "track.ass"
        other.write_bytes(self.raw + b"\n")
        self.req = replace(self.req, external=other)
        self.rejected()

    def test_related_revision(self):
        self.base = fixture(script() + "\n")
        self.host.return_value = self.base.host
        other = self.root / "track.ass"
        other.write_bytes(self.raw + b"\n")
        result = c.collect(replace(self.req, external=other, related=True))
        self.assertEqual(result.verdict, "REVIEW")
        self.assertIsNone(result.bundle.scope.track)
        self.assertIn("unverified_track_provenance", result.reasons)

    def test_explicit_external(self):
        other = self.root / "track.ass"
        other.write_bytes(self.raw)
        result = c.collect(replace(self.req, external=other, expected_uid=123))
        self.assertEqual(result.verdict, "READY")
        self.assertEqual(result.bundle.scope.extraction, sha256(self.raw).hexdigest())

    def test_immutable(self):
        with self.extract() as live, self.assertRaises(FrozenInstanceError):
            live.digest = ""
        with self.assertRaises(FrozenInstanceError):
            self.req.track_id = 5
        with self.assertRaises(FrozenInstanceError):
            c.collect(self.req).pin = ""

    def test_repeat(self):
        a = c.collect(self.req)
        b = c.collect(replace(self.req, output=None))
        self.assertTrue(a.payload == b.payload)
        self.assertEqual(a.pin, b.pin)
        self.assertNotIn(str(self.work).encode(), a.payload)
        self.assertNotIn(str(self.mkv).encode(), a.payload)

    def test_coretext(self):
        self.host.return_value = replace(self.base.host, renderer="ffmpeg version test / a / b / coretext")
        result = c.collect(self.req)
        self.assertEqual(result.verdict, "UNSUPPORTED")
        self.assertTrue(result.bundle.evidence.assets)
        self.assertEqual(result.bundle.scope.track, "4")
        self.control.assert_not_called()

    def test_cli(self):
        with redirect_stdout(StringIO()) as out:
            code = collector_cli.main(["--container", str(self.mkv), "--episode", "E1",
                                       "--track-id", "4", "--json"])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out.getvalue())["track"], "4")
        self.assertNotIn("Dialogue:", out.getvalue())
        self.assertNotIn("font.ttf", out.getvalue())
        self.assertFalse(self.out.exists())

    def test_live_archive_conflict(self):
        with redirect_stderr(StringIO()), self.assertRaises(SystemExit):
            collector_cli.main(["--episode", "E1", "--container", str(self.mkv),
                                "--track-id", "4", "--extracted", "other.ass"])

    def test_no_publication_or_remux(self):
        with ExitStack() as stack:
            for module, name in [(cli, "main"), (publish, "publish_candidate"),
                                 (orchestrator, "run_source_fusion")]:
                stack.enter_context(patch.object(module, name, side_effect=AssertionError(name)))
            for name in ("build_mkvmerge_command", "validate_output", "process_plan"):
                stack.enter_context(patch("kurina.engine.runtime." + name, side_effect=AssertionError))
            c.collect(self.req)

    def test_no_persistence(self):
        before = ci.snapshot(self.mkv)
        mode = self.mkv.stat().st_mode
        c.collect(replace(self.req, output=None))
        self.assertEqual(before, ci.snapshot(self.mkv))
        self.assertEqual(mode, self.mkv.stat().st_mode)
        self.assertEqual(list(self.root.iterdir()), [self.mkv])

    def test_tampering(self):
        result = c.collect(self.req)
        self.out.write_bytes(result.payload + b" ")
        with self.assertRaises(ci.Stale):
            cli_evidence.load(self.out, result.pin)

    def test_normal_ui(self):
        import subprocess
        import sys
        subprocess.run([sys.executable, "-c", "import kurina.ui, sys; "
                        "assert 'kurina.source_fusion.container_extract' not in sys.modules"], check=True)


class LiveToolTests(unittest.TestCase):
    def test_synthetic_live_bundle(self):
        import shutil
        import subprocess
        if not all(shutil.which(x) for x in ("mkvmerge", "mkvextract", "ffmpeg", "fc-match")):
            self.skipTest("Requires MKVToolNix, FFmpeg and fontconfig")
        font = Path(subprocess.check_output(["fc-match", "-f", "%{file}", FONT], text=True))
        if font.name != "DejaVuSans.ttf":
            self.skipTest("Requires DejaVu Sans")
        with TemporaryDirectory() as tmp, patch.object(publish, "publish_candidate",
                                                       side_effect=AssertionError):
            root = Path(tmp).resolve()
            source, movie, exact, output = (root / name for name in
                                            ("input.ass", "test.mkv", "exact.ass", "bundle.json"))
            source.write_text(script(), encoding="utf-8")
            # Test fixture creation only. Independent extraction is the byte oracle.
            subprocess.run(["mkvmerge", "-q", "-o", movie, "--language", "0:eng", source,
                            "--attach-file", font], check=True, timeout=30)
            before = ci.snapshot(movie)
            subprocess.run(["mkvextract", movie, "tracks", f"0:{exact}"], check=True, timeout=30)
            info = ci.inspect(movie)
            request = c.LiveRequest(movie, 0, "E1", expected_uid=info.tracks[0].uid,
                                    expected_digest=before.digest, output=output)
            result = c.collect(request)
            self.assertEqual(result.bundle.scope.extraction, sha256(exact.read_bytes()).hexdigest())
            self.assertEqual(result.bundle.scope.container, before.digest)
            self.assertEqual(len(result.bundle.evidence.assets), 1)
            self.assertEqual(result.pin, c.collect(replace(request, output=None)).pin)
            with redirect_stdout(StringIO()):
                code = cli.main([str(exact), "--evidence", str(output),
                                 "--trusted-sha256", result.pin, "--json"])
            if result.provider == "fontconfig":
                self.assertEqual(result.verdict, "READY")
                self.assertEqual(code, 0)
            else:
                self.assertEqual(result.verdict, "UNSUPPORTED")
                self.assertEqual(code, 5)
            self.assertEqual(ci.snapshot(movie), before)
            self.assertEqual(set(root.iterdir()), {source, movie, exact, output})

    def test_descriptor_tools_without_renderer(self):
        """Real inspection and extraction even on hosts without fontconfig."""
        import subprocess
        try:
            merge = ci.discover("mkvmerge")
            ci.discover("mkvextract")
        except ci.ContainerError as exc:
            if str(exc) in ("missing_mkvmerge", "missing_mkvextract"):
                self.skipTest(str(exc))
            raise
        with TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            source = root / "input.ass"
            source.write_text(script(), encoding="utf-8")
            movie = root / "episode ; $(exit 1).mkv"
            attachment = root / "note.txt"
            attachment.write_bytes(b"synthetic attachment")
            subprocess.run([merge.path, "-q", "-o", movie, source,
                            "--attachment-mime-type", "text/plain", "--attach-file", attachment],
                           check=True, timeout=30)
            before = ci.snapshot(movie)
            info = ci.inspect(movie)
            self.assertEqual(info.identity, before)
            with ce.extract(info, 0, uid=info.tracks[0].uid) as live:
                self.assertEqual(live.digest, sha256(live.subtitle.read_bytes()).hexdigest())
                self.assertEqual(live.attachments[0].digest, sha256(attachment.read_bytes()).hexdigest())
                self.assertEqual(live.binding()["container"], before.digest)
            self.assertFalse(live.subtitle.parent.exists())
            self.assertEqual(ci.snapshot(movie), before)
            self.assertEqual(set(root.iterdir()), {source, movie, attachment})
