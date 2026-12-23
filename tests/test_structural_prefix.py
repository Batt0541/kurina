"""Episode filenames and managed-output verification share one projection."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from kurina.application.presentation import episode_presentation
from kurina.domain.media import EpisodeIdentity, EpisodePlan
from kurina.engine import runtime as r


class StructuralPrefixTests(TestCase):
    def check_naming(self, season, episode, label, prefix, separator, suffix):
        raw = prefix + separator + suffix
        profile = {"profile_name": "Saint Seiya", "output": {}, "episode_detection": {}, "titles": {},
                   "audio": {}, "subtitles": {}}
        identity = EpisodeIdentity(season=season, episode=episode, title=raw)
        stem = f"Saint Seiya s{season:02}e{episode:02} - "
        with TemporaryDirectory() as temp:
            root = Path(temp)
            cache = root / "titles.json"
            cache.write_text(json.dumps({
                "season_names": {"official": {str(season): label}},
                "orders": {"official": [dict(id=101, seasonNumber=season, number=episode, name=raw)]},
            }))
            original = cache.read_bytes()
            titles = r.title_db_from_tvdb_cache(cache)
            with patch.object(r, "metadata_cache_path", return_value=cache), \
                    patch.object(r, "load_user_settings", return_value={}), \
                    patch.object(r, "recovery_processing_report_records", return_value=[]):
                output = r.render_output_path(root, profile, identity)
                self.assertEqual(output.parent.name, f"Season {season} - {label}")
                self.assertEqual(output.name, stem + suffix + ".mkv")
                self.assertEqual(r.canonical_episode_filename(profile, identity), output.name)
                output.parent.mkdir()
                old = output.with_name(stem + prefix + " - " + suffix + ".mkv")
                for path, status in [(old, "NEEDS_NORMALISATION"), (output, "COMPLIANT")]:
                    path.touch()
                    plan = EpisodePlan(source=path, identity=identity, output=output)
                    problems = r._assessment_structure_problems(plan, profile)
                    self.assertEqual(r._row_normalisation_status({"normalisation": problems}), status)
                    repairs, blockers = r.managed_output_naming_audit(root, root, profile, titles, {})
                    self.assertFalse(blockers)
                    self.assertEqual([item["destination"] for item in repairs],
                                     [output] if path == old else [])
                    path.unlink()
                self.assertEqual(cache.read_bytes(), original)
                self.assertEqual(titles.by_season_episode[season, episode], raw)
                self.assertEqual(identity.title, raw)

    def test_omega_first_part(self):
        self.check_naming(9, 1, "Omega - Part 1", "Omega", ": ",
                          "Seiya Saves My Life! Legendary Saint Fighter's Resurrection!")

    def test_omega_second_part(self):
        self.check_naming(10, 1, "Omega - Part 2", "Omega", " - ", "A New Cloth! Fly, New Pegasus!")

    def test_lost_canvas(self):
        self.check_naming(7, 1, "The Lost Canvas - Part 1", "The Lost Canvas", " - ", "Promise")

    def test_hades(self):
        label = "Hades Chapter - Sanctuary"
        self.check_naming(4, 2, label, label, " - ", "Lamentation Triad")

    def test_lexical_overlap(self):
        for season, raw in [("Omega", "The Omega Man"), ("Omega - Part 1", "Omega Returns: Finale"),
                            ("Omega - Part 1", "The Omega Man"), ("Omega - Part 1", "Omega-Man"),
                            ("Omega - Part 1", "Omega! - Victory"), ("Omega - Part 1", "Omega"),
                            ("Winter - Summer", "Winter: Arrival"), ("New Age - Part 2", "Age: Arrival"),
                            ("Omega - Part 1", "Omega - Part 1"), ("Omega", "Omega: Arrival")]:
            with self.subTest(raw=raw):
                self.assertEqual(episode_presentation(season, raw).presentation_title, raw)

    def test_no_meaningful_remainder(self):
        for raw in ("Arc: ", "Arc - ...", "Arc - Part 2: ...", "Arc: ?!", "Arc: -"):
            self.assertEqual(episode_presentation("Arc - Part 2", raw).presentation_title, raw.strip())

    def test_full_label_precedes_scope(self):
        result = episode_presentation("New World - Part 2", "New World - Part 2: Arrival")
        self.assertEqual(result.removed_prefix, "New World - Part 2")
        self.assertEqual(result.presentation_title, "Arrival")

    def test_generic_numbered_scope(self):
        result = episode_presentation("New World – Part 3", "NEW WORLD: Arrival: The Journey")
        self.assertEqual(result.removed_prefix, "NEW WORLD")
        self.assertEqual(result.presentation_title, "Arrival: The Journey")
        self.assertEqual(result.filename_title, "Arrival - The Journey")

    def test_generic_folder_retains_scope(self):
        with TemporaryDirectory() as temp, patch.object(r, "load_user_settings", return_value={}), \
                patch.object(r, "season_name_for_output", return_value="Omega - Part 1"):
            root = Path(temp)
            (root / "Season 09").mkdir()
            identity = EpisodeIdentity(season=9, episode=1, title="Omega: Arrival")
            output = r.render_output_path(root, {"profile_name": "Example", "output": {}}, identity)
            self.assertEqual(output, root / "Season 09" / "Example s09e01 - Omega - Arrival.mkv")
