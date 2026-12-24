"""Tonality 1.1 regression tests using the bundled example and pitch-class observations."""

import io
import json
import unittest
from dataclasses import replace
from pathlib import Path

from mbti import (
    Motif, analyze_tonality, confirm_tonality, normalize_tonality, read_midi,
)

EXAMPLE = Path(__file__).resolve().parents[1] / "two-bar.mid"


class TonalityTests(unittest.TestCase):
    def test_browser_reference_scores(self):
        result = analyze_tonality(EXAMPLE)
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["histogram"], [96, 48, 336, 0, 72, 264, 0, 24, 0, 168, 144, 0])
        self.assertEqual(len(result["keys"]), 24)
        self.assertEqual(result["keys"][0], dict(tonic=2, mode="minor", correlation=0.979002352))
        self.assertEqual(len(result["candidates"]), 96)
        self.assertEqual(result["candidates"][0], dict(
            tonic=5, mode="ionian", scale=[0, 2, 4, 5, 7, 9, 10], outside=[1], missing=[],
            coverage=0.95625, score=0.9508, distinguishing=[],
        ))
        self.assertEqual(json.loads(json.dumps(result, allow_nan=False)), result)
        self.assertEqual(analyze_tonality(read_midi(EXAMPLE)), result)
        self.assertEqual(analyze_tonality(io.BytesIO(EXAMPLE.read_bytes())), result)

    def test_held_notes_and_compatible_ties(self):
        score = read_midi(EXAMPLE)
        window = {"start": 16, "end": 110, "tracks": [(1, 1)]}
        result = analyze_tonality(score, scope=window)
        self.assertEqual(result["histogram"], [0, 0, 24, 0, 0, 46, 0, 0, 0, 0, 80, 0])
        self.assertEqual(result["keys"][0]["correlation"], 0.886371362)
        self.assertEqual(result["candidates"][0]["tonic"], 5)

        scope = {"end": score.ppq, "tracks": [1]}
        locked = analyze_tonality(score, tonic="B♭", scope=scope)
        self.assertEqual(locked, analyze_tonality(score, tonic="A#", scope=scope))
        self.assertEqual(locked["status"], "limited")
        self.assertEqual(len(locked["candidates"]), 8)
        expected = ["ionian", "lydian", "mixolydian", "harmonic_major"]
        self.assertEqual(locked["compatibleModes"], expected)
        self.assertEqual(locked["candidates"][0]["distinguishing"], [3, 7, 9])
        label = confirm_tonality(score, 10, scope=scope)
        self.assertEqual(label["modes"], expected)
        self.assertIsNone(label["mode"])
        self.assertEqual(label["scope"], scope)

    def test_track_order_and_note_order_in_split_midi(self):
        score = read_midi(EXAMPLE)
        observations = score.notes[1, 1]
        # Two simultaneous observations with different pitch classes.
        low, high = sorted([n for n in observations if n[1] == 0])[:2]
        self.assertNotEqual(low[0] % 12, high[0] % 12)
        split = replace(score, names={1: "Root", 2: "Top"}, notes={(1, 1): [low], (2, 1): [high]})
        motif = Motif(top=[high], root=[low])
        tracks = [{"name": "top", "notes": [high]}, {"name": "root", "notes": [low]}]
        expected = analyze_tonality({"tracks": tracks, "ppq": score.ppq})
        self.assertEqual(analyze_tonality(split), expected)
        self.assertEqual(analyze_tonality(motif), expected)
        row = {"top": [high], "root": [low], "start": 5.2, "end": 7.3}
        self.assertEqual(analyze_tonality(row), expected)
        self.assertEqual(analyze_tonality(row, scope={"tracks": ["Top"]})["present"], [high[0] % 12])

    def test_empty_flat_and_single_pitch(self):
        notes = [[0, 0, 1], [128, 0, 1], [1, 0, 1, 0], [2, 1, 1], [3, 0, float("nan")]]
        tracks = [{"notes": notes}, {"percussion": True, "notes": [[5, 0, 1]]},
                  {"isDrum": True, "notes": [[6, 0, 1]]}]
        single = analyze_tonality({"tracks": tracks})
        self.assertEqual((single["status"], single["present"], single["keys"]), ("limited", [0], []))
        self.assertEqual(single["candidates"], [])
        empty = analyze_tonality({"tracks": tracks}, tonic=5, scope={"start": 1, "end": 1})
        self.assertEqual((empty["status"], empty["compatibleModes"]), ("empty", []))
        flat = {"tracks": [{"notes": [[pc, 0, 1]]} for pc in range(12)]}
        result = analyze_tonality(flat)
        self.assertEqual((result["status"], result["keys"], result["candidates"]), ("flat", [], []))
        self.assertEqual(len(analyze_tonality(flat, tonic=0)["candidates"]), 8)

    def test_manual_choices_and_hash_binding(self):
        score = read_midi(EXAMPLE)
        self.assertNotIn(6, analyze_tonality(score)["present"])
        label = confirm_tonality(score, "F♯", ["ionian"])
        self.assertEqual(label, dict(status="confirmed", tonic=6, modes=["ionian"], mode="ionian",
                                     midiHash=score.midi_hash, stale=False))
        self.assertEqual(confirm_tonality(score, 6)["modes"], [])
        self.assertEqual(confirm_tonality(score, 10, [], scope={"end": 96})["modes"], [])
        old = dict(label)
        del old["modes"]
        self.assertEqual(normalize_tonality(old), label)
        self.assertTrue(normalize_tonality(old, midi_hash="changed")["stale"])
        self.assertNotIn("modes", old)
        self.assertFalse(old["stale"])
        pending = analyze_tonality(score)["candidates"][0]
        self.assertEqual(normalize_tonality(pending)["status"], "pending")
        self.assertEqual(normalize_tonality(dict(old, status="later"))["status"], "later")

    def test_saved_decision_in_browser_export(self):
        saved = dict(tonic=2, mode="aeolian", status="confirmed", midiHash="original")
        report = dict(schema="mbti-tonality/2", status="pending", tonic=0, modes=[], confirmed=saved)
        self.assertEqual(normalize_tonality(report)["modes"], ["aeolian"])
        self.assertTrue(normalize_tonality(report, midi_hash="edited")["stale"])
        old = dict(schema="mbti-tonality/1", tonic=2, mode="aeolian")
        migrated = normalize_tonality(old)
        self.assertEqual((migrated["modes"], migrated["status"]), (["aeolian"], "pending"))

    def test_invalid_input(self):
        for tonic in (-1, 12, True, "H", 1.5):
            with self.subTest(tonic=tonic), self.assertRaises(ValueError):
                analyze_tonality({"tracks": []}, tonic=tonic)
        for data in ({"ppq": 0}, {"ppq": float("inf")}, {"end": None}, {"start": "0"}):
            with self.subTest(data=data), self.assertRaises(ValueError):
                analyze_tonality(dict(data, tracks=[]))
        for label in ({"tonic": None, "mode": "dorian"}, {"tonic": 12}, {"tonic": True},
                      {"tonic": 1, "modes": ["dorian", "dorian"]}, {"tonic": 2, "mode": "unknown"},
                      {"tonic": 1, "mode": "dorian", "modes": []}, {"tonic": 1, "stale": 0}):
            with self.subTest(label=label), self.assertRaises(ValueError):
                normalize_tonality(label)
