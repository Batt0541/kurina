"""Filesystem tests with actual Phase 3E decisions over synthetic evidence."""
from contextlib import ExitStack
from copy import deepcopy
from dataclasses import FrozenInstanceError, replace
from hashlib import sha256
from codecs import BOM_UTF8
import os
from pathlib import Path
import stat
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from kurina.source_fusion import publish
from kurina.source_fusion.publication import Verdict, capture_receipt, evaluate_publication_readiness
from kurina.source_fusion.publish import Status, publish_candidate
from .test_publication import fixture
from .test_render_validation import script


class WriterTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.source = self.root / "source.ass"
        self.directory = self.root / "out"
        self.directory.mkdir(mode=0o700)
        self.target = self.directory / "result.ass"
        self.prepare(script())

    def prepare(self, text):
        self.raw = text.encode()
        self.source.write_bytes(self.raw)
        self.e = fixture(text)
        self.candidate = self.e.transformation.candidate
        self.receipt = capture_receipt(self.e)
        self.a = evaluate_publication_readiness(self.raw, self.candidate, self.e.scope,
                                                self.e, self.receipt)
        self.assertIs(self.a.verdict, Verdict.READY, self.a.checks)

    def call(self, **changes):
        args = dict(source=self.source, candidate=self.candidate, assessment=self.a,
                    destination=self.target, evidence=self.e, receipt=self.receipt)
        args.update(changes)
        return publish_candidate(**args)

    def refused(self, reason, **changes):
        paths = set(self.directory.iterdir())
        source = self.source.read_bytes()
        result = self.call(**changes)
        self.assertEqual((result.status, result.reason), (Status.REFUSED, reason))
        self.assertEqual(result.bytes_written, 0)
        self.assertEqual(paths, set(self.directory.iterdir()))
        self.assertEqual(source, self.source.read_bytes())
        return result

    def failed(self, reason):
        result = self.call()
        self.assertEqual((result.status, result.reason), (Status.FAILED, reason))
        self.assertFalse(result.verified or result.recovery_required)
        self.assertEqual(list(self.directory.iterdir()), [])
        self.assertEqual(self.source.read_bytes(), self.raw)

    def test_exact_bytes_and_execution(self):
        old = deepcopy(self.a)
        raw, candidate = self.raw, self.candidate
        result = self.call()
        self.assertIs(result.status, Status.PUBLISHED)
        self.assertTrue(result.verified)
        self.assertFalse(result.recovery_required)
        self.assertEqual(result.receipt, self.receipt)
        self.assertEqual(result.schema, "ass-publication-v1")
        self.assertEqual(result.destination, str(self.target))
        self.assertEqual(result.source_digest, sha256(raw).hexdigest())
        self.assertEqual(result.candidate_digest, result.output_digest)
        self.assertEqual(result.output_digest, sha256(candidate).hexdigest())
        self.assertEqual(result.bytes_written, len(candidate))
        self.assertEqual(self.target.read_bytes(), candidate)
        self.assertEqual(self.source.read_bytes(), raw)
        self.assertEqual(self.a, old)
        self.assertEqual(self.e.transformation.candidate, candidate)
        self.assertEqual(list(self.directory.iterdir()), [self.target])
        self.assertEqual(stat.S_IMODE(self.target.stat().st_mode), 0o600)
        self.assertEqual(self.target.stat().st_nlink, 1)
        with self.assertRaises(FrozenInstanceError):
            result.verified = False

    def test_bom_crlf_no_final_newline_and_opaque_bytes(self):
        text = script().replace("[Events]", "; preserved π\n[Events]")
        self.prepare("\ufeff"+text.rstrip().replace("\n", "\r\n"))
        self.assertIs(self.call().status, Status.PUBLISHED)
        data = self.target.read_bytes()
        self.assertEqual(data, self.candidate)
        self.assertTrue(data.startswith(BOM_UTF8))
        self.assertIn("; preserved π\r\n".encode(), data)
        self.assertFalse(data.endswith(b"\n"))

    def test_every_non_ready_verdict_before_io(self):
        with patch("os.open", side_effect=AssertionError("unexpected IO")):
            for verdict in Verdict:
                if verdict is not Verdict.READY:
                    with self.subTest(verdict=verdict):
                        a = replace(self.a, verdict=verdict)
                        first = self.call(assessment=a)
                        self.assertIs(first.status, Status.REFUSED)
                        self.assertEqual(first, self.call(assessment=a))

    def test_missing_or_inconsistent_checks(self):
        self.refused("invalid_assessment", assessment=replace(self.a, checks=()))
        checks = (replace(self.a.checks[0], state=Verdict.REVIEW),)+self.a.checks[1:]
        self.refused("invalid_assessment", assessment=replace(self.a, checks=checks))

    def test_changed_assessment_digests(self):
        self.refused("candidate_digest_mismatch", assessment=replace(self.a, candidate_digest="0"*64))
        self.refused("stale_evidence", assessment=replace(self.a, source_digest="0"*64))

    def test_stale_schema(self):
        stale = replace(self.receipt, schema="publication-v3")
        self.refused("stale_evidence", receipt=stale, assessment=replace(self.a, receipt=stale))

    def test_stale_receipt_or_changed_evidence(self):
        stale = replace(self.receipt, bundle="0"*64)
        self.refused("stale_evidence", receipt=stale, assessment=replace(self.a, receipt=stale))
        self.refused("stale_evidence", evidence=replace(self.e, assets=()))
        self.refused("stale_evidence", assessment=replace(self.a, receipt=None))

    def test_changed_source(self):
        self.source.write_bytes(self.raw+b"x")
        self.refused("source_digest_mismatch")

    def test_changed_or_mutable_candidate(self):
        self.refused("candidate_digest_mismatch", candidate=self.candidate+b"x")
        self.refused("candidate_digest_mismatch", candidate=bytearray(self.candidate))

    def test_source_collision(self):
        self.refused("source_destination_collision", destination=self.source)

    def test_hard_link_to_source(self):
        os.link(self.source, self.target)
        self.refused("source_destination_collision")

    def test_symlink_to_source(self):
        self.target.symlink_to(self.source)
        self.refused("unsafe_destination")

    def test_dangling_symlink(self):
        self.target.symlink_to(self.root/"missing")
        self.refused("unsafe_destination")

    def test_source_symlink_and_missing_source(self):
        alias = self.root/"alias.ass"
        alias.symlink_to(self.source)
        self.refused("unsafe_source", source=alias)
        self.refused("unsafe_source", source=self.root/"missing")

    def test_symlink_ancestor(self):
        alias = self.root/"link"
        alias.symlink_to(self.directory, target_is_directory=True)
        self.refused("unsafe_destination", destination=alias/"out.ass")

    def test_unsafe_paths(self):
        for value in (None, "", "relative.ass", self.directory/".."/"out.ass",
                      self.directory/"out.mkv", str(self.target)+"/", "/dev/null", "/x\0.ass"):
            with self.subTest(value=value):
                self.refused("unsafe_destination", destination=value)

    def test_existing_destination(self):
        self.target.write_bytes(b"keep")
        self.refused("destination_exists")
        self.assertEqual(self.target.read_bytes(), b"keep")

    def test_repeated_publication(self):
        self.assertIs(self.call().status, Status.PUBLISHED)
        identity = self.target.stat()
        self.refused("destination_exists")
        self.assertTrue(os.path.samestat(identity, self.target.stat()))
        self.assertEqual(self.target.read_bytes(), self.candidate)

    def test_directory(self):
        self.target.mkdir()
        self.refused("unsafe_destination")

    def test_fifo(self):
        os.mkfifo(self.target)
        self.refused("unsafe_destination")

    def test_missing_parent(self):
        self.refused("unsafe_destination", destination=self.directory/"gone"/"file.ass")

    def test_unmanaged_parent(self):
        self.directory.chmod(0o777)
        self.refused("unmanaged_directory")

    def test_permission_denied_at_create(self):
        original = os.open

        def denied(path, flags, *args, **kwargs):
            if flags & os.O_CREAT:
                self.assertTrue(flags & os.O_EXCL)
                raise PermissionError
            return original(path, flags, *args, **kwargs)

        with patch("os.open", denied):
            self.failed("temp_create_failed")

    def test_temp_collision_does_not_remove_other_file(self):
        other = self.directory/".kurina-fixed.tmp"
        other.write_bytes(b"other")
        with patch("secrets.token_hex", return_value="fixed"):
            self.assertEqual(self.call().reason, "temp_create_failed")
        self.assertEqual(other.read_bytes(), b"other")
        self.assertFalse(self.target.exists())

    def test_partial_write(self):
        write = os.write
        with patch("os.write", lambda fd, data: write(fd, data[:7])):
            self.failed("short_write")

    def test_disk_failure(self):
        with patch("os.write", side_effect=OSError("disk full")):
            self.failed("write_failed")

    def test_interruption(self):
        with patch("os.write", side_effect=KeyboardInterrupt):
            self.failed("interrupted")

    def test_file_fsync_failure(self):
        with patch("os.fsync", side_effect=OSError):
            self.failed("fsync_failed")

    def test_temp_corruption(self):
        write = os.write
        with patch("os.write", lambda fd, data: write(fd, b"x"*len(data))):
            self.failed("temp_digest_mismatch")

    def test_no_replace_race(self):
        link = os.link

        def race(*args, **kwargs):
            self.target.write_bytes(b"winner")
            link(*args, **kwargs)

        with patch("os.link", race):
            result = self.call()
        self.assertIs(result.status, Status.FAILED)
        self.assertEqual(result.reason, "install_race")
        self.assertEqual(self.target.read_bytes(), b"winner")
        self.assertEqual(list(self.directory.iterdir()), [self.target])
        self.assertEqual(self.source.read_bytes(), self.raw)

    def test_unsupported_link_has_no_fallback(self):
        with patch("os.link", side_effect=NotImplementedError):
            self.failed("unsupported_platform")

    def test_source_replaced_while_staging(self):
        write = os.write

        def swap(fd, data):
            backup = self.root/"original.ass"
            self.source.rename(backup)
            self.source.write_bytes(backup.read_bytes())
            return write(fd, data)

        with patch("os.write", swap):
            self.failed("source_identity_changed")

    def test_directory_swapped_while_staging(self):
        old = self.root/"moved"
        write = os.write

        def swap(fd, data):
            self.directory.rename(old)
            self.directory.mkdir()
            return write(fd, data)

        with patch("os.write", swap):
            self.failed("directory_changed")
        self.assertEqual(list(old.iterdir()), [])

    def post_install_failure(self, reason):
        result = self.call()
        self.assertEqual((result.status, result.reason), (Status.FAILED, reason))
        self.assertTrue(result.recovery_required)
        self.assertFalse(result.verified)
        self.assertEqual(self.target.read_bytes(), self.candidate)
        self.assertEqual(list(self.directory.iterdir()), [self.target])
        self.assertEqual(self.source.read_bytes(), self.raw)

    def test_directory_fsync_failure(self):
        with patch("os.fsync", side_effect=[None, OSError()]):
            self.post_install_failure("directory_fsync_failed")

    def test_final_verification_failures(self):
        read = publish._read
        for reason, value in (("output_length_mismatch", ("f"*64, 1)),
                              ("output_digest_mismatch", ("f"*64, len(self.candidate)))):
            with self.subTest(reason=reason):
                def faulty(directory, name, identity):
                    return value if name == self.target.name else read(directory, name, identity)

                with patch.object(publish, "_read", faulty):
                    self.post_install_failure(reason)
                self.target.unlink()

    def test_replaced_output_is_never_removed(self):
        sync = os.fsync

        def swap(fd):
            if stat.S_ISDIR(os.fstat(fd).st_mode):
                self.target.unlink()
                self.target.write_bytes(b"other")
            sync(fd)

        with patch("os.fsync", swap):
            result = self.call()
        self.assertIs(result.status, Status.FAILED)
        self.assertTrue(result.recovery_required)
        self.assertEqual(self.target.read_bytes(), b"other")

    def test_no_renderer_transform_shell_or_remux(self):
        with ExitStack() as stack:
            for name in ("os.system", "subprocess.Popen", "kurina.source_fusion.publication.transform",
                         "kurina.source_fusion.canonical_transform.transform",
                         "kurina.engine.runtime.process_plan", "kurina.engine.runtime.validate_output",
                         "kurina.engine.runtime.build_mkvmerge_command"):
                stack.enter_context(patch(name, side_effect=AssertionError(name)))
            self.assertIs(self.call().status, Status.PUBLISHED)

    def test_non_writable_parent_even_as_root(self):
        self.directory.chmod(0o500)
        try:
            self.refused("destination_not_writable")
        finally:
            self.directory.chmod(0o700)

    def test_changed_source_during_staging(self):
        write = os.write

        def concurrent_edit(fd, data):
            self.source.write_bytes(b"edited independently")
            return write(fd, data)

        with patch("os.write", concurrent_edit):
            result = self.call()
        self.assertIs(result.status, Status.FAILED)
        self.assertEqual(result.reason, "source_digest_mismatch")
        self.assertEqual(self.source.read_bytes(), b"edited independently")
        self.assertFalse(list(self.directory.iterdir()))

    def test_symlink_race_at_install(self):
        link = os.link

        def race(*args, **kwargs):
            self.target.symlink_to(self.source)
            link(*args, **kwargs)

        with patch("os.link", race):
            result = self.call()
        self.assertEqual(result.reason, "install_race")
        self.assertTrue(self.target.is_symlink())
        self.assertEqual(self.source.read_bytes(), self.raw)

    def test_staging_name_replaced(self):
        sync = os.fsync

        def swap(fd):
            sync(fd)
            stage, = self.directory.iterdir()
            stage.unlink()
            stage.write_bytes(b"someone else's file")

        with patch("os.fsync", swap):
            result = self.call()
        self.assertIs(result.status, Status.FAILED)
        self.assertTrue(result.recovery_required)
        self.assertFalse(self.target.exists())
        other, = self.directory.iterdir()
        self.assertEqual(other.read_bytes(), b"someone else's file")

    def test_interruption_after_link(self):
        link = os.link

        def interrupt(*args, **kwargs):
            link(*args, **kwargs)
            raise KeyboardInterrupt

        with patch("os.link", interrupt):
            self.post_install_failure("interrupted")

    def test_cleanup_error_reports_recovery(self):
        with patch("os.unlink", side_effect=PermissionError):
            result = self.call()
        self.assertEqual(result.reason, "cleanup_failed")
        self.assertTrue(result.installed and result.recovery_required)
        self.assertFalse(result.verified)
        self.assertEqual(self.target.read_bytes(), self.candidate)

    def test_competing_publishers(self):
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=4) as pool:
            outcomes = list(pool.map(lambda _: self.call(), range(4)))
        self.assertEqual(sum(r.status is Status.PUBLISHED for r in outcomes), 1)
        self.assertTrue(all(r.reason in {"verified", "destination_exists", "install_race"}
                            for r in outcomes))
        self.assertEqual(self.target.read_bytes(), self.candidate)
        self.assertEqual(list(self.directory.iterdir()), [self.target])
