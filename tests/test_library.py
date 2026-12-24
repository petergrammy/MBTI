"""Small independent library tests. The only event is a one-cell test impulse."""

import json
import tempfile
import unittest
from hashlib import sha256
from pathlib import Path
from zipfile import ZipFile

import numpy as np

from mbti import Motif, open_library, validate_library, write_motif


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


class LibraryTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name)
        self.library = self.base / "sample"
        self.split = self.library / "分轨/test.mid"
        self.top = self.library / "仅旋律/test.mid"
        self.catalog = self.library / "曲目.json"
        self.arrays = self.library / "编码.npz"
        self.manifest = self.library / "SHA256.json"

        motif = Motif(top=[(0, 191, 192, 1)])
        for file in (self.split, self.top):
            file.parent.mkdir(parents=True)
            write_motif(motif, file, top_only=file == self.top)
        self.row = dict(
            id=73, title="Impulse", top=motif.top, root=[], has_root=False, bpm=120,
            start=2, end=10, midi="分轨/test.mid",
            tonality=dict(status="confirmed", tonic=0, modes=[], midiHash=digest(self.split)),
        )
        self.catalog.write_text(json.dumps([self.row]), encoding="utf-8")
        # Build the expected tensors independently of the package's encoder.
        self.roll = np.zeros((1, 2, 2, 128, 192), dtype=np.uint8)
        self.velocity = np.zeros((1, 2, 128, 192), dtype=np.uint8)
        self.roll[0, 1, 0, 0, 191] = 1
        self.velocity[0, 1, 0, 191] = 1
        self.save_arrays()
        self.save_manifest()

    def save_arrays(self):
        np.savez_compressed(self.arrays, ids=[73], layers=["Root", "Top"],
                            channels=["onset", "hold"], roll=self.roll, velocity=self.velocity)

    def save_manifest(self):
        files = (self.split, self.top, self.catalog, self.arrays)
        sums = {p.relative_to(self.library).as_posix(): digest(p) for p in files}
        self.manifest.write_text(json.dumps(sums), encoding="utf-8")

    def test_unpacked_and_nested_zip(self):
        archive = self.base / "sample.zip"
        with ZipFile(archive, "w") as bundle:
            for file in self.library.rglob("*"):
                if file.is_file():
                    bundle.write(file, file.relative_to(self.base))
        for source in (self.library, archive):
            with self.subTest(source=source):
                library = open_library(source)
                self.assertEqual(list(library), [73])
                self.assertEqual(library[73].title, "Impulse")
                self.assertEqual(library[73].motif.top, ((0, 191, 192, 1),))
                self.assertEqual(library[73].motif.midi_hash, digest(self.split))
                self.assertEqual(validate_library(source), dict(
                    songs=1, confirmed=1, midi=2, arrays=True, has_root=0))

    def test_catalog_without_attachments(self):
        path = self.base / "standalone.json"
        row = dict(self.row, schema="mbti-motif/1", midiHash=digest(self.split))
        path.write_text(json.dumps(row), encoding="utf-8")
        self.assertEqual(open_library(path)[73].metadata["start"], 2)
        self.assertEqual(validate_library(path)["midi"], 0)
        self.assertFalse(validate_library(path)["arrays"])

    def test_reject_bad_rows(self):
        for rows in ([self.row, self.row], [dict(self.row, midi="../test.mid")],
                     [dict(self.row, has_root=True)], [dict(self.row, end=11)],
                     [dict(self.row, top=[])]):
            self.catalog.write_text(json.dumps(rows), encoding="utf-8")
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                open_library(self.catalog)

    def test_label_from_another_midi(self):
        self.row["tonality"]["midiHash"] = digest(self.top)
        self.catalog.write_text(json.dumps([self.row]), encoding="utf-8")
        self.save_manifest()
        self.assertTrue(open_library(self.library)[73].motif.tonality["stale"])
        with self.assertRaisesRegex(ValueError, "stale"):
            validate_library(self.library)

    def test_checksum_and_midi_disagreement(self):
        self.top.write_bytes(self.split.read_bytes())
        with self.assertRaisesRegex(ValueError, "Checksum"):
            validate_library(self.library)
        self.save_manifest()
        with self.assertRaisesRegex(ValueError, "track layout"):
            validate_library(self.library)

    def test_corrupt_velocity_even_with_updated_checksum(self):
        self.velocity[0, 1, 0, 191] = 2
        self.save_arrays()
        self.save_manifest()
        with self.assertRaisesRegex(ValueError, "velocity"):
            validate_library(self.library)
