"""Composition tests with Phase 3J's synthetic container and real downstream gates."""
from contextlib import contextmanager, redirect_stderr, redirect_stdout
from dataclasses import FrozenInstanceError, replace
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
import shutil
import stat
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from kurina.source_fusion import cli, cli_evidence as transport, collector, container_inspect as mkv
from kurina.source_fusion import live_cli, live_run as runner, orchestrator, publication, publish
from kurina.source_fusion.live_run import Mode, Request, Status
from . import test_container_extract as simulated
from .test_font_authority import sfnt
from .test_publication import fixture
from .test_render_validation import FONT, script


class ChainTests(unittest.TestCase):
    def setUp(self):
        self.sim = simulated.ExtractionTests()
        self.addCleanup(self.sim.doCleanups)
        self.sim.setUp()
        self.root, self.movie = self.sim.root, self.sim.mkv
        self.out, self.audit = self.root / "output.ass", self.sim.out
        self.live = replace(self.sim.req, output=None)
        self.dry = Request(self.live)
        self.publish = Request(self.live, Mode.PUBLISH, self.out)
        self.args = [str(self.movie), "--episode", "E1", "--track-id", "4"]

    def tearDown(self):
        if self.sim.work:
            self.assertFalse(self.sim.work.exists())

    def check(self, request, status):
        result = runner.run(request)
        self.assertEqual(result.status, status, result.reason)
        return result

    def reject(self, request, status=Status.REFUSED):
        with patch.object(publish, "publish_candidate", side_effect=AssertionError):
            return self.check(request, status)

    def test_request_frozen(self):
        with self.assertRaises(FrozenInstanceError):
            self.dry.mode = Mode.PUBLISH

    def test_result_frozen(self):
        with self.assertRaises(FrozenInstanceError):
            runner.run(self.dry).status = Status.PUBLISHED

    def test_default_dry(self):
        self.assertIs(self.dry.mode, Mode.DRY_RUN)
        self.reject(self.dry, Status.READY_DRY_RUN)

    def test_no_writes(self):
        self.check(self.dry, Status.READY_DRY_RUN)
        self.assertEqual(list(self.root.iterdir()), [self.movie])

    def test_requires_id(self):
        self.reject(Request(replace(self.live, track_id=None)))
        self.assertFalse(self.sim.commands)

    def test_boolean_id(self):
        self.reject(Request(replace(self.live, track_id=True)))

    def test_missing(self):
        self.movie.unlink()
        self.reject(self.publish, Status.FAILED)

    def test_symlink(self):
        path = self.root / "alias.mkv"
        path.symlink_to(self.movie)
        self.reject(Request(replace(self.live, container=path)), Status.FAILED)

    def test_expected_digest(self):
        digest = sha256(self.movie.read_bytes()).hexdigest()
        result = self.check(Request(replace(self.live, expected_digest=digest)), Status.READY_DRY_RUN)
        self.assertEqual(result.container_digest, digest)

    def test_wrong_digest(self):
        self.reject(Request(replace(self.live, expected_digest="0"*64)), Status.STALE_EVIDENCE)

    def test_expected_uid(self):
        result = self.check(Request(replace(self.live, expected_uid=123)), Status.READY_DRY_RUN)
        self.assertEqual(result.track.uid, 123)

    def test_wrong_uid(self):
        self.reject(Request(replace(self.live, expected_uid=234)))

    def test_unknown_id(self):
        self.reject(Request(replace(self.live, track_id=8)))

    def test_wrong_language(self):
        self.reject(Request(replace(self.live, language="fr")))

    def test_flag_conflict(self):
        self.reject(Request(replace(self.live, role="Forced")))

    def test_other_codec(self):
        self.sim.data["tracks"][0]["properties"]["codec_id"] = "S_TEXT/UTF8"
        self.reject(self.publish)

    def test_video(self):
        self.sim.data["tracks"][0]["type"] = "video"
        self.reject(self.publish)

    def test_exact_extraction(self):
        result = runner.run(self.dry)
        self.assertEqual(result.extraction_digest, sha256(self.sim.raw).hexdigest())
        self.assertEqual(result.collection.bundle.scope.track, "4")

    def test_attachment(self):
        result = runner.run(self.dry)
        self.assertEqual(result.attachment_count, 1)
        self.assertEqual(result.collection.bundle.evidence.assets[0].digest,
                         sha256(self.sim.font).hexdigest())

    def test_hostile_attachment(self):
        self.sim.data["attachments"][0]["file_name"] = "../../escape.ttf"
        self.check(self.dry, Status.READY_DRY_RUN)
        self.assertNotIn("escape.ttf", str(self.sim.commands))

    def test_external_mismatch(self):
        path = self.root / "external.ass"
        path.write_bytes(self.sim.raw + b"\n")
        self.reject(Request(replace(self.live, external=path)), Status.STALE_EVIDENCE)

    def test_related_review(self):
        path = self.root / "external.ass"
        path.write_bytes(self.sim.raw)
        req = replace(self.publish, live=replace(self.live, external=path, related=True))
        result = self.reject(req, Status.REVIEW_REQUIRED)
        self.assertIsNone(result.collection.bundle.scope.track)

    def test_no_implicit_export(self):
        self.reject(Request(self.sim.req))
        self.assertFalse(self.audit.exists())

    def test_publish_requires_destination(self):
        self.reject(Request(self.live, Mode.PUBLISH))

    def test_destination_requires_publish(self):
        self.reject(Request(self.live, destination=self.out))

    def test_wrong_destination_suffix(self):
        self.reject(replace(self.publish, destination=self.movie))

    def test_exact_publish(self):
        result = self.check(self.publish, Status.PUBLISHED)
        self.assertEqual(self.out.read_bytes(), result.collection.bundle.evidence.transformation.candidate)
        self.assertEqual(result.report.execution.output_digest, result.report.candidate_digest)
        self.assertTrue(result.report.execution.verified)

    def test_writer_refusal(self):
        self.out.write_bytes(b"existing")
        result = self.check(self.publish, Status.REFUSED)
        self.assertEqual(self.out.read_bytes(), b"existing")
        self.assertEqual(result.report.execution.status, publish.Status.REFUSED)

    def test_collision(self):
        self.out.write_bytes(self.sim.raw)
        req = replace(self.publish, live=replace(self.live, external=self.out))
        self.assertEqual(self.check(req, Status.REFUSED).reason, "source_destination_collision")

    def test_writer_failed(self):
        with patch.object(publish, "publish_candidate", side_effect=OSError):
            self.check(self.publish, Status.FAILED)
        self.assertFalse(self.out.exists())

    def test_recovery(self):
        original = publish.publish_candidate
        def uncertain(*args, **kwargs):
            return replace(original(*args, **kwargs), recovery_required=True, status=publish.Status.FAILED)
        with patch.object(publish, "publish_candidate", uncertain):
            result = self.check(self.publish, Status.RECOVERY_REQUIRED)
        self.assertTrue(result.report.execution.installed)

    def test_export(self):
        result = self.check(replace(self.dry, evidence_output=self.audit), Status.READY_DRY_RUN)
        self.assertTrue(result.exported)
        self.assertEqual(self.audit.read_bytes(), result.collection.payload)
        self.assertEqual(stat.S_IMODE(self.audit.stat().st_mode), 0o600)
        self.assertEqual(transport.load(self.audit, result.collection.pin), result.collection.bundle)
        self.assertFalse(self.out.exists())

    def test_export_exists(self):
        self.audit.write_bytes(b"previous")
        self.reject(replace(self.publish, evidence_output=self.audit))
        self.assertEqual(self.audit.read_bytes(), b"previous")

    def test_export_suffix(self):
        self.reject(replace(self.publish, evidence_output=self.out))

    def test_manual_cli(self):
        src = self.root / "exact.ass"
        src.write_bytes(self.sim.raw)
        result = runner.run(replace(self.dry, evidence_output=self.audit))
        with redirect_stdout(StringIO()):
            self.assertEqual(cli.main([str(src), "--evidence", str(self.audit),
                                       "--trusted-sha256", result.collection.pin]), 0)

    def test_pin(self):
        result = runner.run(self.dry).collection
        self.assertEqual(result.pin, sha256(transport.encode(result.bundle)).hexdigest())

    def test_determinism(self):
        self.assertEqual(live_cli.summary(runner.run(self.dry)), live_cli.summary(runner.run(self.dry)))

    def test_no_archive_retry(self):
        with patch.object(collector, "verify", side_effect=AssertionError):
            self.sim.host.side_effect = ValueError("renderer")
            self.reject(self.publish, Status.FAILED)

    def test_extraction_error(self):
        self.sim.after = lambda mode: (_ for _ in ()).throw(OSError())
        self.reject(self.publish, Status.FAILED)

    def test_orchestration_error(self):
        with patch.object(orchestrator, "_run", side_effect=RuntimeError):
            self.reject(self.publish, Status.FAILED)

    def test_cleanup_failure(self):
        original = collector.container_extract._temporary
        def temp(path):
            obj = original(path)
            clean = obj.cleanup
            def fail():
                clean()
                raise OSError()
            obj.cleanup = fail
            return obj
        with patch.object(collector.container_extract, "_temporary", temp):
            self.reject(self.dry, Status.RECOVERY_REQUIRED)

    def test_no_stable_calls(self):
        with patch("kurina.engine.runtime.process_plan", side_effect=AssertionError), \
                patch("kurina.engine.runtime.validate_output", side_effect=AssertionError), \
                patch("kurina.engine.runtime.build_mkvmerge_command", side_effect=AssertionError), \
                patch.object(cli, "main", side_effect=AssertionError):
            self.check(self.publish, Status.PUBLISHED)

    def test_coretext(self):
        self.sim.host.return_value = replace(self.sim.base.host, renderer="ffmpeg version test / a / b / coretext")
        result = self.reject(self.publish, Status.UNSUPPORTED)
        self.assertEqual(result.collection.provider, "coretext")
        self.sim.control.assert_not_called()

    def test_schemas(self):
        r = runner.run(self.publish)
        self.assertEqual((r.schema, r.collection.schema, r.collection.bundle.schema,
                          r.collection.bundle.receipt.schema, r.report.schema, r.report.execution.schema),
                         ("source-fusion-live-run-v1", "source-fusion-collection-v1", "source-fusion-input-v1",
                          "publication-v4", "source-fusion-orchestrator-v1", "ass-publication-v1"))

    @contextmanager
    def after_collection(self, change):
        collect = collector._collect
        def intercept(*args):
            return change(collect(*args))
        with patch.object(collector, "_collect", intercept):
            yield

    def test_after_inspection(self):
        inspect = mkv.inspect
        def intercept(path):
            info = inspect(path)
            self.movie.write_bytes(b"changed")
            return info
        with patch.object(mkv, "inspect", intercept):
            self.reject(self.publish, Status.STALE_EVIDENCE)

    def test_after_extraction(self):
        self.sim.host.side_effect = lambda *a, **k: (self.movie.write_bytes(b"changed"), self.sim.base.host)[1]
        self.reject(self.publish, Status.STALE_EVIDENCE)

    def test_after_collection(self):
        with self.after_collection(lambda c: (self.movie.write_bytes(b"changed"), c)[1]):
            self.reject(self.publish, Status.STALE_EVIDENCE)

    def test_evidence_object_change(self):
        with self.after_collection(lambda c: replace(c, bundle=replace(c.bundle, schema="modified"))):
            self.reject(self.publish, Status.STALE_EVIDENCE)

    def test_payload_change(self):
        with self.after_collection(lambda c: replace(c, payload=c.payload + b" ")):
            self.reject(self.publish, Status.STALE_EVIDENCE)

    def test_collector_disagreement(self):
        with self.after_collection(lambda c: replace(c, verdict="REVIEW")):
            self.reject(self.publish, Status.STALE_EVIDENCE)

    def test_pin_change(self):
        with self.after_collection(lambda c: replace(c, pin="1"*64)):
            self.reject(self.publish, Status.STALE_EVIDENCE)

    def test_renderer_change(self):
        with self.after_collection(lambda c: replace(c, binary_digest="0"*64)):
            self.reject(self.publish, Status.STALE_EVIDENCE)

    def test_tool_change(self):
        def change(c):
            mkv.discover.return_value = mkv.Tool(Path("other"), "0"*64, "new")
            return c
        with patch.object(mkv, "discover", wraps=mkv.discover), self.after_collection(change):
            self.reject(self.publish, Status.STALE_EVIDENCE)

    def test_source_before_readiness(self):
        original = orchestrator.transform
        def mutate(*args):
            self.movie.write_bytes(b"mutation")
            return original(*args)
        with patch.object(orchestrator, "transform", mutate):
            self.reject(self.publish, Status.STALE_EVIDENCE)

    @contextmanager
    def after_readiness(self, change):
        evaluate = publication.evaluate_publication_readiness
        calls = 0
        def intercept(*args):
            nonlocal calls
            calls += 1
            decision = evaluate(*args)
            return change(decision, args[3]) if calls == 2 else decision
        with patch.object(publication, "evaluate_publication_readiness", intercept):
            yield

    def test_source_before_publish(self):
        with self.after_readiness(lambda d, e: (self.movie.write_bytes(b"changed"), d)[1]):
            self.reject(self.publish, Status.STALE_EVIDENCE)

    def test_candidate_after_readiness(self):
        def change(decision, evidence):
            object.__setattr__(evidence.transformation, "candidate", b"modified")
            return decision
        with self.after_readiness(change):
            self.reject(self.publish, Status.STALE_EVIDENCE)

    def test_destination_race(self):
        with self.after_readiness(lambda d, e: (self.out.write_bytes(b"other"), d)[1]):
            self.check(self.publish, Status.REFUSED)
        self.assertEqual(self.out.read_bytes(), b"other")

    def test_post_install_source_change(self):
        original = publish.publish_candidate
        def mutate(*args, **kwargs):
            execution = original(*args, **kwargs)
            self.movie.write_bytes(b"changed")
            return execution
        with patch.object(publish, "publish_candidate", mutate):
            result = self.check(self.publish, Status.RECOVERY_REQUIRED)
        self.assertTrue(result.report.execution.installed)

    def verdict(self, verdict, status):
        with self.after_readiness(lambda d, e: replace(d, verdict=verdict)):
            self.reject(self.publish, status)

    def test_blocked(self):
        self.verdict(publication.Verdict.BLOCKED, Status.BLOCKED)

    def test_stale(self):
        self.verdict(publication.Verdict.STALE_EVIDENCE, Status.STALE_EVIDENCE)

    def test_review(self):
        self.verdict(publication.Verdict.REVIEW, Status.REVIEW_REQUIRED)

    def test_unsupported(self):
        self.verdict(publication.Verdict.UNSUPPORTED, Status.UNSUPPORTED)


class CommandTests(unittest.TestCase):
    args = ["input.mkv", "--episode", "E12", "--track-id", "0"]

    def usage(self, args):
        with patch.object(runner, "run", side_effect=AssertionError), redirect_stderr(StringIO()):
            self.assertEqual(live_cli.main(args), 64)

    def test_explicit_id(self):
        self.usage(self.args[:3])

    def test_ambiguous_id(self):
        self.usage(self.args + ["--track-id=2"])

    def test_force(self):
        self.usage(self.args + ["--force"])

    def test_publish_alone(self):
        self.usage(self.args + ["--publish"])

    def test_destination_alone(self):
        self.usage(self.args + ["--destination", "out.ass"])

    def test_no_pack(self):
        self.usage(self.args + ["--trusted-pack", "input"])

    def test_related_alone(self):
        self.usage(self.args + ["--related"])

    def test_peer(self):
        req, _ = live_cli.parse(self.args + ["--peer", "track.ass", "peer", "en", "--focus", "15"])
        self.assertEqual(req.live.peers, (collector.Track(Path("track.ass"), "peer", "en"),))
        self.assertEqual(req.live.focus, (15,))

    def test_default(self):
        request, machine = live_cli.parse(self.args)
        self.assertFalse(machine)
        self.assertEqual(request.mode, Mode.DRY_RUN)
        self.assertIsNone(request.destination)
        self.assertIsNone(request.evidence_output)

    def test_exit_codes(self):
        for status, expected in zip(Status, (0, 2, 3, 4, 5, 6, 7, 0, 8), strict=True):
            with self.subTest(status=status), redirect_stdout(StringIO()) as out, patch.object(
                    runner, "run", return_value=runner.Result(Mode.DRY_RUN, status, "reason")):
                self.assertEqual(live_cli.main(self.args + ["--json"]), expected)
                self.assertEqual(json.loads(out.getvalue())["status"], status.value)

    def test_summary_private(self):
        with redirect_stdout(StringIO()) as out:
            live_cli.main(self.args + ["--json"])
        self.assertNotIn("input.mkv", out.getvalue())
        self.assertEqual(json.loads(out.getvalue())["schema"], "source-fusion-live-run-v1")

    def test_human(self):
        with redirect_stdout(StringIO()) as out:
            live_cli.main(self.args)
        self.assertIn("DRY_RUN", out.getvalue())
        self.assertIn("No candidate ASS published", out.getvalue())


class LiveAcceptance(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        try:
            self.merge = mkv.discover("mkvmerge").path
            mkv.discover("mkvextract")
        except mkv.ContainerError as exc:
            if str(exc).startswith("missing_"):
                self.skipTest(str(exc))
            raise
        self.movie = self.root / "episode ; $x.mkv"
        self.output = self.root / "output.ass"
        self.audit = self.root / "audit.json"

    def build(self, font, video=True):
        ass = self.root / "input.ass"
        ass.write_text(script(), encoding="utf-8")
        args = [self.merge, "-q", "-o", self.movie]
        if video:
            video_path = self.root / "black.mkv"
            subprocess.run([shutil.which("ffmpeg"), "-v", "error", "-f", "lavfi", "-i",
                            "color=black:s=320x240:d=2", "-c:v", "ffv1", video_path],
                           check=True, timeout=30)
            args.append(video_path)
        subprocess.run([*args, "--language", "0:eng", ass, "--attach-file", font], check=True, timeout=30)
        self.info = mkv.inspect(self.movie)
        self.permissions = self.movie.stat().st_mode
        self.before = set(self.root.iterdir())
        self.track = self.info.tracks[int(video)]
        self.args = [str(self.movie), "--episode", "E12", "--track-id", str(self.track.id),
                     "--container-sha256", self.info.identity.digest, "--track-uid", str(self.track.uid),
                     "--language", "eng", "--role", "Full", "--json"]

    def invoke(self, *args, expected=0):
        with redirect_stdout(StringIO()) as out, patch("kurina.engine.runtime.process_plan",
                side_effect=AssertionError), patch("kurina.engine.runtime.build_mkvmerge_command",
                side_effect=AssertionError), patch("kurina.engine.runtime.validate_output",
                side_effect=AssertionError):
            code = live_cli.main([*self.args, *args])
        text = out.getvalue()
        if expected is None:
            expected = 5 if json.loads(text)["provider"] == "coretext" else 0
        self.assertEqual(code, expected, text)
        self.assertNotIn(str(self.root), text)
        self.assertNotIn("Dialogue:", text)
        self.assertNotIn("kurina-live-", text)
        self.assertEqual(mkv.snapshot(self.movie), self.info.identity)
        self.assertEqual(self.movie.stat().st_mode, self.permissions)
        return json.loads(text)

    def ready_fixture(self):
        if not (shutil.which("fc-match") and shutil.which("ffmpeg")):
            self.skipTest("Requires FFmpeg and fontconfig")
        font = Path(subprocess.check_output(["fc-match", "-f", "%{file}", FONT], text=True))
        if font.name != "DejaVuSans.ttf":
            self.skipTest("Requires DejaVu Sans")
        self.build(font)
        self.assertEqual(self.info.tracks[0].type, "video")

    def test_dry(self):
        self.ready_fixture()
        with patch.object(publish, "publish_candidate", side_effect=AssertionError):
            data = self.invoke(expected=None)
        self.assertEqual(data["status"], "UNSUPPORTED" if data["provider"] == "coretext" else "READY_DRY_RUN")
        self.assertEqual(data["attachments"], 1)
        self.assertEqual(set(self.root.iterdir()), self.before)

    def test_publish(self):
        self.ready_fixture()
        dry = runner.run(live_cli.parse(self.args)[0])
        if dry.collection and dry.collection.provider == "coretext":
            self.assertEqual(dry.status, Status.UNSUPPORTED)
            self.skipTest("CoreText has no controlled READY path")
        self.assertEqual(dry.status, Status.READY_DRY_RUN, dry.reason)
        data = self.invoke("--publish", "--destination", str(self.output),
                           "--evidence-output", str(self.audit))
        self.assertEqual(data["status"], "PUBLISHED")
        self.assertEqual(data["pin"], dry.collection.pin)
        self.assertEqual(self.audit.read_bytes(), dry.collection.payload)
        self.assertEqual(self.output.read_bytes(), dry.collection.bundle.evidence.transformation.candidate)
        self.assertEqual(data["writer"]["output_sha256"], dry.report.candidate_digest)
        self.assertEqual(set(self.root.iterdir()), self.before | {self.audit, self.output})

    def test_coretext_without_fontconfig(self):
        # Actual tools and descriptor-bound extraction. Only the renderer is simulated.
        font = self.root / "face.ttf"
        font.write_bytes(sfnt(family=FONT))
        self.build(font, video=False)
        def host(raw, candidate, plan, **kwargs):
            result = fixture(raw.decode("utf-8-sig")).host
            return replace(result, source_digest=sha256(raw).hexdigest(),
                           candidate_digest=candidate.candidate_digest,
                           renderer="ffmpeg version test / api / library / coretext")
        with patch.object(collector, "_tool", return_value="b"*64), \
                patch.object(collector.render_validation, "validate", host), \
                patch.object(collector.controlled_render, "validate", side_effect=AssertionError), \
                patch.object(publish, "publish_candidate", side_effect=AssertionError):
            data = self.invoke("--publish", "--destination", str(self.output), expected=5)
        self.assertEqual(data["status"], "UNSUPPORTED")
        self.assertTrue(data["exact_track"])
        self.assertEqual(data["fonts"], 1)
        self.assertFalse(data["attempted"])
        self.assertEqual(set(self.root.iterdir()), self.before)
