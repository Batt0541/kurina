from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path


class KurinaV082DiscoveryPipelineTests(unittest.TestCase):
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

    def _albator_files(self, root: Path, count: int = 22):
        root.mkdir(parents=True, exist_ok=True)
        files = []
        for number in range(1, count + 1):
            path = root / f"albator 84 E{number:02d} Multi VF VOSTFR V2.mkv"
            path.touch()
            files.append(path)
        return files

    def _albator_titles(self, count: int = 22):
        from kurina.domain.media import TitleDB
        return TitleDB(
            by_absolute={n: (1, n, f"Episode {n}") for n in range(1, count + 1)},
            by_season_episode={(1, n): f"Episode {n}" for n in range(1, count + 1)},
            source="test-provider",
        )

    def test_real_albator_release_grammar_is_discovered_collection_first(self):
        from kurina.application.discovery import build_discovery_manifest
        root = Path(self.tmp.name) / "Albator 84"
        files = self._albator_files(root)
        manifest = build_discovery_manifest(selected_root=root, files=files)
        self.assertIsNotNone(manifest.episode_grammar)
        grammar = manifest.episode_grammar
        self.assertEqual(grammar.number_slot, 1)  # 84 = slot 0; E01 = slot 1; V2 = slot 2
        self.assertEqual(grammar.covered_files, 22)
        self.assertEqual(grammar.unique_numbers, 22)
        self.assertTrue(grammar.contiguous)
        self.assertTrue(grammar.starts_at_one)
        self.assertEqual(grammar.number_for(files[0]), 1)
        self.assertEqual(grammar.number_for(files[-1]), 22)
        self.assertIn("albator 84 e{episode}", grammar.common_template)
        self.assertIn("v2", grammar.common_template)

    def test_albator_is_series_without_user_media_kind_question(self):
        from kurina.application.discovery import build_discovery_manifest
        from kurina.application.media_identity import MediaKind, build_media_kind_inference
        from kurina.domain.inference import ResolutionAction
        root = Path(self.tmp.name) / "Albator 84"
        files = self._albator_files(root)
        manifest = build_discovery_manifest(selected_root=root, files=files)
        result = build_media_kind_inference(files=files, selected_root=root, discovery_manifest=manifest)
        self.assertIs(result.kind, MediaKind.SERIES)
        self.assertIs(result.resolution.action, ResolutionAction.AUTO)
        self.assertTrue(any(e.code == "media-kind.discovery-episode-grammar" for e in result.resolution.evidence))

    def test_invariant_series_number_and_release_revision_do_not_steal_episode_slot(self):
        from kurina.application.discovery import build_discovery_manifest
        root = Path(self.tmp.name) / "Albator 84"
        files = self._albator_files(root)
        manifest = build_discovery_manifest(selected_root=root, files=files)
        mapping = {path.name: manifest.episode_ordinal_for(path) for path in files}
        self.assertEqual(mapping[files[0].name], 1)
        self.assertEqual(mapping[files[10].name], 11)
        self.assertNotIn(84, set(mapping.values()))
        self.assertNotEqual(set(mapping.values()), {2})

    def test_provider_corroborates_22_episode_albator_mapping(self):
        from kurina.application.discovery import build_discovery_manifest
        from kurina.application.episode_identity import build_episode_batch_inference
        from kurina.domain.inference import ResolutionAction
        root = Path(self.tmp.name) / "Albator 84"
        files = self._albator_files(root)
        manifest = build_discovery_manifest(selected_root=root, files=files)
        profile = {
            "profile_name": "Albator 84",
            "library_name": "Albator 84",
            "metadata": {"series_id": 79765},
            "episode_detection": {"mode": "auto", "show_tokens": ["Albator 84"], "max_absolute_episode": 22},
        }
        inferred = build_episode_batch_inference(
            files=files,
            selected_root=root,
            profile=profile,
            titles=self._albator_titles(),
            discovery_manifest=manifest,
        )
        self.assertEqual(inferred.auto_count, 22)
        self.assertEqual(inferred.blocked_count, 0)
        self.assertIs(inferred.batch_resolution.action, ResolutionAction.AUTO)
        self.assertTrue(any(e.code == "episode.provider-count-corroboration" for e in inferred.batch_resolution.evidence))
        self.assertEqual(inferred.mapping_for(files[0]).identity.episode, 1)
        self.assertEqual(inferred.mapping_for(files[-1]).identity.episode, 22)

    def test_same_grammar_inside_season_folder_maps_to_season_relative_episode(self):
        from kurina.application.discovery import build_discovery_manifest
        from kurina.application.episode_identity import build_episode_batch_inference
        from kurina.domain.media import TitleDB
        root = Path(self.tmp.name) / "Example Show"
        season = root / "Season 03"
        season.mkdir(parents=True)
        files = []
        for n in range(1, 5):
            p = season / f"Example Show E{n:02d} WEB V2.mkv"
            p.touch(); files.append(p)
        manifest = build_discovery_manifest(selected_root=root, files=files)
        titles = TitleDB(by_season_episode={(3, n): f"S3 Episode {n}" for n in range(1, 5)})
        profile = {"episode_detection": {"mode": "auto", "show_tokens": ["Example Show"]}, "metadata": {"series_id": 999}}
        inferred = build_episode_batch_inference(
            files=files, selected_root=root, profile=profile, titles=titles, discovery_manifest=manifest
        )
        first = inferred.mapping_for(files[0])
        self.assertEqual((first.identity.season, first.identity.episode), (3, 1))

    def test_provider_range_mismatch_blocks_only_out_of_range_episode_claim(self):
        from kurina.application.discovery import build_discovery_manifest
        from kurina.application.episode_identity import build_episode_batch_inference
        from kurina.domain.inference import ResolutionAction
        root = Path(self.tmp.name) / "Albator 84"
        files = self._albator_files(root, 23)
        manifest = build_discovery_manifest(selected_root=root, files=files)
        profile = {
            "episode_detection": {"mode": "auto", "show_tokens": ["Albator 84"], "max_absolute_episode": 99},
            "metadata": {"series_id": 79765},
        }
        inferred = build_episode_batch_inference(
            files=files, selected_root=root, profile=profile,
            titles=self._albator_titles(22), discovery_manifest=manifest,
        )
        self.assertEqual(inferred.mapping_for(files[21]).resolution.action, ResolutionAction.AUTO)
        self.assertEqual(inferred.mapping_for(files[22]).resolution.action, ResolutionAction.BLOCK)
        self.assertTrue(any(flag.code == "episode.numeric-range-exceeds-provider" for flag in inferred.batch_flags))

    def test_movie_year_collection_is_not_mistaken_for_episode_grammar(self):
        from kurina.application.discovery import build_discovery_manifest
        from kurina.application.media_identity import build_media_kind_inference, MediaKind
        from kurina.domain.inference import ResolutionAction
        root = Path(self.tmp.name) / "Films"
        root.mkdir()
        names = ["Akira 1988.mkv", "Spirited Away 2001.mkv", "Ponyo 2008.mkv", "Your Name 2016.mkv"]
        files = []
        for name in names:
            p = root / name; p.touch(); files.append(p)
        manifest = build_discovery_manifest(selected_root=root, files=files)
        self.assertIsNone(manifest.episode_grammar)
        result = build_media_kind_inference(files=files, selected_root=root, discovery_manifest=manifest)
        self.assertIs(result.kind, MediaKind.MOVIE)
        self.assertIs(result.resolution.action, ResolutionAction.ASK)

    def test_e01_is_explicit_absolute_and_outranks_title_number(self):
        from kurina.application.episode_identity import parse_explicit_absolute
        filename = "albator 84 E01 Multi VF VOSTFR V2.mkv"
        self.assertEqual(parse_explicit_absolute(filename, ["albator", "albator 84"], 22), 1)

    def test_e01_inside_season_folder_is_season_relative(self):
        from kurina.application.episode_identity import parse_explicit_season_episode
        filename = "Example Show E04 WEB V2.mkv"
        self.assertEqual(parse_explicit_season_episode(filename, 3), (3, 4))

    def test_runtime_reuses_discovery_manifest_for_media_and_episode_reasoning(self):
        from kurina.engine import runtime
        import inspect
        media_source = inspect.getsource(runtime.build_media_kind_inference_for_folder)
        episode_source = inspect.getsource(runtime.build_episode_identity_inference)
        self.assertIn("discovery_manifest_for_folder", media_source)
        self.assertIn("discovery_manifest=manifest", media_source)
        self.assertIn("discovery_manifest_for_folder", episode_source)
        self.assertIn("discovery_manifest=discovery_manifest", episode_source)

    def test_lone_e01_feature_name_does_not_force_series(self):
        from kurina.application.discovery import build_discovery_manifest
        from kurina.application.media_identity import build_media_kind_inference, MediaKind
        root = Path(self.tmp.name) / "Feature"
        root.mkdir(); path = root / "Feature E01.mkv"; path.touch()
        manifest = build_discovery_manifest(selected_root=root, files=[path])
        result = build_media_kind_inference(files=[path], selected_root=root, discovery_manifest=manifest)
        self.assertIs(result.kind, MediaKind.MOVIE)

    def test_changing_years_are_not_treated_as_episode_ordinals(self):
        from kurina.application.discovery import build_discovery_manifest
        root = Path(self.tmp.name) / "Film Cycle"
        root.mkdir()
        files = []
        for year in [1988, 1989, 1990, 1991]:
            path = root / f"Film Cycle {year}.mkv"
            path.touch(); files.append(path)
        manifest = build_discovery_manifest(selected_root=root, files=files)
        self.assertIsNone(manifest.episode_grammar)

    def test_runtime_albator_media_kind_does_not_prompt(self):
        from kurina.engine import runtime
        from kurina.application.media_identity import MediaKind
        from unittest import mock
        root = Path(self.tmp.name) / "Albator 84"
        self._albator_files(root)
        runtime._DISCOVERY_MANIFEST_CACHE.clear()
        with mock.patch.object(runtime, "detect_profile_for_folder", return_value=(None, 0.0, [])), \
             mock.patch("builtins.input", side_effect=AssertionError("media-kind prompt must not be needed")):
            kind = runtime.resolve_media_kind_for_folder(Path(self.tmp.name), root)
        self.assertIs(kind, MediaKind.SERIES)

    def test_discovery_layer_is_filesystem_only_and_has_no_terminal_or_binary_effects(self):
        import inspect
        import kurina.application.discovery as discovery
        source = inspect.getsource(discovery)
        self.assertNotIn("subprocess", source)
        self.assertNotIn("input(", source)
        self.assertNotIn("print(", source)

    def test_runtime_episode_planner_identifies_real_albator_e01(self):
        from kurina.application.discovery import build_discovery_manifest
        from kurina.application.episode_identity import build_episode_batch_inference
        from kurina.domain.media import EpisodePlan
        from kurina.engine import runtime
        root = Path(self.tmp.name) / "Albator 84"
        files = self._albator_files(root)
        manifest = build_discovery_manifest(selected_root=root, files=files)
        titles = self._albator_titles()
        profile = {
            "episode_detection": {"mode": "auto", "show_tokens": ["Albator 84", "Albator"], "max_absolute_episode": 22},
            "metadata": {"series_id": 79765},
            "titles": {"required": True},
        }
        inferred = build_episode_batch_inference(
            files=files, selected_root=root, profile=profile, titles=titles, discovery_manifest=manifest
        )
        plan = EpisodePlan(source=files[0])
        runtime.identify_episode(files[0], profile, titles, plan, episode_inference=inferred)
        self.assertEqual(plan.identity.absolute, 1)
        self.assertEqual((plan.identity.season, plan.identity.episode), (1, 1))
        self.assertEqual(plan.identity.title, "Episode 1")
        self.assertFalse(plan.reviews)

    def test_release_candidate_version_is_consistent(self):
        import kurina
        from kurina.engine import runtime
        self.assertEqual(kurina.__version__, "0.8.3-rc1")
        self.assertEqual(runtime.APP_VERSION, "0.8.3-rc1")


if __name__ == "__main__":
    unittest.main()
