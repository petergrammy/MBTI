"""Select, encode and export four bars of Root/Top notes on a common grid."""

from __future__ import annotations

import json
import math
import os
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from hashlib import sha256
from numbers import Integral, Real
from typing import BinaryIO

import mido
import numpy as np

from .encoding import _nearest
from .midi import Note, Part, Score, Source, read_midi

GRID = 12
STEPS = 16 * GRID
Track = int | Part | str
Boundary = tuple[tuple[str, int], ...]


def _notes(events: Sequence[Note], layer: str) -> tuple[Note, ...]:
    notes = []
    if not isinstance(events, Sequence):
        raise ValueError(f"Expected a sequence of {layer} notes.")
    for event in events:
        if (not isinstance(event, Sequence) or len(event) != 4
                or any(isinstance(x, bool) or not isinstance(x, Integral) for x in event)):
            raise ValueError(f"Expected four integer values per {layer} note, got {event!r}.")
        pitch, start, end, velocity = map(int, event)
        if not (0 <= pitch < 128 and 0 <= start < end <= STEPS and 1 <= velocity < 128):
            raise ValueError(f"Invalid {layer} note {event!r}.")
        notes.append((pitch, start, end, velocity))

    notes.sort(key=lambda n: (n[1], n[0]))
    last_end = {}
    for pitch, start, end, _ in notes:
        if start < last_end.get(pitch, 0):
            raise ValueError(f"Overlapping {layer} notes at pitch {pitch}, step {start}.")
        last_end[pitch] = end
    return tuple(notes)


@dataclass(frozen=True)
class Motif:
    """Original-pitch (pitch, start, end, velocity) events, end exclusive.

    Both parts use 12 steps per quarter note. Boundary markers identify notes
    shortened at either edge of an explicit selection by (layer, MIDI pitch).
    """

    top: Sequence[Note]
    root: Sequence[Note] = ()
    bpm: float = 120.0
    tonality: dict | None = None
    midi_hash: str | None = None
    carried_in: Boundary = ()
    carried_out: Boundary = ()
    _revision: str | None = field(default=None, repr=False, compare=False)

    def __post_init__(self) -> None:
        if (isinstance(self.bpm, bool) or not isinstance(self.bpm, Real)
                or not math.isfinite(self.bpm) or self.bpm <= 0):
            raise ValueError("BPM must be a finite positive number.")
        object.__setattr__(self, "top", _notes(self.top, "Top"))
        object.__setattr__(self, "root", _notes(self.root, "Root"))
        if not self.top:
            raise ValueError("Expected a nonempty Top part in the selected span.")
        # dataclasses.replace carries the previous revision into the new object.
        # Reusing the file's original hash after an edit would hide the change.
        payload = json.dumps([self.top, self.root, round(60_000_000 / self.bpm)],
                             separators=(",", ":")).encode()
        revision = sha256(payload).hexdigest()
        if self._revision is not None and self._revision != revision:
            object.__setattr__(self, "midi_hash", None)
            if self.tonality is not None:
                object.__setattr__(self, "tonality", dict(self.tonality, stale=True))
        object.__setattr__(self, "_revision", revision)

    @property
    def has_root(self) -> bool:
        return bool(self.root)


@dataclass(frozen=True)
class MotifEncoding:
    """Root then Top, with onset/hold channels and separate onset velocities."""

    roll: np.ndarray
    velocity: np.ndarray
    shift: int
    has_root: bool
    tonic: int | None
    modes: tuple[str, ...]


def _part(score: Score, selector: Track, layer: str) -> Part | None:
    if isinstance(selector, str):
        matches = [t for t, name in score.names.items() if name.casefold() == selector.casefold()]
        if len(matches) != 1:
            raise ValueError(f"Expected one track named {selector!r} for {layer}.")
        selector = matches[0]
    if type(selector) is int and selector in score.ends:
        parts = [key for key in score.notes if key[0] == selector]
        if not parts and layer == "Root":
            return None
        if len(parts) == 1:
            return parts[0]
        if parts:
            raise ValueError(f"Multiple channels on track {selector}. Specify (track, channel).")
    if (isinstance(selector, tuple) and len(selector) == 2
            and all(type(i) is int for i in selector) and selector in score.notes):
        return selector
    raise ValueError(f"Invalid {layer} track/channel selection {selector!r}.")


def _parts(score: Score, tracks: Mapping[str, Track | None] | None) -> tuple[Part, Part | None]:
    if tracks is None:
        names = {name.casefold() for name in score.names.values()}
        if len(score.notes) == 1 and not names.intersection({"root", "top"}):
            return next(iter(score.notes)), None
        if "top" not in names:
            raise ValueError("Cannot identify Top. Specify tracks explicitly.")
        top = _part(score, "Top", "Top")
        root = _part(score, "Root", "Root") if "root" in names else None
        if set(score.notes) - {top, root}:
            raise ValueError("Unmapped pitched tracks. Specify tracks explicitly.")
    else:
        if not isinstance(tracks, Mapping):
            raise ValueError("tracks must map Top and optionally Root to tracks.")
        choices = {str(k).casefold(): v for k, v in tracks.items()}
        if len(choices) != len(tracks) or choices.keys() - {"top", "root"} or "top" not in choices:
            raise ValueError("Specify one Top and optionally one Root in tracks.")
        top = _part(score, choices["top"], "Top")
        root = _part(score, choices["root"], "Root") if choices.get("root") is not None else None
    if top is None or top == root:
        raise ValueError("Top must be nonempty and distinct from Root.")
    return top, root


def _window(score: Score, span: tuple[int, int] | None) -> tuple[int, int, float]:
    file_end = max(score.ends.values())
    if span is None:
        span = (0, file_end)
    if (not isinstance(span, (tuple, list)) or len(span) != 2
            or not all(type(t) is int for t in span)):
        raise ValueError("span must be a pair of integer ticks.")
    start, end = span
    if not 0 <= start < end <= file_end or end - start != 16 * score.ppq:
        raise ValueError("Expected four complete bars. Specify a 16-beat span within the MIDI.")

    def values(events):
        previous = max(t for t in events if t <= start)
        return {events[previous]} | {value for t, value in events.items() if start < t < end}

    if values(score.meters) != {(4, 4)}:
        raise ValueError("The selected span must use 4/4 throughout.")
    tempos = values(score.tempos)
    if len(tempos) != 1 or min(tempos) <= 0:
        raise ValueError("The selected span must have a constant, positive tempo.")
    return start, end, mido.tempo2bpm(tempos.pop())


def select_motif(score_or_source: Score | Source, *,
                 tracks: Mapping[str, Track | None] | None = None,
                 span: tuple[int, int] | None = None) -> Motif:
    """Select exactly four bars, quantizing both edges to the nearest grid step.

    'tracks' maps Top and optionally Root to a name, 1-based track number or
    (track, channel) pair. By default use named parts or a single pitched part.
    'span' is [start, end) in source ticks, defaulting to the entire file.
    Clipped notes are retriggered at the left edge and marked in carried_in.
    """
    score = score_or_source if isinstance(score_or_source, Score) else read_midi(score_or_source)
    start, end, bpm = _window(score, span)
    top, root = _parts(score, tracks)
    carried_in = []
    carried_out = []

    def quantize(key: Part | None, layer: str) -> list[Note]:
        result = []
        for pitch, on, off, velocity in score.notes.get(key, []):
            if on >= end or off <= start:
                continue
            if on < start:
                carried_in.append((layer, pitch))
            if off > end:
                carried_out.append((layer, pitch))
            left = _nearest((max(on, start) - start) * GRID, score.ppq)
            right = _nearest((min(off, end) - start) * GRID, score.ppq)
            # Even a very short final note occupies at least one cell.
            left = min(left, STEPS - 1)
            result.append((pitch, left, max(left + 1, right), velocity))
        return result

    return Motif(top=quantize(top, "Top"), root=quantize(root, "Root"), bpm=bpm,
                 midi_hash=score.midi_hash, carried_in=tuple(carried_in),
                 carried_out=tuple(carried_out))


def encode_motif(motif: Motif, *, transpose_to_c: bool = False) -> MotifEncoding:
    """Return a new uint8 roll. Only an up-to-date confirmed tonic enables shifting."""
    from .tonality import normalize_tonality

    label = normalize_tonality(motif.tonality, midi_hash=motif.midi_hash)
    tonic, modes = None, ()
    if label and label["status"] == "confirmed" and not label["stale"]:
        if not label.get("midiHash") or label["midiHash"] == motif.midi_hash:
            tonic = label["tonic"]
            modes = tuple(label["modes"])
    shift = 0
    if transpose_to_c:
        if tonic is None:
            raise ValueError("Transposition requires a confirmed, current tonic for this MIDI.")
        shift = -tonic if tonic <= 6 else 12 - tonic

    roll = np.zeros((2, 2, 128, STEPS), dtype=np.uint8)
    velocity = np.zeros((2, 128, STEPS), dtype=np.uint8)
    for layer, notes in enumerate((motif.root, motif.top)):
        for pitch, start, end, strength in notes:
            pitch += shift
            if not 0 <= pitch < 128:
                raise ValueError("Transposition would move a note outside MIDI pitch range 0..127.")
            roll[layer, 0, pitch, start] = 1
            roll[layer, 1, pitch, start + 1:end] = 1
            velocity[layer, pitch, start] = strength
    return MotifEncoding(roll, velocity, shift, motif.has_root, tonic, modes)


def write_motif(motif: Motif, path: str | os.PathLike | BinaryIO, *, top_only: bool = False,
                source_start: float | None = None) -> None:
    """Export original pitches, onsets, lengths and velocities with four-bar tails."""
    ppq = 480
    ticks = ppq // GRID
    tempo = mido.bpm2tempo(motif.bpm)
    if not 1 <= tempo <= 0xFFFFFF:
        raise ValueError("BPM is outside the MIDI tempo range.")
    file = mido.MidiFile(type=1, ticks_per_beat=ppq)
    conductor = file.add_track("Tempo")
    conductor.append(mido.MetaMessage("time_signature", numerator=4, denominator=4))
    conductor.append(mido.MetaMessage("set_tempo", tempo=tempo))
    if source_start is not None:
        if not math.isfinite(source_start) or source_start < 0:
            raise ValueError("Expected non-negative source seconds.")
        end = source_start + 960 / motif.bpm
        marker = f"Source {source_start:.4f}s - {end:.4f}s"
        conductor.append(mido.MetaMessage("marker", text=marker))
    conductor.append(mido.MetaMessage("end_of_track", time=STEPS * ticks))

    def write_track(name: str, channel: int, notes: Sequence[Note]) -> None:
        track = file.add_track(name)
        events = []
        for pitch, start, end, velocity in notes:
            events.append((start, True, pitch, velocity))
            events.append((end, False, pitch, 0))
        previous = 0
        # At a repeated pitch, release the preceding note before the next attack.
        for step, attack, pitch, velocity in sorted(events):
            track.append(mido.Message("note_on" if attack else "note_off",
                                      channel=channel, note=pitch, velocity=velocity,
                                      time=(step - previous) * ticks))
            previous = step
        track.append(mido.MetaMessage("end_of_track", time=(STEPS - previous) * ticks))

    if not top_only:
        write_track("Root", 0, motif.root)
    write_track("Top", 1, motif.top)
    if hasattr(path, "write"):
        file.save(file=path)
    else:
        file.save(filename=os.fspath(path))
