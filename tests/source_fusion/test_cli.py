"""Portable CLI tests using independently pinned synthetic Phase 3E inputs."""
from contextlib import ExitStack, redirect_stderr, redirect_stdout
from dataclasses import replace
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

from kurina.source_fusion import cli, cli_evidence as transport, controlled_render as cr
from kurina.source_fusion import orchestrator as flow, publication, publish
from .test_publication import fixture
from .test_render_validation import script


class ManualTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.source = self.root / "source.ass"
        self.target = self.root / "result.ass"
        self.private = self.root / "bundle.json"
        self.raw = script().encode()
        self.source.write_bytes(self.raw)
        self.e = fixture(script())
        self.pin(self.e)
        self.action = ["--publish", "--destination", str(self.target)]

    def pin(self, e):
        self.bundle = transport.Bundle(e.scope, e, publication.capture_receipt(e))
        self.store(transport.encode(self.bundle))

    def store(self, raw):
        self.private.write_bytes(raw)
        self.args = [str(self.source), "--evidence", str(self.private),
                     "--trusted-sha256", sha256(raw).hexdigest()]

    def invoke(self, *extra, code=0):
        with redirect_stdout(StringIO()) as out, redirect_stderr(StringIO()) as err:
            actual = cli.main(self.args + list(extra))
        self.assertEqual(actual, code, (out.getvalue(), err.getvalue()))
        self.assertNotIn("Dialogue:", out.getvalue() + err.getvalue())
        self.assertNotIn("Traceback", err.getvalue())
        if err.getvalue():
            self.assertEqual(out.getvalue(), "")
        return out.getvalue()

    def domain(self, state, publishing):
        f = self.e.controlled
        if state == "REVIEW_REQUIRED":
            trace = (replace(f.original[0], diagnostics=((0, "fallback"),)),)
            f = replace(f, original=trace, candidate=trace,
                        verdict=cr.Verdict.CONTROLLED_EQUIVALENT_WITH_FALLBACK)
            self.pin(replace(self.e, controlled=f))
        elif state == "BLOCKED":
            self.pin(replace(self.e, controlled=None))
        elif state == "UNSUPPORTED":
            host = replace(self.e.host, renderer="ffmpeg version test / a / b / coretext")
            f = replace(f, verdict=cr.Verdict.BLOCKED, reason="Unverified font provider",
                        comparison=None, isolated=False, original=(), candidate=())
            self.pin(replace(self.e, host=host, controlled=f))
        else:
            self.source.write_bytes(self.raw + b"\n")
        code = {"REVIEW_REQUIRED": 2, "BLOCKED": 3, "STALE": 4, "UNSUPPORTED": 5}[state]
        with patch.object(publish, "publish_candidate", side_effect=AssertionError):
            data = json.loads(self.invoke("--json", *(self.action if publishing else []), code=code))
        self.assertEqual(data["status"], state)
        self.assertFalse(data["attempted"] or data["eligible"] or self.target.exists())
        self.assertTrue(data.get("reasons") or data["reason"])

    def test_default(self):
        with patch.dict(os.environ, KURINA_PUBLISH="1"), patch("builtins.input", side_effect=AssertionError):
            data = json.loads(self.invoke("--json"))
        self.assertEqual(data["mode"], "DRY_RUN")
        self.assertEqual(data["status"], "DRY_RUN_COMPLETE")
        self.assertTrue(data["eligible"])
        self.assertFalse(data["attempted"])

    def test_no_dry_run_writes(self):
        before = {p: p.read_bytes() for p in self.root.iterdir()}
        with patch.object(publish, "publish_candidate", side_effect=AssertionError):
            self.invoke()
        self.assertEqual(before, {p: p.read_bytes() for p in self.root.iterdir()})

    def test_publish(self):
        with patch.object(publish, "publish_candidate", wraps=publish.publish_candidate) as writer:
            result = json.loads(self.invoke(*self.action, "--json"))
            writer.assert_called_once()
        self.assertEqual(result["publication"], "PUBLISHED")
        self.assertEqual(self.target.read_bytes(), self.e.transformation.candidate)
        self.assertEqual(self.source.read_bytes(), self.raw)

    def test_one_request_one_run_one_gate(self):
        with patch.object(flow, "run_source_fusion", wraps=flow.run_source_fusion) as run, \
                patch.object(publication, "evaluate_publication_readiness",
                             wraps=publication.evaluate_publication_readiness) as gate:
            self.invoke(*self.action)
            run.assert_called_once()
            self.assertIsInstance(run.call_args.args[0], flow.Request)
            gate.assert_called_once()

    def test_collision(self):
        self.target.write_bytes(b"other")
        self.invoke(*self.action, code=6)
        self.assertEqual(self.target.read_bytes(), b"other")

    def test_source_destination(self):
        self.invoke("--publish", "--destination", str(self.source), code=6)
        self.assertEqual(self.source.read_bytes(), self.raw)

    def test_symlink_destination(self):
        self.target.symlink_to(self.source)
        self.invoke(*self.action, code=6)
        self.assertTrue(self.target.is_symlink())

    def test_hardlink_destination(self):
        os.link(self.source, self.target)
        self.invoke(*self.action, code=6)
        self.assertEqual(self.source.read_bytes(), self.raw)

    def test_missing_source(self):
        self.source.unlink()
        self.invoke(code=7)

    def test_source_symlink(self):
        self.source.rename(self.target)
        self.source.symlink_to(self.target)
        self.invoke(code=7)

    def test_evidence_symlink(self):
        self.private.rename(self.target)
        self.private.symlink_to(self.target)
        self.invoke(code=7)

    def test_directory_symlink(self):
        (self.root / "link").symlink_to(self.root)
        self.args[0] = str(self.root / "link/source.ass")
        self.invoke(code=7)

    def test_missing_evidence(self):
        self.private.unlink()
        self.invoke(code=7)

    def test_no_evidence_argument(self):
        self.args = self.args[:1]
        self.invoke(code=64)

    def test_missing_pin(self):
        self.args = self.args[:-2]
        self.invoke(code=64)

    def test_bad_pin(self):
        self.args[-1] = "not-a-pin"
        self.invoke(code=64)

    def test_untrusted_bundle(self):
        self.private.write_bytes(self.private.read_bytes() + b" ")
        with patch.object(flow, "run_source_fusion", side_effect=AssertionError):
            self.invoke(*self.action, code=4)

    def test_wrong_receipt(self):
        r = replace(self.bundle.receipt, bundle="0"*64)
        self.store(transport.encode(replace(self.bundle, receipt=r)))
        self.invoke(*self.action, code=4)

    def test_scope_mismatch(self):
        self.store(transport.encode(replace(self.bundle, scope=replace(self.e.scope, episode="other"))))
        self.invoke(code=4)

    def test_candidate_mismatch(self):
        self.pin(replace(self.e, transformation=replace(self.e.transformation, candidate=b"changed")))
        self.invoke(code=4)

    def test_obsolete_schema(self):
        self.pin(replace(self.e, schema="publication-v3"))
        self.invoke(code=4)

    def test_obsolete_transport(self):
        self.store(transport.encode(replace(self.bundle, schema="old")))
        self.invoke(code=4)

    def test_unknown_field(self):
        self.store(self.private.read_bytes().replace(b'{', b'{"class":"evil",', 1))
        self.invoke(code=64)

    def test_duplicate_key(self):
        self.store(self.private.read_bytes().replace(b'{', b'{"schema":"old",', 1))
        self.invoke(code=64)

    def test_bad_nested_type(self):
        data = json.loads(self.private.read_bytes())
        data["evidence"]["transformation"]["replayed"] = 0
        self.store(json.dumps(data).encode())
        self.invoke(code=64)

    def test_malformed_json(self):
        self.store(b"Dialogue: private data")
        self.invoke(code=64)

    def test_no_destination(self):
        self.invoke("--publish", code=64)

    def test_no_publish(self):
        self.invoke(*self.action[1:], code=64)
        self.assertFalse(self.target.exists())

    def test_mkv_destination(self):
        self.invoke("--publish", "--destination", "video.mkv", code=64)

    def test_mkv_source(self):
        self.args[0] = "video.mkv"
        self.invoke(code=64)

    def test_unknown_option(self):
        self.invoke("--force", code=64)

    def test_no_abbreviation(self):
        self.invoke("--pub", *self.action[1:], code=64)

    def test_single_document(self):
        self.invoke("second.ass", code=64)

    def test_exit_contract(self):
        self.assertEqual({s.name: cli.EXIT[s] for s in flow.Status}, {
            "DRY_RUN_COMPLETE": 0, "PUBLISHED": 0, "REVIEW_REQUIRED": 2,
            "BLOCKED": 3, "STALE": 4, "UNSUPPORTED": 5, "REFUSED": 6,
            "FAILED": 7, "RECOVERY_REQUIRED": 8})

    def test_disk_failure(self):
        with patch("os.write", side_effect=OSError):
            self.invoke(*self.action, code=7)
        self.assertFalse(self.target.exists())

    def test_recovery(self):
        with patch("os.fsync", side_effect=[None, OSError()]):
            self.assertIn("WARNING", self.invoke(*self.action, code=8))

    def test_human(self):
        out = self.invoke()
        self.assertIn("Experimental Source Fusion", out)
        self.assertNotIn(self.e.analysis.track.events[0].raw, out)
        self.assertNotIn(str(self.private), out)

    def test_json(self):
        out = self.invoke("--json")
        self.assertEqual(json.loads(out)["schema"], "source-fusion-cli-v1")
        self.assertNotIn("Experimental Source Fusion", out)
        self.assertNotIn(str(self.private), out)
        self.assertEqual(out, self.invoke("--json"))

    def test_no_shell_or_remux(self):
        with ExitStack() as stack:
            for name in ("os.system", "subprocess.Popen", "kurina.engine.runtime.process_plan",
                         "kurina.engine.runtime.build_mkvmerge_command", "kurina.engine.runtime.validate_output"):
                stack.enter_context(patch(name, side_effect=AssertionError(name)))
            self.invoke()
            self.invoke(*self.action)

    def test_module_entry(self):
        result = subprocess.run([sys.executable, "-m", "kurina.source_fusion.cli", *self.args, "--json"],
                                capture_output=True, check=True)
        self.assertEqual(json.loads(result.stdout)["readiness"], "READY")
        self.assertFalse(result.stderr)

    def test_normal_ui_import(self):
        subprocess.run([sys.executable, "-c", "import kurina.ui, sys; "
                        "assert 'kurina.source_fusion.cli' not in sys.modules"], check=True)

    def test_dry_run_review_required(self):
        self.domain("REVIEW_REQUIRED", False)

    def test_dry_run_blocked(self):
        self.domain("BLOCKED", False)

    def test_dry_run_stale(self):
        self.domain("STALE", False)

    def test_dry_run_unsupported(self):
        self.domain("UNSUPPORTED", False)

    def test_publish_review_required(self):
        self.domain("REVIEW_REQUIRED", True)

    def test_publish_blocked(self):
        self.domain("BLOCKED", True)

    def test_publish_stale(self):
        self.domain("STALE", True)

    def test_publish_unsupported(self):
        self.domain("UNSUPPORTED", True)

    def test_duplicate_destination(self):
        self.invoke(*self.action, "--destination=other.ass", code=64)

    def test_source_swap_after_preflight(self):
        run = flow.run_source_fusion
        def swapped(request):
            self.source.rename(self.target)
            self.source.symlink_to(self.target)
            return run(request)
        with patch.object(flow, "run_source_fusion", swapped), \
                patch.object(publish, "publish_candidate", side_effect=AssertionError):
            self.invoke(*self.action, code=7)

    def test_normal_menu(self):
        from kurina.ui import cli as normal
        with patch.object(normal, "EngineAdapter"), patch.object(normal, "LifecycleService"), \
                patch.object(normal, "default_database"), patch("builtins.input", return_value="6"), \
                patch.object(flow, "run_source_fusion", side_effect=AssertionError), \
                redirect_stdout(StringIO()) as out:
            normal.run()
        self.assertIn("1 — Remux", out.getvalue())
        self.assertNotIn("Source Fusion", out.getvalue())
