"""Grid alignment on isolated boundary events and the bundled MIDI fixture."""

import unittest
from dataclasses import asdict, replace

from mbti import (
    Motif, NoteChange, QuantizationConflict, QuantizationPreview, encode_motif,
    preview_quantization, quantize_motif, select_motif,
)
from tests.test_motif import padded_example


class QuantizationTests(unittest.TestCase):
    def test_preview_ties_and_layer_selection(self):
        source = Motif(top=[(70, 2, 10, 90)], root=[(70, 1, 11, 80)])
        preview = preview_quantization(source, unit=4, selection="Top")
        self.assertIsInstance(preview, QuantizationPreview)
        self.assertIsNone(preview.blocked)
        self.assertEqual((preview.total, preview.max_shift), (1, 2))
        # Both edges are equidistant from two lines. The editor takes the first.
        self.assertEqual(preview.changes, (
            NoteChange("top", 0, (70, 2, 10, 90), (70, 0, 8, 90)),
        ))
        self.assertEqual(preview.apply(), quantize_motif(source, unit=4, selection="top"))
        self.assertEqual(preview.apply().root, source.root)
        self.assertEqual(quantize_motif(source, unit=4, selection="Root").top, source.top)
        both = quantize_motif(source, unit=4)
        self.assertEqual(both.top, preview.apply().top)
        self.assertEqual(both.root, ((70, 0, 12, 80),))
        self.assertEqual(both, quantize_motif(source, unit=4, selection="both"))
        self.assertEqual(source.top, ((70, 2, 10, 90),))
        self.assertEqual(source.root, ((70, 1, 11, 80),))

    def test_joint_placement_keeps_a_short_note_in_a_monophonic_part(self):
        # The first note must give up its already aligned endpoint to fit all three.
        source = Motif([(70, 0, 8, 90), (77, 8, 9, 91), (70, 9, 12, 92)])
        preview = preview_quantization(source, unit=4)
        self.assertEqual(preview.apply().top, (
            (70, 0, 4, 90), (77, 4, 8, 91), (70, 8, 12, 92),
        ))
        self.assertEqual(preview.max_shift, 4)
        self.assertFalse(preview.overlap)

    def test_start_keeps_lengths_and_warns_on_new_overlap(self):
        source = Motif([(77, 0, 1, 90), (70, 1, 2, 91)])
        preview = preview_quantization(source, unit=3, edges="start")
        self.assertEqual(preview.overlap, ("top",))
        self.assertEqual(preview.changes[0].index, 1)
        # The edit changes the order. Indices in the preview refer to the input.
        self.assertEqual(preview.apply().top, ((70, 0, 1, 91), (77, 0, 1, 90)))
        repeated = Motif([(70, 0, 1, 90), (70, 1, 2, 91)])
        result = quantize_motif(repeated, unit=3, edges="start")
        self.assertEqual(result.top, ((70, 0, 1, 90), (70, 3, 4, 91)))

    def test_subset_can_span_both_parts_and_leave_polyphony_intact(self):
        source = Motif([(70, 1, 5, 90), (77, 1, 8, 70)], root=[(70, 1, 5, 80)])
        selection = {"Root": {0}, "Top": [1]}
        preview = preview_quantization(source, unit=3, selection=selection)
        self.assertEqual(preview.total, 2)
        self.assertEqual([(c.layer, c.index) for c in preview.changes], [("top", 1), ("root", 0)])
        self.assertFalse(preview.overlap)
        aligned = preview.apply()
        self.assertEqual(aligned.top, ((77, 0, 9, 70), source.top[0]))
        self.assertEqual(aligned.root, ((70, 0, 6, 80),))

    def test_second_part_conflict_blocks_the_entire_preview(self):
        source = Motif([(70, 1, 5, 90)], root=[(70, 0, 1, 80), (70, 1, 2, 81)])
        selection = {"top": [0], "root": [0]}
        preview = preview_quantization(source, unit=3, selection=selection)
        self.assertEqual(preview.total, 2)
        self.assertEqual((preview.changes, preview.max_shift, preview.overlap), ((), 0, ()))
        conflict = preview.blocked
        self.assertIsInstance(conflict, QuantizationConflict)
        self.assertEqual((conflict.layer, conflict.index, conflict.note), ("root", 1, source.root[1]))
        self.assertEqual(asdict(preview)["blocked"], dict(layer="root", index=1, note=source.root[1]))
        with self.assertRaises(QuantizationConflict):
            preview.apply()
        self.assertIsNone(conflict.__traceback__)
        with self.assertRaisesRegex(QuantizationConflict, "step 1"):
            quantize_motif(source, unit=3, selection=selection)
        self.assertEqual(source.top, ((70, 1, 5, 90),))
        self.assertEqual(source.root, ((70, 0, 1, 80), (70, 1, 2, 81)))

    def test_end_of_window_and_empty_selections(self):
        source = Motif([(127, 191, 192, 1)])
        self.assertEqual(quantize_motif(source, unit=12).top, ((127, 180, 192, 1),))
        aligned = quantize_motif(source, unit=12, edges="start")
        self.assertEqual(aligned.top, ((127, 180, 181, 1),))
        for selection in ("root", {"top": []}, {}):
            with self.subTest(selection=selection):
                preview = preview_quantization(source, unit=12, selection=selection)
                self.assertEqual(preview.total, 0)
                self.assertEqual(preview.apply(), source)

    def test_only_edits_invalidate_a_confirmed_tonic(self):
        source = select_motif(padded_example())
        label = dict(status="confirmed", tonic=2, modes=["ionian"], midiHash=source.midi_hash)
        source = replace(source, tonality=label)
        self.assertEqual(quantize_motif(source, unit=1), source)
        edited = quantize_motif(source, unit=4)
        self.assertIsNone(edited.midi_hash)
        self.assertTrue(edited.tonality["stale"])
        self.assertEqual(edited.bpm, source.bpm)
        self.assertNotIn("stale", label)
        self.assertIsNot(edited.tonality["modes"], label["modes"])
        with self.assertRaisesRegex(ValueError, "confirmed"):
            encode_motif(edited, transpose_to_c=True)
        self.assertEqual(encode_motif(source, transpose_to_c=True).tonic, 2)

    def test_editor_reference_on_bundled_example(self):
        source = select_motif(padded_example())
        # Changed counts from quantizeTrack on the bundled example, all notes
        # and even indices only, for both-edge and onset-only alignment.
        expected = {1: (0, 0, 0, 0), 3: (0, 0, 0, 0),
                    4: (36, 18, 28, 15), 6: (30, 15, 21, 13)}
        subset = {"top": range(0, len(source.top), 2)}
        scopes = (("both", None), ("both", subset), ("start", None), ("start", subset))
        for unit, counts in expected.items():
            for (edges, selection), count in zip(scopes, counts):
                with self.subTest(unit=unit, edges=edges, selection=selection):
                    preview = preview_quantization(source, unit=unit, edges=edges,
                                                   selection=selection)
                    self.assertIsNone(preview.blocked)
                    self.assertEqual(len(preview.changes), count)
                    self.assertLessEqual(preview.max_shift, unit)
                    for change in preview.changes:
                        pitch, start, end, velocity = change.after
                        self.assertEqual((pitch, velocity), (change.before[0], change.before[3]))
                        self.assertEqual(start % unit, 0)
                        if edges == "both":
                            self.assertEqual(end % unit, 0)
                        else:
                            self.assertEqual(end - start, change.before[2] - change.before[1])
                        if selection:
                            self.assertIn(change.index, selection["top"])
                    result = preview.apply()
                    self.assertEqual(len(result.top), len(source.top))
                    if selection is None:
                        self.assertEqual(quantize_motif(result, unit=unit, edges=edges), result)
        for (edges, selection), index in zip(scopes, (6, 6, 25, 5)):
            preview = preview_quantization(source, unit=12, edges=edges, selection=selection)
            self.assertEqual(preview.blocked.index, index)

    def test_invalid_settings(self):
        source = Motif([(70, 1, 5, 90)])
        for unit in (0, 2, True, 3.0, "3"):
            with self.subTest(unit=unit), self.assertRaises(ValueError):
                quantize_motif(source, unit=unit)
        for selection in ("other", [0], {"root": [0]}, {"top": [1]}, {"top": [-1]},
                          {"top": [False]}, {"top": 0}, {"Top": [0], "top": []}):
            with self.subTest(selection=selection), self.assertRaises(ValueError):
                preview_quantization(source, unit=3, selection=selection)
        with self.assertRaises(ValueError):
            quantize_motif(source, unit=3, edges="end")
        with self.assertRaises(TypeError):
            quantize_motif(source.top, unit=3)
