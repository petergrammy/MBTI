"""Exercise the audio API offline. Event fixtures come from two-bar.mid."""

import io
import json
import os
import sys
import tempfile
import unittest
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, call, patch

import mido

from mbti import audio, read_midi, select_motif
from mbti.audio import AudioEngine, AudioUnavailable, Segment, _weights
from tests.test_motif import padded_example


class SegmentTests(unittest.TestCase):
    def test_fixed_times_and_tempo(self):
        expected = Segment(1.25, 9.25, 120)
        self.assertEqual(Segment.fixed(1.25, end=9.25), expected)
        self.assertEqual(Segment.fixed(1.25, bpm=120), expected)
        self.assertEqual(Segment.fixed(0, end=8, bpm=120).start, 0)
        for start, end, bpm in [
            (-1, 7, 120), (False, 8, 120), (0, None, None), (0, 0, None),
            (2, 1, 120), (0, 8, 100), (0, None, True), (0, None, -120),
            (0, float("inf"), 120), (0, 8, float("nan")),
        ]:
            with self.subTest(start=start, end=end, bpm=bpm), self.assertRaises(ValueError):
                Segment.fixed(start, end=end, bpm=bpm)

    def test_limits(self):
        for value in (True, 1.5, -1):
            with self.subTest(value=value), self.assertRaises(ValueError):
                AudioEngine(cache_size=value)
        for value in (True, 1.5, -1, 0):
            with self.subTest(value=value), self.assertRaises(ValueError):
                audio.find_segments("unused", limit=value)


class AudioTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name).resolve()
        self.source = self.base / "recording.wav"
        self.source.write_bytes(b"recording identity")

        # Use the real file checks, substituting only the expected model digests.
        checksums = {}
        for name in _weights.CHECKSUMS:
            path = self.base / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(name.encode())
            checksums[name] = sha256(name.encode()).hexdigest()
        self.patch_dict(_weights.CHECKSUMS, checksums)
        self.engine = AudioEngine(self.base)

        notes = select_motif(padded_example()).top
        self.root, self.top = notes[:1], notes[1:]
        self.info = Mock(return_value=SimpleNamespace(channels=2, frames=24000, samplerate=1000))
        self.threads = Mock()
        self.models = Mock()
        self.scan = Mock(return_value=[
            dict(start=0, end=8, bpm=120, score=0.9),
            dict(start=8, end=16, bpm=120, score=0.8),
            dict(start=16, end=24, bpm=120, score=0.7),
        ])
        self.separate = Mock()
        self.bass = Mock(return_value=dict(root=self.root, root_source="bass"))
        self.rank = Mock(return_value=1.0)
        self.lead = Mock(return_value=dict(top=self.top, detector="test", quiet_to_loud=0.4))
        self.patch_dict(sys.modules, {
            "soundfile": SimpleNamespace(info=self.info),
            "torch": SimpleNamespace(get_num_threads=lambda: 2, set_num_threads=self.threads),
            "mbti.audio._scan": SimpleNamespace(find=self.scan),
            "mbti.audio._models": SimpleNamespace(Models=self.models),
            "mbti.audio._bass": SimpleNamespace(
                separate_window=self.separate, infer_root=self.bass, rank_candidate=self.rank),
            "mbti.audio._lead": SimpleNamespace(infer=self.lead),
        })

    def patch_dict(self, target, values):
        change = patch.dict(target, values)
        change.start()
        self.addCleanup(change.stop)

    def test_optional_dependencies(self):
        with patch.object(_weights, "find_spec", side_effect=lambda n: None if n == "torch" else True):
            with self.assertRaisesRegex(AudioUnavailable, "torch"):
                audio.check_installation(self.base)
        for missing in ("torch", "soundfile"):
            with self.subTest(missing=missing), patch.dict(sys.modules, {missing: None}):
                with self.assertRaises(AudioUnavailable):
                    self.engine.find_segments(self.source)
        self.scan.assert_not_called()

    def test_missing_or_replaced_weights(self):
        with patch.dict(os.environ, MBTI_MODEL_DIR=str(self.base)), patch.object(_weights, "find_spec"):
            audio.check_installation()
            with self.assertRaisesRegex(AudioUnavailable, "Missing model"):
                audio.check_installation(self.base / "missing")
        self.engine.find_segments(self.source)
        beat = self.base / _weights.BEAT
        beat.write_bytes(b"wrong checkpoint")
        with self.assertRaisesRegex(AudioUnavailable, "checksum"):
            self.engine.find_segments(self.source)
        with patch("urllib.request.urlopen") as fetch, self.assertRaises(AudioUnavailable):
            _weights.install_models(self.base)
        fetch.assert_not_called()
        self.assertEqual(beat.read_bytes(), b"wrong checkpoint")
        self.scan.assert_called_once()

    def test_selection_validation(self):
        part, = audio.find_segments(self.source, limit=1, model_dir=self.base)
        self.assertEqual(part.sha256, sha256(self.source.read_bytes()).hexdigest())
        for options in [dict(segment=part, start=0), dict(start=17, bpm=120),
                        dict(reference_root=self.root), dict(end=8)]:
            with self.subTest(options=options), self.assertRaises(ValueError):
                self.engine.transcribe_segment(self.source, **options)
        self.source.write_bytes(b"different recording")
        with self.assertRaisesRegex(ValueError, "different recording"):
            self.engine.transcribe_segment(self.source, part)
        self.info.return_value.channels = 3
        with self.assertRaises(ValueError):
            self.engine.find_segments(self.source)
        self.info.side_effect = RuntimeError("invalid format")
        with self.assertRaisesRegex(ValueError, "decode"):
            self.engine.find_segments(self.source)
        self.models.assert_not_called()

    def test_automatic_selection_keeps_the_winning_window_together(self):
        self.separate.side_effect = ["first stems", "second stems"]
        self.bass.side_effect = [
            dict(root=[], upper=self.root),
            dict(root=self.root, root_source="bass", upper=self.top),
        ]
        self.rank.side_effect = [0.6, 0.7]
        result = self.engine.transcribe_segment(self.source)
        self.assertEqual([s.start for s in result.candidates], [8, 0, 16])
        self.assertEqual([s.rank for s in result.candidates], [0.7, 0.6, None])
        self.assertEqual(result.segment, result.candidates[0])
        self.assertEqual(result.root, self.root)
        self.assertEqual(result.upper, self.top)
        self.lead.assert_called_once_with(self.source, 8, 16, 120, self.models.return_value,
                                          separation="second stems")
        row = result.as_dict()
        self.assertEqual(row["audio"]["algorithm"], audio.ALGORITHM)
        self.assertEqual(row["audio"]["selection"], "automatic")
        self.assertTrue(row["needs_review"])
        self.assertNotIn(str(self.base), json.dumps(row, allow_nan=False))

    def test_upper_evidence_preserves_frozen_exports(self):
        baseline = self.engine.transcribe_segment(self.source, start=0, bpm=120)
        self.assertEqual(baseline.upper, ())
        self.engine.clear_cache()
        # A different observed draft must never be exported in place of Top.
        self.bass.return_value["upper"] = [list(n) for n in self.root]
        draft = self.engine.transcribe_segment(self.source, start=0, bpm=120)
        self.bass.return_value["upper"][0].clear()
        self.assertEqual(draft.upper, self.root)
        self.assertEqual(draft.as_dict(), baseline.as_dict())
        original, revised = io.BytesIO(), io.BytesIO()
        baseline.write_midi(original)
        draft.write_midi(revised)
        self.assertEqual(original.getvalue(), revised.getvalue())

    def test_invalid_optional_evidence_does_not_block_decoding(self):
        note = self.top[0]
        malformed = [None, note[:3], (*note[:3], 0), (note[0], -1, note[2], note[3])]
        self.bass.return_value["upper"] = [note, *malformed, note, *self.top[1:]]
        result = self.engine.transcribe_segment(self.source, start=0, bpm=120)
        self.assertEqual(result.upper, self.top)
        self.bass.return_value["upper"] = None
        other = self.engine.transcribe_segment(self.source, start=8, bpm=120)
        self.assertEqual(other.upper, ())

    def test_equal_ranks_keep_scan_order(self):
        result = self.engine.transcribe_segment(self.source)
        self.assertEqual(result.segment.start, 0)
        self.assertEqual(self.rank.call_count, 2)
        self.lead.assert_called_once()

    def test_single_candidate_and_explicit_reuse(self):
        self.scan.return_value = self.scan.return_value[:1]
        part, = self.engine.find_segments(self.source)
        automatic = self.engine.transcribe_segment(self.source)
        self.assertEqual(automatic.candidates, (automatic.segment,))
        fixed = self.engine.transcribe_segment(self.source, part)
        self.assertEqual(fixed.segment, part)
        self.assertFalse(fixed.automatic)
        self.rank.assert_called_once()
        self.scan.assert_called_once()

    def test_no_segment_restores_thread_count(self):
        self.scan.return_value = []
        with self.assertRaises(audio.NoSegmentError):
            self.engine.transcribe_segment(self.source)
        self.assertEqual(self.threads.call_args_list, [call(4), call(2)])
        self.models.assert_not_called()

    def test_fixed_reference_skips_beat_tracking_and_root_estimation(self):
        (self.base / _weights.BEAT).rename(self.base / "unused")
        result = self.engine.transcribe_segment(self.source, start=0, end=8,
                                                reference_root=self.root)
        self.assertFalse(result.automatic)
        self.assertEqual((result.root, result.root_source), (self.root, "reference"))
        self.assertEqual(result.upper, ())
        self.scan.assert_not_called()
        self.bass.assert_not_called()
        self.rank.assert_not_called()
        other = self.engine.transcribe_segment(self.source, start=0, end=8)
        self.assertEqual(other.root_source, "bass")
        self.bass.assert_called_once()

    def test_cached_results_are_bound_to_content_and_verified_models(self):
        first = self.engine.transcribe_segment(self.source)
        self.assertIs(first, self.engine.transcribe_segment(self.source))
        self.source.write_bytes(b"replacement")
        second = self.engine.transcribe_segment(self.source)
        self.assertNotEqual(first.segment.sha256, second.segment.sha256)
        self.assertEqual(self.scan.call_count, 2)
        self.models.assert_called_once()
        self.engine.clear_cache()
        self.engine.transcribe_segment(self.source)
        self.assertEqual(self.models.call_count, 2)
        (self.base / _weights.PITCH).write_bytes(b"invalid")
        with self.assertRaisesRegex(AudioUnavailable, "checksum"):
            self.engine.transcribe_segment(self.source)

    def test_disabled_cache_and_scan_limit(self):
        self.engine.find_segments(self.source, limit=1)
        self.assertEqual(len(self.engine.find_segments(self.source)), 3)
        self.scan.assert_called_once()
        engine = AudioEngine(self.base, cache_size=0)
        for _ in range(2):
            engine.find_segments(self.source)
        self.assertEqual(self.scan.call_count, 3)

    def test_bounded_cache_evicts_least_recently_used_window(self):
        engine = AudioEngine(self.base, cache_size=2)
        for start in (0, 8, 0, 16, 0, 8):
            engine.transcribe_segment(self.source, start=start, bpm=120)
        self.assertEqual([c.args[1] for c in self.lead.call_args_list], [0, 8, 16, 8])

    def test_recording_changed_while_scanning(self):
        def replace_file(path, beat_path):
            path.write_bytes(b"changed during scan")
            return self.scan.return_value

        original = self.source.read_bytes()
        self.scan.side_effect = replace_file
        with self.assertRaisesRegex(ValueError, "changed"):
            self.engine.find_segments(self.source)
        self.source.write_bytes(original)
        self.scan.side_effect = None
        self.engine.find_segments(self.source)
        self.assertEqual(self.scan.call_count, 2)

    def test_recording_changed_while_decoding(self):
        def replace_file(stage):
            if stage == "lead":
                self.source.write_bytes(b"changed during decoding")

        with self.assertRaisesRegex(ValueError, "changed"):
            self.engine.transcribe_segment(self.source, progress=replace_file)

    def test_empty_parts_stay_empty(self):
        self.bass.return_value = dict(root=[], upper=self.top)
        self.lead.return_value = dict(top=[], detector="empty", quiet_to_loud=None)
        result = self.engine.transcribe_segment(self.source, start=0, bpm=120)
        self.assertEqual((result.root, result.top, result.root_source), ((), (), "empty"))
        self.assertEqual(result.upper, self.top)
        self.assertIsNone(result.motif)
        self.assertEqual(result.as_dict()["audio"]["status"], "empty_top")
        output = io.BytesIO()
        with self.assertRaisesRegex(ValueError, "Top"):
            result.write_midi(output)
        self.assertEqual(output.getvalue(), b"")

    def test_midi_round_trip_and_source_marker(self):
        with self.assertRaises(ValueError):
            audio.audio_to_midi(self.source, self.source)
        self.assertEqual(self.source.read_bytes(), b"recording identity")
        for top_only in (False, True):
            stream = io.BytesIO()
            audio.audio_to_midi(self.source, stream, model_dir=self.base, top_only=top_only,
                                start=1.25, bpm=120)
            score = read_midi(stream.getvalue())
            self.assertEqual(set(score.ends.values()), {score.ppq * 16})
            motif = select_motif(score)
            self.assertEqual((motif.top, motif.bpm), (self.top, 120))
            self.assertEqual(motif.root, () if top_only else self.root)
            stream.seek(0)
            track = mido.MidiFile(file=stream).tracks[0]
            self.assertEqual([m.text for m in track if m.type == "marker"],
                             ["Source 1.2500s - 9.2500s"])
