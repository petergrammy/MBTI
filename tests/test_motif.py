"""Boundary and round-trip checks using the repository's two-bar MIDI."""

import io
import tempfile
import unittest
from dataclasses import replace
from hashlib import sha256
from pathlib import Path

import mido
import numpy as np

from mbti.midi import read_midi
from mbti.motif import Motif, encode_motif, select_motif, write_motif

EXAMPLE = Path(__file__).resolve().parents[1] / "two-bar.mid"


def padded_example(*metadata, extra_ticks=0):
    """Retain the original notes and extend the final rest to four bars."""
    midi = mido.MidiFile(EXAMPLE)
    track, = midi.tracks
    track[:0] = metadata
    track[-1].time += 16 * midi.ticks_per_beat + extra_ticks - sum(msg.time for msg in track)
    stream = io.BytesIO()
    midi.save(file=stream)
    return stream.getvalue()


class MotifTests(unittest.TestCase):
    def test_raw_score(self):
        data = padded_example(
            mido.MetaMessage("track_name", name="Lead"),
            mido.MetaMessage("set_tempo", tempo=600000),
            mido.Message("control_change", control=11, value=80),
        )
        stream = io.BytesIO(b"prefix" + data)
        stream.seek(6)
        score = read_midi(stream)
        self.assertEqual(score.midi_hash, sha256(data).hexdigest())
        self.assertEqual(score.ppq, 96)
        self.assertEqual(score.tempos, {0: 600000})
        self.assertEqual(score.meters, {0: (4, 4)})
        self.assertEqual(score.controls, {(1, 1): [(0, 11, 80)]})
        self.assertEqual(score.names, {1: "Lead"})
        self.assertEqual(score.ends, {1: 1536})
        self.assertEqual(score.repaired, 0)
        self.assertIn((70, 0, 48, 90), score.notes[1, 1])
        self.assertEqual(select_motif(score, tracks={"Top": "Lead"}).bpm, 100)

    def test_explicit_tracks(self):
        score = read_midi(padded_example())
        # Split the existing polyphony by channel without changing any notes.
        notes = score.notes.pop((1, 1))
        score.notes[1, 1] = [n for n in notes if n[0] <= 70]
        score.notes[1, 2] = [n for n in notes if n[0] > 70]
        for tracks in (None, {"top": 1}, {"top": (1, 1), "root": (1, 1)}, {"top": (1, 3)}):
            with self.subTest(tracks=tracks), self.assertRaises(ValueError):
                select_motif(score, tracks=tracks)
        motif = select_motif(score, tracks={"Top": (1, 2), "Root": (1, 1)})
        self.assertTrue(motif.has_root)
        self.assertIn((70, 0, 6, 90), motif.root)
        self.assertIn((77, 0, 3, 90), motif.top)
        encoding = encode_motif(motif)
        self.assertTrue(encoding.has_root)
        self.assertEqual(encoding.velocity[0, 70, 0], 90)
        self.assertEqual(encoding.velocity[1, 77, 0], 90)

    def test_span_and_carry(self):
        with self.assertRaisesRegex(ValueError, "four complete bars"):
            select_motif(EXAMPLE)
        score = read_midi(padded_example(extra_ticks=8))
        with self.assertRaises(ValueError):
            select_motif(score)
        motif = select_motif(score, span=(4, 1540))
        self.assertCountEqual(motif.carried_in, [("Top", 70), ("Top", 77)])
        self.assertIn((70, 0, 6, 90), motif.top)  # 44 ticks, rounded up from step 5.5.
        score.notes[1, 1] = [(70, 1535, 1544, 90)]
        motif = select_motif(score, span=(0, 1536))
        self.assertEqual(motif.carried_out, (("Top", 70),))
        self.assertEqual(motif.top, ((70, 191, 192, 90),))

    def test_meter_and_tempo_within_window(self):
        score = read_midi(padded_example(extra_ticks=8))
        score.tempos[1536] = 600000
        score.meters[1536] = (3, 4)
        self.assertEqual(select_motif(score, span=(0, 1536)).bpm, 120)
        with self.assertRaisesRegex(ValueError, "4/4"):
            select_motif(score, span=(8, 1544))
        score.meters.clear()
        score.meters[0] = (4, 4)
        with self.assertRaisesRegex(ValueError, "tempo"):
            select_motif(score, span=(8, 1544))
        score.tempos[0] = 0
        with self.assertRaisesRegex(ValueError, "tempo"):
            select_motif(score, span=(0, 1536))

    def test_original_roll_and_velocity(self):
        motif = select_motif(padded_example())
        self.assertEqual(len(motif.top), 36)
        self.assertFalse(motif.has_root)
        encoded = encode_motif(motif)
        self.assertEqual(encoded.roll.shape, (2, 2, 128, 192))
        self.assertEqual(encoded.velocity.shape, (2, 128, 192))
        self.assertEqual(encoded.roll.dtype, np.uint8)
        self.assertEqual(encoded.velocity.dtype, np.uint8)
        self.assertFalse(encoded.roll[0].any())
        self.assertFalse(encoded.roll[..., 96:].any())
        self.assertEqual(encoded.roll[1, 0].sum(), 36)
        self.assertEqual(encoded.velocity[1, 70, :7].tolist(), [90, 0, 0, 0, 0, 0, 90])
        self.assertEqual(encoded.roll[1, 1, 70, :7].tolist(), [0, 1, 1, 1, 1, 1, 0])

    def test_shift_requires_current_confirmation(self):
        motif = select_motif(padded_example())
        label = dict(status="confirmed", tonic=6, modes=["ionian"], midiHash=motif.midi_hash)
        for invalid in (None, {"tonic": 6}, dict(label, status="pending"),
                        dict(label, stale=True), dict(label, midiHash="another")):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                encode_motif(replace(motif, tonality=invalid), transpose_to_c=True)
        confirmed = replace(motif, tonality=label)
        with self.assertRaises(ValueError):
            encode_motif(replace(confirmed, midi_hash=None), transpose_to_c=True)
        shifted = encode_motif(confirmed, transpose_to_c=True)
        self.assertEqual((shifted.shift, shifted.tonic, shifted.modes), (-6, 6, ("ionian",)))
        self.assertEqual(shifted.velocity[1, 64, 0], 90)
        self.assertEqual(encode_motif(confirmed).velocity[1, 70, 0], 90)
        with self.assertRaisesRegex(ValueError, "outside MIDI"):
            encode_motif(Motif([(0, 0, 1, 1)], tonality=dict(status="confirmed", tonic=1)),
                         transpose_to_c=True)

    def test_invalid_events(self):
        for notes in ([], [(70, 0, 0, 90)], [(70, 0, 193, 90)], [(70, 0, 1, 0)],
                      [(70, 0, 6, 90), (70, 5, 12, 90)]):
            with self.subTest(notes=notes), self.assertRaises(ValueError):
                Motif(notes)

    def test_edit_requires_review_without_changing_the_previous_decision(self):
        original = select_motif(padded_example())
        label = dict(status="confirmed", tonic=2, modes=[], midiHash=original.midi_hash)
        reviewed = replace(original, tonality=label)
        revised = replace(reviewed, top=reviewed.top[1:])
        self.assertIsNone(revised.midi_hash)
        self.assertTrue(revised.tonality["stale"])
        self.assertNotIn("stale", label)
        with self.assertRaisesRegex(ValueError, "confirmed"):
            encode_motif(revised, transpose_to_c=True)

    def test_write_round_trip(self):
        motif = select_motif(padded_example(mido.MetaMessage("set_tempo", tempo=593777)))
        split = replace(motif, top=motif.top[1:], root=motif.top[:1])
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "export.mid")
            for source, top_only in ((motif, False), (split, False), (split, True)):
                write_motif(source, path, top_only=top_only)
                score = read_midi(path)
                self.assertEqual(set(score.ends.values()), {16 * score.ppq})
                self.assertEqual("Root" in score.names.values(), not top_only)
                restored = select_motif(score)
                self.assertEqual(restored.bpm, source.bpm)
                self.assertEqual(restored.top, source.top)
                self.assertEqual(restored.root, () if top_only else source.root)
