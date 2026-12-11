"""Regression checks for the two MBTI piano-roll layouts (python -m unittest)."""
import io
import json
import runpy
import tempfile
import unittest
from pathlib import Path

import mido
import numpy as np

from mbti import encode_midi, list_tracks

EXAMPLE = Path(__file__).with_name("two-bar.mid")
# Highest pitch first. Each pair is one independent note in the reference motif.
ROWS = [
    [[6,9],[15,18],[54,57]], [[27,30]], [], [], [], [[84,87]], [], [[93,96]], [],
    [[0,3],[9,12],[12,15],[75,78],[90,93]], [[21,24],[33,36],[36,39]], [],
    [[48,51],[54,57],[57,60],[60,63],[63,66]], [[45,48]],
    [[42,45],[69,72],[75,78],[81,84]], [], [[0,6],[6,12],[15,21]],
    [[21,27],[33,39],[42,48]], [], [], [], [[69,75],[81,87],[90,96]],
    [], [], [[48,54],[54,60],[63,69]],
]


def midi_bytes(*tracks, ppq=96):
    song = mido.MidiFile(type=0 if len(tracks) == 1 else 1, ticks_per_beat=ppq)
    for messages in tracks:
        song.tracks.append(mido.MidiTrack(messages))
    output = io.BytesIO()
    song.save(file=output)
    return output.getvalue()


def note(kind, pitch, ticks, channel=0, velocity=64):
    return mido.Message(kind, note=pitch, time=ticks, channel=channel, velocity=velocity)


class EncodingTests(unittest.TestCase):
    def test_reference_motif_and_export(self):
        result = encode_midi(EXAMPLE, tonic="D", mode="time")
        self.assertEqual(result.intervals, ROWS)
        self.assertEqual((result.shape, result.note_count, result.top_midi),
                         ((2, 25, 96), 36, 84))
        expected = np.zeros((2, 25, 96), dtype=np.uint8)
        for i, notes in enumerate(ROWS):
            for start, end in notes:
                for step in range(start, end):
                    expected[int(step > start), i, step] = 1
        np.testing.assert_array_equal(result.motif, expected)
        self.assertEqual(result.motif.dtype, np.uint8)
        with tempfile.TemporaryDirectory() as tmp:
            export = Path(tmp, "motif.py")
            result.save(export)
            data = runpy.run_path(str(export))
            self.assertEqual(data["intervals"], ROWS)
            self.assertEqual(data["steps_per_quarter"], 12)
            np.testing.assert_array_equal(data["motif"], expected)

    def test_fixed_pitch_layouts_and_json(self):
        source = EXAMPLE.read_bytes()
        active = encode_midi(source, tonic="D")
        split = encode_midi(io.BytesIO(source), tonic="D", split=True)
        self.assertEqual(active.shape, (128, 384))
        self.assertEqual(split.shape, (2, 128, 384))
        for row, notes in enumerate(ROWS):
            self.assertEqual(np.flatnonzero(split.array[0, 84-row]).tolist(),
                             [start*4 for start, end in notes])
        np.testing.assert_array_equal(active.array, np.maximum(*split.array))
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "roll.json")
            for encoding in (split, active):
                encoding.save(path)
                np.testing.assert_array_equal(json.loads(path.read_text()), encoding.array)

    def test_tracks_channels_and_track_end(self):
        end = lambda ticks: mido.MetaMessage("end_of_track", time=ticks)
        data = midi_bytes(
            [end(1000)],
            [mido.MetaMessage("track_name", name="Lead"),
             note("note_on", 60, 0), note("note_off", 60, 96),
             note("note_on", 64, 0, 1), note("note_off", 64, 96, 1), end(200)],
            [note("note_on", 36, 0, 9), note("note_off", 36, 96, 9)])
        self.assertEqual([(t.track, t.channel, t.name) for t in list_tracks(data)],
                         [(2, 1, "Lead"), (2, 2, "Lead")])
        self.assertEqual(encode_midi(data, mode="time").shape, (2, 5, 144))
        self.assertEqual(encode_midi(data, mode="time", track=2, channel=1).shape, (2, 1, 96))
        self.assertEqual(encode_midi(data, track=2, channel=2).n_steps, 96)
        with self.assertRaises(ValueError):
            encode_midi(data, channel=10)

    def test_meter_change_rounding_and_short_notes(self):
        data = midi_bytes([mido.MetaMessage("time_signature", numerator=3, denominator=4),
                           note("note_on", 62, 12), note("note_off", 62, 1),
                           mido.MetaMessage("time_signature", numerator=2, denominator=4, time=275),
                           note("note_on", 64, 12), note("note_off", 64, 30),
                           mido.MetaMessage("end_of_track", time=180)])
        result = encode_midi(data, mode="time")
        self.assertEqual((result.intervals, result.n_steps), ([[[38, 41]], [], [[2, 3]]], 84))

    def test_overlaps_release_controls_and_missing_off(self):
        data = midi_bytes([note("note_on", 60, 0), note("note_on", 60, 8),
                           note("note_on", 60, 8, velocity=0),
                           mido.Message("control_change", control=123, value=0, time=8),
                           note("note_on", 62, 0), mido.MetaMessage("end_of_track", time=8)])
        result = encode_midi(data, mode="time")
        self.assertEqual(result.intervals, [[[3, 4]], [], [[0, 2], [1, 3]]])
        self.assertEqual(result.repaired_notes_in_file, 1)

    def test_tonic_spellings_and_pitch_bounds(self):
        for name in ("F#", "F♯", "Gb", "G♭"):
            self.assertEqual(encode_midi(EXAMPLE, tonic=name).shift, -6)
        self.assertEqual(encode_midi(EXAMPLE, tonic="b").shift, 1)
        with self.assertRaises(ValueError):
            encode_midi(midi_bytes([note("note_on", 0, 0), note("note_off", 0, 96)]), tonic="D")

    def test_invalid_inputs(self):
        for options in ({"mode":"x"}, {"tonic":"H"}, {"steps_per_quarter":0},
                        {"track":0}, {"channel":17}, {"mode":"time","split":True}):
            with self.subTest(options=options), self.assertRaises(ValueError):
                encode_midi(EXAMPLE, **options)
        with self.assertRaises(ValueError):
            encode_midi(b"MThd")
        with self.assertRaises(FileNotFoundError):
            encode_midi(EXAMPLE.with_suffix(".missing"))


if __name__ == "__main__":
    unittest.main()
