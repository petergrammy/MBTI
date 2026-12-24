"""Read original-key motifs from a catalog, an unpacked library, or its ZIP."""

from __future__ import annotations

import json
import math
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from hashlib import sha256
from io import BytesIO
from pathlib import Path, PurePosixPath
from zipfile import ZipFile

import numpy as np

from .midi import read_midi
from .motif import Motif, encode_motif, select_motif
from .tonality import normalize_tonality

CATALOG = "曲目.json"
MANIFEST = "SHA256.json"
ARRAYS = "编码.npz"


@dataclass(frozen=True)
class LibraryEntry:
    """One source song. Multiple MIDI representations have the same ID."""

    id: int
    title: str
    motif: Motif
    metadata: dict


class Library(Mapping[int, LibraryEntry]):
    """Catalog keyed by the original, possibly nonconsecutive song IDs."""

    def __init__(self, entries: list[LibraryEntry]):
        self._entries = {entry.id: entry for entry in entries}
        if not entries or len(entries) != len(self._entries):
            raise ValueError("Expected a nonempty catalog with unique song IDs")

    def __getitem__(self, song_id: int) -> LibraryEntry:
        return self._entries[song_id]

    def __iter__(self) -> Iterator[int]:
        return iter(self._entries)

    def __len__(self) -> int:
        return len(self._entries)


def _relative(name: str) -> str:
    if not isinstance(name, str) or not name or "\\" in name:
        raise ValueError("Invalid library filename")
    path = PurePosixPath(name)
    if path.is_absolute() or ".." in path.parts or path.as_posix() != name:
        raise ValueError(f"Expected a relative library filename, got {name!r}")
    return name


@contextmanager
def _files(path: Path):
    """Never extract archives. Keep reads inside the selected library."""
    if path.suffix.lower() == ".zip" and path.is_file():
        with ZipFile(path) as archive:
            names = archive.namelist()
            candidates = [p for p in names if PurePosixPath(p).name == CATALOG]
            if len(candidates) != 1 or len(names) != len(set(names)):
                raise ValueError("ZIP must have one catalog and no duplicate filenames")
            prefix = candidates[0][:-len(CATALOG)]
            members = {p[len(prefix):] for p in names if p.startswith(prefix)}
            yield CATALOG, members, lambda name: archive.read(prefix + _relative(name))
    else:
        root = (path if path.is_dir() else path.parent).resolve()

        def read(name):
            file = (root / _relative(name)).resolve()
            if not file.is_relative_to(root):
                raise ValueError("Library member resolves outside the library")
            return file.read_bytes()

        if path.is_dir():
            yield CATALOG, {p.name for p in root.iterdir()}, read
        elif path.is_file():
            yield path.name, {path.name}, read
        else:
            raise FileNotFoundError(path)


def _entry(row, manifest):
    if not isinstance(row, dict) or type(row.get("id")) is not int:
        raise ValueError("Each record needs an integer id")
    number = row["id"]
    title = row.get("title", str(number))
    if not isinstance(title, str):
        raise ValueError(f"#{number} has no text title")
    midi_path = row.get("midi")
    if midi_path is not None:
        _relative(midi_path)
    digest = manifest.get(midi_path) or row.get("midiHash")
    if digest is not None and row.get("midiHash", digest) != digest:
        raise ValueError(f"#{number} has inconsistent MIDI hashes")
    label = normalize_tonality(row.get("tonality"), midi_hash=digest)
    if digest is None and label:
        digest = label.get("midiHash")
    if "top" not in row or "bpm" not in row:
        raise ValueError(f"#{number} needs top and bpm")
    if row.get("grid", 12) != 12 or row.get("steps", 192) != 192:
        raise ValueError(f"#{number} requires a four-bar grid at 12 steps per quarter")
    try:
        motif = Motif(top=row["top"], root=row.get("root", ()), bpm=row["bpm"],
                      tonality=label, midi_hash=digest,
                      carried_in=tuple(map(tuple, row.get("carried_in", ()))),
                      carried_out=tuple(map(tuple, row.get("carried_out", ()))))
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Invalid motif #{number}: {exc}") from exc
    if row.get("has_root", motif.has_root) is not motif.has_root:
        raise ValueError(f"#{number} has an incorrect has_root flag")
    if "start" in row or "end" in row:
        start, end = row.get("start"), row.get("end")
        if not all(type(x) in (float, int) and math.isfinite(x) for x in (start, end)):
            raise ValueError(f"#{number} has an invalid recording window")
        if start < 0 or not math.isclose(end - start, 960 / motif.bpm, abs_tol=1e-6):
            raise ValueError(f"#{number} has an inconsistent recording window")
    metadata = {k: v for k, v in row.items()
                if k not in ("top", "root", "tonality", "roll", "velocity")}
    return LibraryEntry(number, title, motif, metadata)


def _load(name, members, read):
    rows = json.loads(read(name).decode("utf-8-sig"))
    if isinstance(rows, dict) and rows.get("schema") == "mbti-motif/1":
        rows = [rows]
    if not isinstance(rows, list):
        raise ValueError("Expected a list of motif records")
    manifest = json.loads(read(MANIFEST)) if MANIFEST in members else {}
    if not isinstance(manifest, dict):
        raise ValueError("Invalid SHA256 manifest")
    return Library([_entry(row, manifest) for row in rows]), manifest


def open_library(path: str | Path) -> Library:
    """Read events and human labels without loading audio, MIDI or dense arrays."""
    with _files(Path(path)) as files:
        return _load(*files)[0]


def _check_midi(data, motif, *, top_only):
    score = read_midi(data)
    expected = ["Tempo", "Top"] if top_only else ["Tempo", "Root", "Top"]
    if [score.names.get(i) for i in sorted(score.ends)] != expected:
        raise ValueError("Incorrect track layout")
    if score.repaired or any(tick != 16 * score.ppq for tick in score.ends.values()):
        raise ValueError("Check track length or missing note-off")
    if any(t * 12 % score.ppq for notes in score.notes.values()
           for _, on, off, _ in notes for t in (on, off)):
        raise ValueError("An event falls between grid positions")
    restored = select_motif(score)
    if restored.top != motif.top or restored.root != (() if top_only else motif.root):
        raise ValueError("MIDI events differ from the catalog")
    if abs(60_000_000 / restored.bpm - 60_000_000 / motif.bpm) > 1:
        raise ValueError("Tempo differs from the catalog")


def _check_arrays(data, library):
    with np.load(BytesIO(data), allow_pickle=False) as archive:
        missing = {"ids", "layers", "channels", "roll", "velocity"} - set(archive.files)
        if missing:
            raise ValueError(f"Missing NPZ keys: {sorted(missing)}")
        ids = archive["ids"].tolist()
        if len(ids) != len(library) or set(ids) != set(library):
            raise ValueError("NPZ IDs differ from the catalog")
        if (archive["layers"].tolist() != ["Root", "Top"]
                or archive["channels"].tolist() != ["onset", "hold"]):
            raise ValueError("Incorrect layer/channel order")
        rolls, velocities = archive["roll"], archive["velocity"]
        if (rolls.shape != (len(ids), 2, 2, 128, 192)
                or velocities.shape != (len(ids), 2, 128, 192)
                or rolls.dtype != np.uint8 or velocities.dtype != np.uint8):
            raise ValueError("Incorrect tensor shapes or dtypes")
        for i, song_id in enumerate(ids):
            encoded = encode_motif(library[song_id].motif)
            if not (np.array_equal(rolls[i], encoded.roll)
                    and np.array_equal(velocities[i], encoded.velocity)):
                raise ValueError(f"#{song_id} has inconsistent roll or velocity")


def validate_library(path: str | Path) -> dict:
    """Validate a full library or just the events and labels of a standalone JSON.

    Full packages require a manifest, both MIDI variants and the NPZ. Raises
    ValueError on a mismatch. No publishing or changes to the source files.
    """
    path = Path(path)
    full = path.is_dir() or path.suffix.lower() == ".zip"
    with _files(path) as files:
        catalog, _, read = files
        library, manifest = _load(*files)
        if full:
            for name in (catalog, ARRAYS):
                if name not in manifest:
                    raise ValueError(f"Missing checksum for {name}")
            for name, digest in manifest.items():
                try:
                    data = read(name)
                except (KeyError, FileNotFoundError) as exc:
                    raise ValueError(f"Missing library member: {name}") from exc
                if sha256(data).hexdigest() != digest:
                    raise ValueError(f"Checksum mismatch for {name}")
            _check_arrays(read(ARRAYS), library)
        confirmed = 0
        for number, entry in library.items():
            label = entry.motif.tonality
            if label:
                if label.get("stale"):
                    raise ValueError(f"#{number} has a stale annotation")
                confirmed += label["status"] == "confirmed"
            if full:
                name = entry.metadata.get("midi")
                if not name or name not in manifest:
                    raise ValueError(f"#{number} is missing its MIDI reference")
                if label and label.get("midiHash") != manifest[name]:
                    raise ValueError(f"#{number} has an unbound MIDI label")
                top = "仅旋律/" + PurePosixPath(name).name
                if top not in manifest or name == top:
                    raise ValueError(f"#{number} is missing the Top variant")
                for key in (name, top):
                    try:
                        _check_midi(read(key), entry.motif, top_only=key == top)
                    except ValueError as exc:
                        raise ValueError(f"#{number} {key}: {exc}") from exc
    return {"songs": len(library), "confirmed": confirmed, "midi": 2 * len(library) if full else 0,
            "arrays": full, "has_root": sum(e.motif.has_root for e in library.values())}
