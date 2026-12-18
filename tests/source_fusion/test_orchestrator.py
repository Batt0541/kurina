"""Portable Phase 3G workflow tests. All evidence and destinations are synthetic."""
from contextlib import ExitStack
from dataclasses import FrozenInstanceError, replace
from hashlib import sha256
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from kurina.source_fusion import controlled_render, orchestrator as flow, publication, publish
from kurina.source_fusion.orchestrator import Mode, Request, Status, run_source_fusion
from kurina.source_fusion.publication import Verdict, capture_receipt
from .test_publication import fixture
from .test_render_validation import script


class FlowTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.source = self.root / "source.ass"
        self.target = self.root / "out.ass"
        self.raw = script().encode()
        self.source.write_bytes(self.raw)
        self.e = fixture(script())
        self.req = Request(self.source, self.e.scope, self.e, capture_receipt(self.e))
        self.pub = replace(self.req, mode=Mode.PUBLISH, destination=self.target)

    def rejected(self, request, status):
        with patch.object(publish, "publish_candidate", side_effect=AssertionError("writer called")):
            result = run_source_fusion(request)
        self.assertIs(result.status, status, result.reason)
        self.assertFalse(result.eligible or result.attempted)
        self.assertIsNone(result.execution)
        self.assertIs(result.filesystem_mutated, False)
        self.assertEqual(list(self.root.iterdir()), [self.source])
        return result

    def domain(self, verdict, status, mode):
        f = self.e.controlled
        if verdict is Verdict.REVIEW:
            trace = (replace(f.original[0], diagnostics=((0, "fallback"),)),)
            f = replace(f, original=trace, candidate=trace,
                        verdict=controlled_render.Verdict.CONTROLLED_EQUIVALENT_WITH_FALLBACK)
        elif verdict is Verdict.UNSUPPORTED:
            f = replace(f, comparison=replace(self.e.host, renderer="ffmpeg version test / a / b / coretext"))
        elif verdict is Verdict.BLOCKED:
            f = None
        e = replace(self.e, controlled=f)
        receipt = capture_receipt(e)
        if verdict is Verdict.STALE_EVIDENCE:
            receipt = replace(receipt, bundle="0"*64)
        r = self.rejected(replace(self.pub, evidence=e, receipt=receipt, mode=mode), status)
        self.assertIs(r.verdict, verdict)
        self.assertTrue(any(c.state is verdict for c in r.checks))

    def test_default_dry_run(self):
        with patch.object(publish, "publish_candidate") as writer:
            r = run_source_fusion(self.req)
            writer.assert_not_called()
        self.assertTrue(r.eligible)
        self.assertIs(r.status, Status.DRY_RUN_COMPLETE)
        self.assertIs(r.verdict, Verdict.READY)
        self.assertFalse(r.attempted or r.filesystem_mutated)
        self.assertIsNone(r.execution)
        self.assertEqual(list(self.root.iterdir()), [self.source])
        self.assertEqual(self.source.read_bytes(), self.raw)

    def test_summary(self):
        r = run_source_fusion(self.req)
        self.assertEqual(r.schema, "source-fusion-orchestrator-v1")
        self.assertEqual(r.source_digest, sha256(self.raw).hexdigest())
        self.assertEqual(r.candidate_length, len(self.e.transformation.candidate))
        self.assertEqual(r.candidate_digest, self.req.receipt.candidate)
        self.assertEqual(sum(dict(r.roles).values()), len(self.e.analysis.moments))
        self.assertEqual(sum(dict(r.plan_counts).values()), len(self.e.plan.events))
        self.assertEqual(r.aliases, len(self.e.plan.aliases))
        self.assertNotIn("Dialogue:", repr(r))

    def test_repeat_and_ignore_destination(self):
        with patch.dict(os.environ, KURINA_PUBLISH="1"):
            self.assertEqual(run_source_fusion(self.req),
                             run_source_fusion(replace(self.req, destination=self.target)))
        self.assertFalse(self.target.exists())

    def test_immutable(self):
        r = run_source_fusion(self.req)
        for obj, key in [(r, "status"), (self.req, "mode"), (self.e.transformation, "candidate")]:
            with self.assertRaises(FrozenInstanceError):
                setattr(obj, key, None)
        self.assertIs(type(self.e.transformation.candidate), bytes)

    def test_publish(self):
        r = run_source_fusion(self.pub)
        self.assertIs(r.status, Status.PUBLISHED)
        self.assertTrue(r.attempted and r.filesystem_mutated and r.execution.verified)
        self.assertEqual(r.execution.schema, "ass-publication-v1")
        self.assertEqual(r.execution.receipt.schema, "publication-v4")
        self.assertEqual(r.execution.output_digest, r.candidate_digest)
        self.assertEqual(self.target.read_bytes(), self.e.transformation.candidate)
        self.assertEqual(self.source.read_bytes(), self.raw)
        self.assertFalse(self.source.samefile(self.target))

    def test_exact_candidate_no_second_transform(self):
        gate = publication.evaluate_publication_readiness
        seen = []
        def evaluate(*args):
            decision = gate(*args)
            seen.append(args[1])
            return decision
        with patch.object(publication, "evaluate_publication_readiness", evaluate), \
                patch.object(flow, "transform", wraps=flow.transform) as build, \
                patch.object(publish, "publish_candidate", wraps=publish.publish_candidate) as writer:
            self.assertIs(run_source_fusion(self.pub).status, Status.PUBLISHED)
            build.assert_called_once()
            writer.assert_called_once()
            self.assertIs(writer.call_args.args[1], seen[0])

    def test_destination_required(self):
        self.rejected(replace(self.pub, destination=None), Status.FAILED)

    def test_invalid_mode(self):
        self.rejected(replace(self.pub, mode="PUBLISH"), Status.FAILED)

    def test_unreadable(self):
        self.rejected(replace(self.pub, source=self.root / "missing.ass"), Status.FAILED)

    def test_changed_source(self):
        self.source.write_bytes(self.raw + b"\n")
        self.rejected(self.pub, Status.STALE)

    def test_changed_during_build(self):
        def changed(*args):
            self.source.write_bytes(b"changed")
            return self.e.transformation
        with patch.object(flow, "transform", changed), patch.object(
                publication, "evaluate_publication_readiness", side_effect=AssertionError):
            self.rejected(self.pub, Status.STALE)

    def test_changed_after_gate(self):
        gate = publication.evaluate_publication_readiness
        def changed(*args):
            decision = gate(*args)
            self.source.write_bytes(b"changed")
            return decision
        with patch.object(publication, "evaluate_publication_readiness", changed):
            self.rejected(self.pub, Status.STALE)

    def test_wrong_assessment(self):
        gate = publication.evaluate_publication_readiness
        with patch.object(publication, "evaluate_publication_readiness",
                          lambda *args: replace(gate(*args), candidate_digest="bad")):
            self.rejected(self.pub, Status.STALE)

    def test_plan_mismatch(self):
        self.rejected(replace(self.pub, evidence=replace(self.e, plan=replace(
            self.e.plan, digest="0"*64))), Status.STALE)

    def test_analysis_mismatch(self):
        self.rejected(replace(self.pub, evidence=replace(self.e, analysis=replace(
            self.e.analysis, moments=()))), Status.STALE)

    def test_candidate_digest(self):
        with patch.object(flow, "transform", return_value=replace(
                self.e.transformation, candidate_digest="bad")):
            self.rejected(self.pub, Status.STALE)

    def test_candidate_bytes(self):
        self.rejected(replace(self.pub, evidence=replace(self.e, transformation=replace(
            self.e.transformation, candidate=b"changed"))), Status.STALE)

    def test_mutable_candidate(self):
        with patch.object(flow, "transform", return_value=replace(
                self.e.transformation, candidate=bytearray(b"changed"))):
            self.rejected(self.pub, Status.FAILED)

    def test_wrong_scope(self):
        self.rejected(replace(self.pub, scope=replace(self.req.scope, episode="other")), Status.STALE)

    def test_obsolete_receipt(self):
        self.rejected(replace(self.pub, receipt=replace(self.req.receipt, schema="publication-v3")),
                      Status.STALE)

    def test_obsolete_bundle(self):
        self.rejected(replace(self.pub, evidence=replace(self.e, schema="publication-v3")), Status.STALE)

    def test_existing_destination(self):
        self.target.write_bytes(b"existing")
        self.assertIs(run_source_fusion(self.pub).status, Status.REFUSED)
        self.assertEqual(self.target.read_bytes(), b"existing")

    def test_repeat_publish(self):
        self.assertIs(run_source_fusion(self.pub).status, Status.PUBLISHED)
        inode = self.target.stat().st_ino
        self.assertIs(run_source_fusion(self.pub).status, Status.REFUSED)
        self.assertEqual(self.target.stat().st_ino, inode)

    def test_source_collision(self):
        self.assertIs(run_source_fusion(replace(self.pub, destination=self.source)).status,
                      Status.REFUSED)
        self.assertEqual(self.source.read_bytes(), self.raw)

    def test_writer_failure(self):
        with patch("os.write", side_effect=OSError("disk")):
            r = run_source_fusion(self.pub)
        self.assertIs(r.status, Status.FAILED)
        self.assertEqual(r.reason, "write_failed")
        self.assertFalse(self.target.exists())

    def test_recovery(self):
        with patch("os.fsync", side_effect=[None, OSError("directory sync")]):
            r = run_source_fusion(self.pub)
        self.assertIs(r.status, Status.RECOVERY_REQUIRED)
        self.assertTrue(r.execution.recovery_required and r.filesystem_mutated)
        self.assertEqual(self.target.read_bytes(), self.e.transformation.candidate)

    def test_writer_exception_not_provider_skip(self):
        with patch.object(publish, "publish_candidate", side_effect=OSError):
            r = run_source_fusion(self.pub)
        self.assertIs(r.status, Status.FAILED)
        self.assertTrue(r.attempted)
        self.assertIsNone(r.filesystem_mutated)

    def test_no_external_calls(self):
        with ExitStack() as stack:
            for name in ("os.system", "subprocess.Popen", "builtins.input",
                         "kurina.engine.runtime.process_plan", "kurina.engine.runtime.validate_output",
                         "kurina.engine.runtime.build_mkvmerge_command"):
                stack.enter_context(patch(name, side_effect=AssertionError(name)))
            self.assertTrue(run_source_fusion(self.req).eligible)
            self.assertIs(run_source_fusion(self.pub).status, Status.PUBLISHED)

    def test_dry_run_review(self):
        self.domain(Verdict.REVIEW, Status.REVIEW_REQUIRED, Mode.DRY_RUN)

    def test_dry_run_blocked(self):
        self.domain(Verdict.BLOCKED, Status.BLOCKED, Mode.DRY_RUN)

    def test_dry_run_stale_evidence(self):
        self.domain(Verdict.STALE_EVIDENCE, Status.STALE, Mode.DRY_RUN)

    def test_dry_run_unsupported(self):
        self.domain(Verdict.UNSUPPORTED, Status.UNSUPPORTED, Mode.DRY_RUN)

    def test_publish_review(self):
        self.domain(Verdict.REVIEW, Status.REVIEW_REQUIRED, Mode.PUBLISH)

    def test_publish_blocked(self):
        self.domain(Verdict.BLOCKED, Status.BLOCKED, Mode.PUBLISH)

    def test_publish_stale_evidence(self):
        self.domain(Verdict.STALE_EVIDENCE, Status.STALE, Mode.PUBLISH)

    def test_publish_unsupported(self):
        self.domain(Verdict.UNSUPPORTED, Status.UNSUPPORTED, Mode.PUBLISH)

    def test_receipt_from_other_candidate(self):
        wrong = replace(self.pub.receipt, candidate="1"*64)
        self.rejected(replace(self.pub, receipt=wrong), Status.STALE)

    def test_assessment_from_other_receipt(self):
        gate = publication.evaluate_publication_readiness
        with patch.object(publication, "evaluate_publication_readiness",
                          lambda *args: replace(gate(*args), receipt=None)):
            self.rejected(self.pub, Status.STALE)

    def test_missing_receipt_never_repinned(self):
        with patch.object(publication, "capture_receipt", side_effect=AssertionError):
            self.rejected(replace(self.pub, receipt=None), Status.FAILED)

    def test_coretext_provider_refusal(self):
        host = replace(self.e.host, renderer="ffmpeg version test / a / b / coretext")
        controlled = replace(self.e.controlled, verdict=controlled_render.Verdict.BLOCKED,
                             reason="Unverified font provider", comparison=None,
                             original=(), candidate=(), isolated=False)
        e = replace(self.e, host=host, controlled=controlled)
        for mode in Mode:
            r = self.rejected(replace(self.pub, evidence=e, receipt=capture_receipt(e), mode=mode),
                              Status.UNSUPPORTED)
            self.assertEqual(r.checks[-1].code, "provider")

    def test_no_cli_or_stable_imports(self):
        package = Path(flow.__file__).resolve().parents[1]
        for path in [package / "__main__.py", *package.joinpath("ui").rglob("*.py")]:
            self.assertNotIn("orchestrator", path.read_text(encoding="utf-8"))
        module = Path(flow.__file__).read_text(encoding="utf-8")
        for dependency in ("kurina.engine", "..engine", "mkvmerge", "subprocess", "kurina.ui"):
            self.assertNotIn(dependency, module)

    def test_no_mkv_destination(self):
        target = self.root / "video.mkv"
        target.write_bytes(b"untouched")
        r = run_source_fusion(replace(self.pub, destination=target))
        self.assertIs(r.status, Status.REFUSED)
        self.assertEqual(target.read_bytes(), b"untouched")
