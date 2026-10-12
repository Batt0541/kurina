from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock


class KurinaV081MediaIdentityTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old_home = os.environ.get("HOME")
        os.environ["HOME"] = self.tmp.name
        import kurina.storage.database as dbmod
        dbmod._default_db = None

    def tearDown(self):
        if self.old_home is None:
            os.environ.pop("HOME", None)
        else:
            os.environ["HOME"] = self.old_home
        import kurina.storage.database as dbmod
        dbmod._default_db = None
        self.tmp.cleanup()

    def test_arcadia_numeric_batch_is_series_without_existing_profile(self):
        from kurina.application.media_identity import MediaKind, build_media_kind_inference
        from kurina.domain.inference import ResolutionAction
        root = Path(self.tmp.name) / "Arcadia of My Youth - Endless Orbit SSX"
        root.mkdir()
        files = []
        for n in range(1, 23):
            p = root / f"{n:02d}.mkv"
            p.touch(); files.append(p)
        result = build_media_kind_inference(files=files, selected_root=root)
        self.assertIs(result.kind, MediaKind.SERIES)
        self.assertIs(result.resolution.action, ResolutionAction.AUTO)
        self.assertTrue(any(e.code == "media-kind.numeric-episode-batch" for e in result.resolution.evidence))

    def test_numbered_release_names_are_series_evidence(self):
        from kurina.application.media_identity import MediaKind, build_media_kind_inference
        from kurina.domain.inference import ResolutionAction
        root = Path(self.tmp.name) / "Arcadia of My Youth - Endless Orbit SSX"
        root.mkdir()
        files = []
        for n in range(1, 8):
            p = root / f"Arcadia of My Youth - Endless Orbit SSX - {n:02d} [1080p].mkv"
            p.touch(); files.append(p)
        result = build_media_kind_inference(files=files, selected_root=root)
        self.assertIs(result.kind, MediaKind.SERIES)
        self.assertIs(result.resolution.action, ResolutionAction.AUTO)
        self.assertTrue(any(e.code == "media-kind.repeated-numbered-release" for e in result.resolution.evidence))

    def test_single_unstructured_file_defaults_to_movie(self):
        from kurina.application.media_identity import MediaKind, build_media_kind_inference
        from kurina.domain.inference import ResolutionAction
        root = Path(self.tmp.name) / "Porco Rosso"
        root.mkdir(); p = root / "Porco Rosso.mkv"; p.touch()
        result = build_media_kind_inference(files=[p], selected_root=root)
        self.assertIs(result.kind, MediaKind.MOVIE)
        self.assertIs(result.resolution.action, ResolutionAction.AUTO)

    def test_heterogeneous_movie_collection_asks_instead_of_guessing_series(self):
        from kurina.application.media_identity import build_media_kind_inference
        from kurina.domain.inference import ResolutionAction
        root = Path(self.tmp.name) / "Studio Ghibli"
        root.mkdir()
        files = [root / "Porco Rosso.mkv", root / "Spirited Away.mkv", root / "Ponyo.mkv"]
        for p in files: p.touch()
        result = build_media_kind_inference(files=files, selected_root=root)
        self.assertIs(result.resolution.action, ResolutionAction.ASK)

    def test_known_series_profile_strengthens_series_but_does_not_require_old_router(self):
        from kurina.application.media_identity import MediaKind, build_media_kind_inference
        from kurina.domain.inference import ResolutionAction
        root = Path(self.tmp.name) / "Known Show"
        root.mkdir(); p = root / "weird-name.mkv"; p.touch()
        result = build_media_kind_inference(
            files=[p], selected_root=root, known_kind="series", known_confidence=0.97
        )
        self.assertIs(result.kind, MediaKind.SERIES)
        self.assertIs(result.resolution.action, ResolutionAction.AUTO)

    def test_arcadia_composite_alias_evidence_can_resolve_series(self):
        from kurina.domain.identity import EvidenceKind, SeriesIdentityHint
        from kurina.engine import runtime
        hint = SeriesIdentityHint(
            title="Arcadia of My Youth: Endless Orbit SSX", year="1982",
            source="folder-path", matches=1, total=1, confidence=0.78,
            kind=EvidenceKind.PATH_COMPONENT, path=Path("/tmp/Arcadia"),
        )
        arcadia = {
            "_series_id": 79765,
            "name": "わが青春のアルカディア・無限軌道ＳＳＸ",
            "year": "1982",
            "aliases": ["Endless Orbit SSX", "Arcadia of My Youth: Infinite Course SSX", "Waga Seishun no Arcadia: Mugen Kidō SSX"],
        }
        noise = {"_series_id": 123, "name": "Arcadia", "year": "2010", "aliases": []}
        selected = runtime.choose_tvdb_series_from_identity([noise, arcadia], hint)
        self.assertIsNotNone(selected)
        self.assertEqual(selected["_series_id"], 79765)
        self.assertEqual(selected.get("_identity_match_mode"), "combined provider title/alias evidence")

    def test_manual_tvdb_id_is_entity_aware_and_can_select_series(self):
        from kurina.engine import runtime

        def fake_http(path, token=""):
            if path.startswith("/series/79765"):
                return {"data": {
                    "id": 79765,
                    "name": "わが青春のアルカディア・無限軌道ＳＳＸ",
                    "year": "1982",
                    "originalLanguage": "jpn",
                    "aliases": ["Endless Orbit SSX"],
                }}
            if path.startswith("/movies/79765"):
                return {"data": {"id": 79765, "name": "Unrelated Movie", "year": "2007"}}
            raise AssertionError(path)

        with mock.patch.object(runtime, "tvdb_http", side_effect=fake_http), \
             mock.patch.object(runtime, "fetch_tvdb_series_presentation_title", return_value="Arcadia of My Youth: Endless Orbit SSX"), \
             mock.patch("builtins.input", side_effect=["1"]):
            selected = runtime._manual_tvdb_entity_result("token", 79765, expected_kind="movie")
        self.assertEqual(selected.get("_entity_type"), "series")
        self.assertEqual(selected.get("_series_id"), 79765)
        self.assertNotIn("_movie_id", selected)

    def test_ambiguous_numeric_id_has_no_workflow_default(self):
        from kurina.engine import runtime

        def fake_http(path, token=""):
            if path.startswith("/series/79765"):
                return {"data": {"id": 79765, "name": "Arcadia", "year": "1982", "originalLanguage": "jpn"}}
            if path.startswith("/movies/79765"):
                return {"data": {"id": 79765, "name": "Unrelated Movie", "year": "2007"}}
            raise AssertionError(path)

        with mock.patch.object(runtime, "tvdb_http", side_effect=fake_http), \
             mock.patch.object(runtime, "fetch_tvdb_series_presentation_title", return_value="Arcadia"), \
             mock.patch("builtins.input", return_value=""):
            selected = runtime._manual_tvdb_entity_result("token", 79765, expected_kind="movie")
        self.assertIsNone(selected)

    def test_series_search_menu_accepts_direct_tvdb_id_outside_result_indices(self):
        from kurina.engine import runtime
        series = {"_entity_type": "series", "_series_id": 79765, "name": "Arcadia"}
        with mock.patch.object(runtime, "_manual_tvdb_entity_result", return_value=series) as resolver, \
             mock.patch("builtins.input", return_value="79765"):
            selected = runtime.choose_tvdb_search_result([], "Arcadia", token="token")
        resolver.assert_called_once_with("token", 79765, expected_kind="series")
        self.assertEqual(selected["_series_id"], 79765)

    def test_movie_manual_entry_never_silently_reinterprets_series_id_as_movie(self):
        from kurina.engine import runtime

        with mock.patch.object(runtime, "_manual_tvdb_entity_result", return_value={
            "_entity_type": "series", "_series_id": 79765, "_display_name": "Arcadia"
        }) as resolver:
            selected = runtime._manual_movie_result("token", 79765)
        resolver.assert_called_once_with("token", 79765, expected_kind="movie")
        self.assertEqual(selected["_entity_type"], "series")

    def test_top_level_workflows_no_longer_use_old_episodic_gate_for_routing(self):
        from kurina.engine import runtime
        import inspect
        remux_source = inspect.getsource(runtime.media_workflow)
        assess_source = inspect.getsource(runtime.assess_existing_library)
        self.assertIn("resolve_media_kind_for_folder", remux_source)
        self.assertIn("resolve_media_kind_for_folder", assess_source)
        self.assertNotIn("folder_looks_episodic(input_root)", remux_source)
        self.assertNotIn("folder_looks_episodic(library_root)", assess_source)

    def test_v081_version_is_consistent(self):
        import kurina
        from kurina.engine import runtime
        self.assertEqual(kurina.__version__, "0.8.1")
        self.assertEqual(runtime.APP_VERSION, "0.8.1")


if __name__ == "__main__":
    unittest.main()
