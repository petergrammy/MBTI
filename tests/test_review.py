"""Offline checks for OpenAI review using only observed events from two-bar.mid."""

import json
import sys
import unittest
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch

from mbti import select_motif
from mbti.audio import Segment, Transcription
from mbti.review import ReviewPlan, prepare_review
from tests.test_motif import padded_example


def decision(action="keep", window="A", **changes):
    return {"action": action, "window": window, "drop": [], "use": [], "flags": [], **changes}


class ReviewTests(unittest.TestCase):
    def setUp(self):
        events = select_motif(padded_example()).top
        fingerprint = sha256(b"private recording").hexdigest()
        first = Segment(0, 8, 120, rank=0.9, sha256=fingerprint)
        second = Segment(8, 16, 120, rank=0.8, sha256=fingerprint)
        self.a = Transcription(
            segment=first,
            candidates=(first, second),
            top=(events[1], events[4]),
            root=(events[0], events[2]),
            upper=(events[3],),
            root_source="bass",
            detector="short",
            quiet_to_loud=0.15,
            automatic=True,
        )
        self.b = replace(
            self.a,
            segment=second,
            candidates=(second,),
            top=(events[18], events[22]),
            root=(events[17], events[19]),
            upper=(events[20],),
            automatic=False,
        )
        self.plan = ReviewPlan((self.a, self.b))

    def test_plan_is_local_and_only_sends_anonymous_evidence(self):
        engine = Mock()
        engine.transcribe_segment.side_effect = [self.a, self.b]
        source = Path("private-folder/secret-title.mp3")
        with (
            patch.dict(sys.modules, {"openai": None}),
            patch("socket.create_connection") as connect,
        ):
            plan = prepare_review(source, engine=engine)
            request = plan.request(model="gpt-5-mini")
            connect.assert_not_called()
        self.assertEqual(engine.transcribe_segment.call_count, 2)
        self.assertEqual(request["model"], "gpt-5-mini")
        self.assertFalse(request["store"])
        schema = request["text"]["format"]
        self.assertEqual(schema["type"], "json_schema")
        self.assertTrue(schema["strict"])
        self.assertFalse(schema["schema"]["additionalProperties"])
        self.assertEqual(len(json.loads(request["input"])["windows"]), 2)
        for field in ("secret-title", "private-folder", self.a.segment.sha256, "input_audio"):
            self.assertNotIn(field, json.dumps(request))
        for event_id in ("AT1", "AR1", "AU1", "BT1", "BR1", "BU1"):
            self.assertIn(event_id, request["input"])

    def test_fixed_window_stays_fixed(self):
        engine = Mock()
        engine.transcribe_segment.return_value = self.b
        plan = prepare_review("source.wav", engine=engine, start=8, bpm=120)
        self.assertEqual(engine.transcribe_segment.call_count, 1)
        self.assertEqual(plan.apply(decision()).draft.segment, self.b.segment)
        with self.assertRaises(ValueError):
            plan.apply(decision(window="B"))

    def test_mixing_recordings_is_rejected(self):
        foreign = replace(self.b.segment, sha256=sha256(b"another file").hexdigest())
        other = replace(self.b, segment=foreign, candidates=(foreign,))
        with self.assertRaises(ValueError):
            ReviewPlan((self.a, other))

    def test_keep_and_edit_resolve_to_the_chosen_window(self):
        kept = self.plan.apply(decision(window="B")).draft
        self.assertEqual(kept.segment, self.b.segment)
        self.assertEqual((kept.top, kept.root), (self.b.top, self.b.root))
        verdict = decision("edit", "B", drop=["BT1", "BR2"], use=["BU1"])
        draft = self.plan.apply(verdict).draft
        self.assertEqual(draft.segment, self.b.segment)
        self.assertEqual(draft.top, self.b.upper + self.b.top[1:])
        self.assertEqual(draft.root, self.b.root[:1])
        self.assertTrue(draft.as_dict()["needs_review"])

    def test_invalid_edits_cannot_inject_notes_or_cross_windows(self):
        for changes in (
            {"drop": ["BT1"]},
            {"use": ["BU1"]},
            {"use": ["AT1"]},
            {"use": ["AR1"]},
            {"drop": ["AU1"]},
            {"drop": ["AR99"]},
            {"use": ["AU0"]},
            {"use": ["AU1", "AU1"]},
            {"drop": ["AT1", "AT1"]},
            {"drop": ["AT1", "AT2"]},
            {"drop": "AT1"},
            {"use": [list(self.b.top[0])]},
            {"use": ["AU1"], "notes": list(self.b.top)},
            {},
        ):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.plan.apply(decision("edit", **changes))
        missing = decision()
        del missing["flags"]
        for response in (
            missing,
            decision(window="C"),
            decision("unknown"),
            decision(drop=["AT1"]),
            decision("abstain", use=["AU1"]),
            decision(flags="ok"),
        ):
            with self.subTest(response=response), self.assertRaises(ValueError):
                self.plan.apply(response)

    def test_overlapping_same_pitch_rejected(self):
        # Both detectors can report the very same attack.
        overlap = replace(self.a, upper=self.a.top[:1])
        with self.assertRaises(ValueError):
            ReviewPlan((overlap,)).apply(decision("edit", use=["AU1"]))

    def test_abstain_on_empty_top_writes_no_midi(self):
        silent = replace(self.a, top=(), upper=(), root=(), root_source="empty")
        plan = ReviewPlan((silent,))
        with self.assertRaises(ValueError):
            plan.apply(decision())
        result = plan.apply(decision("abstain"))
        self.assertIsNone(result.draft)
        with TemporaryDirectory() as folder:
            output = Path(folder) / "review"
            result.save(output)
            self.assertTrue((output / "baseline.json").is_file())
            self.assertTrue((output / "review.json").is_file())
            self.assertFalse((output / "draft.json").exists())
            self.assertFalse(list(output.glob("*.mid")))

    def test_saved_pair_preserves_original_and_never_overwrites(self):
        result = self.plan.apply(decision("edit", "B", drop=["BT1"], use=["BU1"]))
        with TemporaryDirectory() as folder:
            output = Path(folder) / "review"
            result.save(output)
            for stem, expected in (("baseline", self.a), ("draft", result.draft)):
                motif = select_motif(output / f"{stem}.mid")
                self.assertEqual((motif.top, motif.root), (expected.top, expected.root))
                row = json.loads((output / f"{stem}.json").read_text(encoding="utf-8"))
                self.assertEqual(row["start"], expected.segment.start)
                self.assertTrue(row["needs_review"])
            report = output / "review.json"
            self.assertTrue(json.loads(report.read_text(encoding="utf-8")))
            saved = report.read_bytes()
            with self.assertRaises((FileExistsError, ValueError)):
                self.plan.apply(decision()).save(output)
            self.assertEqual(report.read_bytes(), saved)

    def test_submit_validates_response_before_applying_it(self):
        client = Mock()
        create = client.responses.create
        create.return_value = SimpleNamespace(
            status="completed", output_text=json.dumps(decision(window="B"))
        )
        result = self.plan.submit(client=client, model="gpt-5-mini")
        create.assert_called_once_with(**self.plan.request(model="gpt-5-mini"))
        self.assertEqual(result.draft.top, self.b.top)
        for status, text in (
            ("incomplete", json.dumps(decision())),
            ("completed", ""),
            ("completed", "invalid JSON"),
            ("completed", json.dumps(decision("edit", use=["BU1"]))),
        ):
            create.return_value = SimpleNamespace(status=status, output_text=text)
            with self.subTest(status=status, text=text), self.assertRaises(ValueError):
                self.plan.submit(client=client, model="gpt-5-mini")
