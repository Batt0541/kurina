from __future__ import annotations

import io
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch


class KurinaV0624AmbiguityInspectorTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old_home = os.environ.get("HOME")
        os.environ["HOME"] = self.tmp.name

    def tearDown(self):
        if self.old_home is None:
            os.environ.pop("HOME", None)
        else:
            os.environ["HOME"] = self.old_home
        self.tmp.cleanup()

    @staticmethod
    def _track(track_id: int = 1, name: str = "Japanese - Broadcast Audio [Fuji]"):
        from kurina.engine import runtime
        raw = {
            "id": track_id,
            "type": "audio",
            "codec": "FLAC",
            "properties": {
                "language": "jpn",
                "language_ietf": "ja",
                "track_name": name,
                "audio_channels": 2,
                "audio_sampling_frequency": 48000,
                "audio_bits_per_sample": 24,
                "uid": 987654321 + track_id,
                "default_track": False,
                "forced_track": False,
            },
        }
        return runtime.tracks_from_json({"tracks": [raw]})[0]

    def test_assessment_ambiguity_summary_contains_quality_identity(self):
        from kurina.engine import runtime
        t1 = self._track(1)
        t2 = self._track(5)
        plan = runtime.EpisodePlan(source=Path(self.tmp.name) / "episode.mkv")
        chosen = runtime.choose_unique_best([t1, t2], lambda _t: 0, "日本語 audio", plan)
        self.assertIsNone(chosen)
        message = plan.reviews[0]
        self.assertIn("FLAC", message)
        self.assertIn("2ch", message)
        self.assertIn("48 kHz", message)
        self.assertIn("24-bit", message)
        self.assertIn("UID", message)

    def test_deep_candidate_display_surfaces_alternate_title_and_quality(self):
        from kurina.engine import runtime
        track = self._track(5)
        plan = runtime.EpisodePlan(source=Path(self.tmp.name) / "DBZ 111.mkv")
        plan.source_json = {"tracks": [track.raw]}
        probe = {
            "index": 5,
            "codec_type": "audio",
            "codec_name": "flac",
            "profile": "24-bit",
            "channels": 2,
            "channel_layout": "stereo",
            "sample_rate": "48000",
            "bits_per_raw_sample": "24",
            "bit_rate": "1536000",
            "tags": {
                "title": "Japanese - Broadcast Audio [Selecta Vision]",
                "SOURCE": "Selecta Vision DVD",
            },
        }
        out = io.StringIO()
        with patch.object(runtime, "_ffprobe_stream_for_track", return_value=probe), redirect_stdout(out):
            runtime._print_candidate(track, 2, plan)
        text = out.getvalue()
        self.assertIn("Track 5", text)
        self.assertIn("2ch (stereo)", text)
        self.assertIn("48 kHz", text)
        self.assertIn("24-bit", text)
        self.assertIn("1.54 Mb/s", text)
        self.assertIn("alternate title: Japanese - Broadcast Audio [Selecta Vision]", text)
        self.assertIn("source: Selecta Vision DVD", text)
        self.assertIn("Track UID", text)

    def test_mkvmerge_only_candidate_display_still_has_useful_detail_without_ffprobe(self):
        from kurina.engine import runtime
        track = self._track(1)
        plan = runtime.EpisodePlan(source=Path(self.tmp.name) / "episode.mkv")
        plan.source_json = {"tracks": [track.raw]}
        out = io.StringIO()
        with patch.object(runtime, "_ffprobe_stream_for_track", return_value=None), redirect_stdout(out):
            runtime._print_candidate(track, 1, plan)
        text = out.getvalue()
        self.assertIn("FLAC", text)
        self.assertIn("2ch", text)
        self.assertIn("48 kHz", text)
        self.assertIn("24-bit", text)
        self.assertIn("Track UID", text)

    def test_bitrate_tag_is_used_when_ffprobe_has_no_direct_bitrate(self):
        from kurina.engine import runtime
        stream = {"tags": {"BPS-eng": "640000"}}
        self.assertEqual(runtime._ffprobe_bitrate(stream), "640 kb/s")


if __name__ == "__main__":
    unittest.main()
