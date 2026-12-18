"""Simulate provider decisions without requiring a particular libass build."""
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from kurina.source_fusion import controlled_render as cr
from kurina.source_fusion.publication import capture_receipt, evaluate_publication_readiness
from . import acceptance_publication as acceptance
from .test_publication import fixture
from .test_render_validation import script


class ProviderTests(unittest.TestCase):
    def setUp(self):
        work = TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.path = Path(work.name).resolve() / "source.ass"
        self.path.write_bytes(script().encode())
        self.base = fixture(script())
        host = replace(self.base.host, renderer=self.base.host.renderer.replace("fontconfig", "coretext"))
        blocked = replace(self.base.controlled, verdict=cr.Verdict.BLOCKED, isolated=False,
                          comparison=None, original=(), candidate=(), reason="Unverified font provider")
        self.core = replace(self.base, host=host, controlled=blocked)

    def check(self, evidence, provider="coretext"):
        receipt = capture_receipt(evidence)
        decision = evaluate_publication_readiness(self.path.read_bytes(), evidence.transformation.candidate,
                                                  evidence.scope, evidence, receipt)
        active = acceptance.PublicationAcceptance().check_provider(
            {provider}, decision, self.path, evidence, receipt)
        acceptance.require_controlled({active})

    def test_only_historical_control_skips(self):
        with self.assertRaisesRegex(unittest.SkipTest, "CoreText"):
            self.check(self.core)
        suite = acceptance.load_tests(unittest.TestLoader(), unittest.TestSuite(), None)
        self.assertIn("test_exact_bytes_and_execution", [case._testMethodName for case in suite])

    def test_host_render_failure_is_not_skipped(self):
        with self.assertRaises(AssertionError):
            self.check(replace(self.core, host=replace(self.core.host, samples=())))

    def test_controlled_render_failure_is_not_skipped(self):
        with self.assertRaises(AssertionError):
            self.check(replace(self.core, controlled=replace(self.core.controlled, reason="bad render")))

    def test_writer_failure_is_not_skipped(self):
        with patch.object(acceptance, "publish_candidate", side_effect=OSError("disk failure")):
            with self.assertRaisesRegex(OSError, "disk failure"):
                self.check(self.core)

    def test_fontconfig_requires_success(self):
        self.check(self.base, "fontconfig")
        with self.assertRaises(AssertionError):
            self.check(replace(self.base, controlled=self.core.controlled), "fontconfig")

    def test_host_and_controlled_provider_must_agree(self):
        with self.assertRaises(AssertionError):
            self.check(self.base)
