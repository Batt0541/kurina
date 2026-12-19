"""Portable collector contracts and opt-in real renderer controls."""
from contextlib import ExitStack, redirect_stdout, redirect_stderr
from dataclasses import FrozenInstanceError, replace
from hashlib import sha256
from io import StringIO
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from kurina.source_fusion import cli, cli_evidence, collector as c, collector_cli
from kurina.source_fusion import collection_stream, controlled_render as cr, orchestrator, publish
from .test_font_authority import sfnt
from .test_publication import fixture
from .test_render_validation import FONT, script


def digest(data):
    return sha256(data).hexdigest()


class CollectorTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.root = Path(stack.enter_context(TemporaryDirectory())).resolve()
        self.source = self.root / "source.ass"
        self.output = self.root / "proof.json"
        self.raw = script().encode()
        self.source.write_bytes(self.raw)
        self.req = c.Request(c.Track(self.source, "one", "en"), "episode")
        self.fixture = fixture(script())
        self.tool = stack.enter_context(patch.object(c, "_tool", return_value="b"*64))
        self.host = stack.enter_context(patch.object(c.render_validation, "validate",
                                                     return_value=self.fixture.host))
        self.render = stack.enter_context(patch.object(cr, "validate", side_effect=self.control))
        self.mkv = self.root / "movie.mkv"
        self.mkv.write_bytes(b"synthetic immutable container")
        self.extract = self.root / "extracted.ass"
        self.extract.write_bytes(self.raw)
        self.pack = c.Pack(self.root, 7, self.extract)
        self.fonts = self.root / "attachments"
        self.fonts.mkdir()
        self.info = {"file_name": self.mkv.name, "tracks": [
            {"id": 7, "type": "subtitles", "properties": {"language": "eng", "codec_id": "S_TEXT/ASS"}}],
            "attachments": []}
        self.record = self.root / "mkvmerge-identification.json"
        self.checks = self.root / "attachments.sha256"
        self.manifest = self.root / "source-mkv.sha256"
        self.manifest.write_text(f"{digest(self.mkv.read_bytes())}  movie.mkv\n")
        self.add_font(1)
        self.packed = replace(self.req, pack=self.pack)

    def add_font(self, number, data=None):
        data = data or sfnt(family=FONT)
        name = f"{number:03d}_font.ttf"
        (self.fonts / name).write_bytes(data)
        self.info["attachments"].append(dict(id=number, file_name="font.ttf", size=len(data),
                                             content_type="font/ttf", properties={"uid": number + 10}))
        self.record.write_text(json.dumps(self.info))
        with self.checks.open("a") as out:
            out.write(f"{digest(data)}  {name}\n")

    def control(self, raw, candidate, plan, root, pins, **options):
        result = self.fixture.controlled
        if not pins[0].track:
            result = replace(result, associated=False, verdict=cr.Verdict.PROVENANCE_UNVERIFIED)
        return replace(result, provenance=pins)

    def write(self, request=None):
        return c.collect(replace(request or self.req, output=self.output))

    def test_standalone(self):
        result = c.collect(self.req)
        self.assertEqual(result.verdict, "BLOCKED")
        self.assertEqual(result.completeness, "MISSING_REQUIRED")
        self.assertFalse(result.bundle.scope.container)

    def test_semantics(self):
        self.assertEqual(c.collect(self.req).bundle.evidence.analysis, self.fixture.analysis)

    def test_plan(self):
        self.assertEqual(c.collect(self.req).bundle.evidence.plan, self.fixture.plan)

    def test_candidate(self):
        r = c.collect(self.req)
        self.assertEqual(r.bundle.receipt.candidate, digest(self.fixture.transformation.candidate))
        self.assertIsInstance(r.bundle.evidence.transformation.candidate, bytes)

    def test_source_identity(self):
        self.assertEqual(self.write().bundle.scope.source, digest(self.raw))
        self.assertEqual(self.source.read_bytes(), self.raw)

    def test_inspect(self):
        before = set(self.root.iterdir())
        self.assertIsNone(c.collect(self.req).destination)
        self.assertEqual(before, set(self.root.iterdir()))

    def test_determinism(self):
        a = c.collect(self.packed)
        b = self.write(self.packed)
        self.assertTrue(a.payload == b.payload)
        self.assertEqual(a.pin, b.pin)

    def test_pin(self):
        result = self.write()
        self.assertEqual(result.pin, digest(self.output.read_bytes()))
        self.assertEqual(result.pin, digest(result.payload))

    def test_reopen(self):
        with patch.object(c, "_digest", wraps=c._digest) as check:
            self.write()
            self.assertEqual(check.call_args.args[0], self.output)

    def test_post_install_error(self):
        with patch.object(c, "_digest", side_effect=[digest(b"data"), "wrong"]):
            with self.assertRaises(OSError):
                c._write(self.output, b"data", digest(b"data"))
        self.assertTrue(self.output.exists())

    def test_private_mode(self):
        self.write()
        self.assertEqual(stat.S_IMODE(self.output.stat().st_mode), 0o600)
        self.assertEqual(self.output.stat().st_nlink, 1)

    def test_no_ass_output(self):
        self.write()
        self.assertEqual(set(self.root.glob("*.ass")), {self.source, self.extract})

    def test_existing(self):
        self.output.write_bytes(b"old")
        with self.assertRaises(FileExistsError):
            self.write()
        self.assertEqual(self.output.read_bytes(), b"old")

    def test_symlink(self):
        self.output.symlink_to(self.source)
        with self.assertRaises(FileExistsError):
            self.write()
        self.assertEqual(self.source.read_bytes(), self.raw)

    def test_dest_parent_link(self):
        link = self.root / "linked"
        link.symlink_to(self.root)
        with self.assertRaises(OSError):
            c.collect(replace(self.req, output=link / "file.json"))

    def test_hardlink(self):
        os.link(self.source, self.output)
        with self.assertRaises(FileExistsError):
            self.write()
        self.assertEqual(self.source.read_bytes(), self.raw)

    def test_source_collision(self):
        with self.assertRaises(ValueError):
            c.collect(replace(self.req, output=self.source))

    def test_bad_suffix(self):
        with self.assertRaises(ValueError):
            c.collect(replace(self.req, output=self.mkv))

    def test_race(self):
        link = os.link
        def win(*args, **kwargs):
            self.output.write_bytes(b"winner")
            link(*args, **kwargs)
        with patch("os.link", win), self.assertRaises(FileExistsError):
            self.write()
        self.assertEqual(self.output.read_bytes(), b"winner")
        self.assertFalse(list(self.root.glob(".collection-*")))

    def test_failed_stage(self):
        with patch("os.fsync", side_effect=OSError), self.assertRaises(OSError):
            self.write()
        self.assertFalse(list(self.root.glob(".collection-*")))
        self.assertFalse(self.output.exists())

    def test_malformed_ass(self):
        self.source.write_bytes(b"not subtitles")
        with self.assertRaises(ValueError):
            self.write()

    def test_unsupported_encoding(self):
        self.source.write_bytes(script().encode("utf-16"))
        with self.assertRaises(ValueError):
            self.write()

    def test_missing_source(self):
        self.source.unlink()
        with self.assertRaises(FileNotFoundError):
            self.write()

    def test_source_link(self):
        self.source.unlink()
        self.source.symlink_to(self.extract)
        with self.assertRaises(OSError):
            self.write()

    def test_source_change(self):
        def changed(*args, **kwargs):
            self.source.write_bytes(b"new")
            return self.fixture.host
        self.host.side_effect = changed
        with self.assertRaises(ValueError):
            self.write()
        self.assertFalse(self.output.exists())

    def test_container_read_only(self):
        raw = self.mkv.read_bytes()
        result = self.write(replace(self.packed, container=self.mkv))
        self.assertEqual(result.completeness, "COMPLETE")
        self.assertEqual(result.bundle.scope.container, digest(raw))
        self.assertEqual(self.mkv.read_bytes(), raw)

    def test_no_container_authority_from_digest_alone(self):
        self.assertEqual(c.collect(replace(self.req, container=self.mkv)).verdict, "BLOCKED")

    def test_container_mismatch(self):
        self.mkv.write_bytes(b"wrong")
        with self.assertRaises(ValueError):
            self.write(replace(self.packed, container=self.mkv))

    def test_track(self):
        r = self.write(self.packed)
        self.assertEqual(r.bundle.scope.track, "7")
        self.assertEqual(r.bundle.scope.extraction, digest(self.raw))
        self.assertEqual(r.completeness, "MISSING_OPTIONAL")

    def test_wrong_track(self):
        with self.assertRaises(ValueError):
            self.write(replace(self.packed, pack=replace(self.pack, track_id=8)))

    def test_wrong_language(self):
        with self.assertRaises(ValueError):
            self.write(replace(self.packed, source=replace(self.req.source, language="fr")))

    def test_wrong_role(self):
        with self.assertRaises(ValueError):
            self.write(replace(self.packed, role="Forced"))

    def test_different_revision(self):
        self.extract.write_bytes(self.raw.replace(b"Dialogue:", b"Comment:"))
        with self.assertRaises(ValueError):
            self.write(self.packed)

    def test_related_review(self):
        self.extract.write_bytes(self.raw + b"\n")
        r = self.write(replace(self.packed, pack=replace(self.pack, related=True)))
        self.assertIsNone(r.bundle.scope.track)
        self.assertEqual(r.completeness, "PARTIAL")
        self.assertEqual(r.verdict, "REVIEW")
        self.assertIn("unverified_track_provenance", r.reasons)
        self.assertEqual(cli_evidence.load(self.output, r.pin), r.bundle)

    def test_attachment_inventory(self):
        e = c.collect(self.packed).bundle.evidence
        self.assertEqual(e.inventory.entries[0][-1], e.assets[0].digest)
        self.assertEqual(e.inventory.identification_digest, digest(self.record.read_bytes()))

    def test_duplicates(self):
        self.add_font(2)
        pins = c.collect(self.packed).bundle.evidence.controlled.provenance
        self.assertEqual(len({p.uid for p in pins}), 2)
        self.assertEqual(len({p.recovered_digest for p in pins}), 1)

    def test_duplicate_uid(self):
        self.add_font(2)
        self.info["attachments"][1]["properties"]["uid"] = 11
        self.record.write_text(json.dumps(self.info))
        with self.assertRaises(ValueError):
            self.write(self.packed)

    def test_invalid_attachment_path(self):
        self.info["attachments"][0]["file_name"] = "../font.ttf"
        self.record.write_text(json.dumps(self.info))
        with self.assertRaises(ValueError):
            self.write(self.packed)

    def test_modified_font(self):
        (self.fonts / "001_font.ttf").write_bytes(b"bad")
        with self.assertRaises(ValueError):
            self.write(self.packed)

    def test_duplicate_checksum(self):
        self.checks.write_bytes(self.checks.read_bytes()*2)
        with self.assertRaises(ValueError):
            self.write(self.packed)

    def test_missing_attachment(self):
        (self.fonts / "001_font.ttf").unlink()
        with self.assertRaises(OSError):
            self.write(self.packed)

    def test_provider_repeat(self):
        result = self.write(self.packed)
        self.assertEqual(self.render.call_count, 2)
        self.assertEqual(result.bundle.evidence.repeat.observation, result.bundle.evidence.controlled)
        self.assertEqual(result.verdict, "READY", result.reasons)

    def test_coretext(self):
        self.host.return_value = replace(self.fixture.host, renderer="ffmpeg version test / a / b / coretext")
        result = self.write(self.packed)
        self.render.assert_not_called()
        self.assertEqual(result.verdict, "UNSUPPORTED")
        self.assertEqual(result.completeness, "PROVIDER_UNSUPPORTED")
        self.assertTrue(result.bundle.evidence.assets)
        self.assertEqual(cli_evidence.load(self.output, result.pin), result.bundle)
        with redirect_stdout(StringIO()):
            self.assertEqual(cli.main([str(self.source), "--evidence", str(self.output),
                                       "--trusted-sha256", result.pin]), 5)

    def test_unknown_provider(self):
        self.host.return_value = replace(self.fixture.host, renderer="ffmpeg version test / a / b / other")
        self.assertEqual(self.write(self.packed).verdict, "UNSUPPORTED")
        self.render.assert_not_called()

    def test_glyph_diagnostics(self):
        def fallback(*args, **kwargs):
            original = self.control(*args, **kwargs)
            trace = (replace(original.original[0], diagnostics=((0, "missing glyph"),)),)
            return replace(original, original=trace, candidate=trace,
                           verdict=cr.Verdict.CONTROLLED_EQUIVALENT_WITH_FALLBACK)
        self.render.side_effect = fallback
        result = self.write(self.packed)
        self.assertEqual(result.verdict, "REVIEW")
        self.assertIn("missing glyph", result.bundle.evidence.repeat.observation.original[0].diagnostics[0])

    def test_toolchain(self):
        r = c.collect(self.req)
        self.assertIn(r.binary_digest, r.bundle.evidence.host.renderer)
        self.assertIn(r.schema, r.bundle.evidence.host.renderer)

    def test_tool_changed(self):
        self.tool.side_effect = ["b"*64, "c"*64]
        with self.assertRaises(ValueError):
            self.write()

    def test_ready_roundtrip(self):
        r = self.write(self.packed)
        self.assertEqual(cli_evidence.load(self.output, r.pin), r.bundle)
        with redirect_stdout(StringIO()) as out:
            self.assertEqual(cli.main([str(self.source), "--evidence", str(self.output),
                                       "--trusted-sha256", r.pin, "--json"]), 0)
        self.assertEqual(json.loads(out.getvalue())["readiness"], "READY")

    def test_obsolete_schema(self):
        r = self.write()
        payload = r.payload.replace(b"publication-v4", b"publication-v3")
        self.output.write_bytes(payload)
        with self.assertRaises(cli_evidence.Stale):
            cli_evidence.load(self.output, digest(payload))

    def test_tampering(self):
        r = self.write()
        self.output.write_bytes(r.payload + b" ")
        with self.assertRaises(cli_evidence.Stale):
            cli_evidence.load(self.output, r.pin)

    def test_wrong_pin(self):
        self.write()
        with self.assertRaises(cli_evidence.Stale):
            cli_evidence.load(self.output, "0"*64)

    def test_unique_keys(self):
        r = self.write(self.packed)
        self.assertEqual(json.loads(r.payload, object_pairs_hook=cli_evidence._unique)["schema"],
                         "source-fusion-input-v1")

    def test_safe_report(self):
        text = json.dumps(collector_cli.summary(self.packed, c.collect(self.packed)))
        for secret in ("Dialogue:", str(self.fonts), "font.ttf", "original", "provenance"):
            self.assertNotIn(secret, text)

    def test_immutable(self):
        result = c.collect(self.req)
        with self.assertRaises(FrozenInstanceError):
            result.pin = ""
        with self.assertRaises(FrozenInstanceError):
            self.req.output = self.output

    def test_clean_workspace(self):
        self.write(self.packed)
        root = self.render.call_args.args[3]
        self.assertFalse(root.exists())
        self.assertNotEqual(root.parent, self.root)

    def test_clean_on_exception(self):
        self.render.side_effect = OSError()
        with self.assertRaises(OSError):
            self.write(self.packed)
        self.assertFalse(self.render.call_args.args[3].exists())
        self.assertFalse(self.output.exists())

    def test_no_publication_or_remux(self):
        with ExitStack() as stack:
            for name in ("os.system", "subprocess.Popen", "kurina.engine.runtime.process_plan",
                         "kurina.engine.runtime.build_mkvmerge_command", "kurina.engine.runtime.validate_output"):
                stack.enter_context(patch(name, side_effect=AssertionError(name)))
            for module, name in [(cli, "main"), (publish, "publish_candidate"),
                                 (orchestrator, "run_source_fusion")]:
                stack.enter_context(patch.object(module, name, side_effect=AssertionError(name)))
            self.write(self.packed)

    def test_manual_default(self):
        with redirect_stdout(StringIO()) as out:
            self.assertEqual(collector_cli.main([str(self.source), "--episode", "ep", "--json"]), 0)
        self.assertIsNone(json.loads(out.getvalue())["destination"])
        self.assertFalse(self.output.exists())

    def test_missing_output_value(self):
        with redirect_stderr(StringIO()), self.assertRaises(SystemExit):
            collector_cli.main([str(self.source), "--episode", "ep", "--output"])

    def test_incomplete_pack(self):
        with redirect_stderr(StringIO()), self.assertRaises(SystemExit):
            collector_cli.main([str(self.source), "--episode", "ep", "--trusted-pack", str(self.root)])

    def test_normal_ui(self):
        subprocess.run([sys.executable, "-c", "import kurina.ui, sys; "
                        "assert 'kurina.source_fusion.collector' not in sys.modules"], check=True)

    def test_bounded_stream(self):
        with self.assertRaises(ValueError):
            collection_stream.run([sys.executable, "-c", "print('x'*128)"], os.environ, 5, limit=64)

    def test_timeout(self):
        with self.assertRaises(subprocess.TimeoutExpired):
            collection_stream.run([sys.executable, "-c", "import time; time.sleep(3)"], os.environ, .05)

    def test_change_during_gate(self):
        gate = c.publication.evaluate_publication_readiness

        def changed(*args):
            result = gate(*args)
            self.source.write_bytes(b"new")
            return result

        with patch.object(c.publication, "evaluate_publication_readiness", changed), \
                self.assertRaisesRegex(ValueError, "Subtitle changed"):
            self.write()
        self.assertFalse(self.output.exists())

    def test_repeat_disagrees(self):
        def unstable(*args, **kwargs):
            result = self.control(*args, **kwargs)
            return result if self.render.call_count == 1 else replace(result, isolated=False)
        self.render.side_effect = unstable
        with self.assertRaisesRegex(ValueError, "Controlled repeat differed"):
            self.write(self.packed)
        self.assertFalse(self.output.exists())

    def test_mixed_provider_rejection(self):
        def unsupported(*args, **kwargs):
            return replace(self.control(*args, **kwargs), isolated=False, comparison=None,
                           original=(), candidate=(), verdict=cr.Verdict.BLOCKED,
                           reason="Unverified font provider")
        self.render.side_effect = unsupported
        result = self.write(self.packed)
        self.assertEqual(result.verdict, "UNSUPPORTED")
        self.assertEqual(result.completeness, "PROVIDER_UNSUPPORTED")

    def test_change_during_container_read(self):
        def changed(*args, **kwargs):
            self.mkv.write_bytes(b"changed")
            return self.fixture.host
        self.host.side_effect = changed
        with self.assertRaises(ValueError):
            self.write(replace(self.packed, container=self.mkv))
        self.assertFalse(self.output.exists())

    def test_repeat_tool_versions_change_pin(self):
        a = c.collect(self.req)
        self.tool.return_value = "c"*64
        b = c.collect(self.req)
        self.assertNotEqual(a.pin, b.pin)

    def test_real_private_stream(self):
        with patch.object(c.renderer_input, "_private_file", side_effect=AssertionError):
            command = [sys.executable, "-c", "import sys; sys.stdout.buffer.write(sys.stdin.buffer.read())"]
            data, _ = collection_stream.run(command, os.environ, 5, self.raw)
            self.assertEqual(data, self.raw)


class RendererIntegration(unittest.TestCase):
    def setUp(self):
        if not shutil.which("ffmpeg"):
            self.skipTest("Requires FFmpeg")
        try:
            c.renderer_input.renderer(os.environ)
        except ValueError:
            self.skipTest("Requires libass subtitles filter")
        work = TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name).resolve()
        self.source = self.root / "control.ass"
        self.source.write_bytes(script().encode())
        self.req = c.Request(c.Track(self.source, "source", "en"), "test")

    def test_no_ass_materialization(self):
        with patch.object(c.renderer_input, "_private_file", side_effect=AssertionError):
            result = c.collect(self.req)
        self.assertFalse(collection_stream.active.get())
        self.assertTrue(result.bundle.evidence.host.samples)
        self.assertEqual(list(self.root.iterdir()), [self.source])

    def test_repeat_process(self):
        pins = []
        for seed in ("129", "253"):
            run = subprocess.run([sys.executable, "-m", "kurina.source_fusion.collector_cli",
                                  str(self.source), "--episode", "test", "--language", "en", "--json"],
                                 env=dict(os.environ, PYTHONHASHSEED=seed), check=True,
                                 timeout=60, capture_output=True)
            pins.append(json.loads(run.stdout)["sha256"])
        self.assertEqual(pins[0], pins[1])

    def test_real_controlled_pack(self):
        if not all(shutil.which(x) for x in ("fc-match", "fc-list")):
            self.skipTest("Requires fontconfig")
        path = Path(subprocess.check_output(["fc-match", "-f", "%{file}", FONT], timeout=10).decode())
        if path.name != "DejaVuSans.ttf" or not path.is_file():
            self.skipTest("Requires DejaVu Sans control")
        raw = path.read_bytes()
        (self.root / "attachments").mkdir()
        (self.root / "attachments/001_control.ttf").write_bytes(raw)
        (self.root / "attachments.sha256").write_text(f"{digest(raw)}  001_control.ttf\n")
        (self.root / "source-mkv.sha256").write_text("a"*64 + "  control.mkv\n")
        info = dict(file_name="control.mkv", attachments=[
            dict(id=1, file_name="control.ttf", size=len(raw), content_type="font/ttf",
                 properties=dict(uid=1))], tracks=[dict(
                     id=2, type="subtitles", properties=dict(language="eng", codec_id="S_TEXT/ASS"))])
        (self.root / "mkvmerge-identification.json").write_text(json.dumps(info))
        extracted = self.root / "extraction.ass"
        extracted.write_bytes(self.source.read_bytes())
        req = replace(self.req, pack=c.Pack(self.root, 2, extracted))
        result = c.collect(req)
        self.assertEqual(path.read_bytes(), raw)
        if result.provider == "coretext":
            self.assertEqual(result.verdict, "UNSUPPORTED")
            return
        self.assertEqual(result.verdict, "READY", result.reasons)
        self.assertTrue(result.bundle.evidence.controlled.isolated)
        self.assertEqual(result.pin, c.collect(req).pin)
