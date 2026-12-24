"""Legacy sparse and time encodings for arbitrary-length MIDI files."""

from __future__ import annotations

import json
import os
import re
from contextlib import contextmanager
from dataclasses import dataclass
from fractions import Fraction
from math import ceil
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Iterator, Literal, TextIO, Union

import numpy as np

from .midi import Score, Source, read_midi

PitchRows = list[list[list[int]]]


def _shift_to_c(tonic: str) -> int:
    name = tonic.strip().replace("♯", "#").replace("♭", "b") if isinstance(tonic, str) else ""
    match = re.fullmatch(r"([A-Ga-g])([#b]?)", name)
    if not match:
        raise ValueError("tonic must be a note name such as C, D, F# or Bb.")
    natural = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
    pc = (natural[match[1].upper()] + {"": 0, "#": 1, "b": -1}[match[2]]) % 12
    return -pc if pc <= 6 else 12 - pc


def _nearest(numerator: int, denominator: int) -> int:
    # Match JavaScript Math.round on nonnegative ticks, including exact half steps.
    return (2 * numerator + denominator) // (2 * denominator)


def _bar_end(score: Score, tick: int, grid: int) -> int:
    # Keep the original exporter's fallback for malformed signatures.
    meter_tick = max((t for t, (n, d) in score.meters.items()
                      if t <= tick and n > 0 and d <= 128), default=None)
    beats, denominator = score.meters.get(meter_tick, (4, 4))
    meter_tick = meter_tick or 0
    bar = Fraction(4 * score.ppq * beats, denominator)
    bars = ceil((tick - meter_tick) / bar)
    steps = (meter_tick + bars * bar) * grid / score.ppq
    return max(1, _nearest(steps.numerator, steps.denominator))


def _dense(rows: PitchRows, length: int, split: bool) -> np.ndarray:
    shape = (2, len(rows), length) if split else (len(rows), length)
    values = np.zeros(shape, dtype=np.uint8)
    for i, notes in enumerate(rows):
        for start, end in notes:
            if split:
                values[0, i, start] = 1
                values[1, i, start + 1:end] = 1
            else:
                values[i, start:end] = 1
    return values


@contextmanager
def _output(path: Union[str, os.PathLike]) -> Iterator[TextIO]:
    destination = Path(path)
    temp = NamedTemporaryFile(mode="w", encoding="utf-8", newline="\n",
                              dir=destination.parent, delete=False)
    try:
        with temp as stream:
            yield stream
        os.replace(temp.name, destination)
    finally:
        Path(temp.name).unlink(missing_ok=True)


@dataclass
class _Encoding:
    steps_per_quarter: int
    n_steps: int
    shift: int
    note_count: int
    repaired_notes_in_file: int


@dataclass
class TimeEncoding(_Encoding):
    """Descending pitch rows containing independent half-open [start, end] pairs."""

    top_midi: int
    intervals: PitchRows

    @property
    def shape(self) -> tuple[int, int, int]:
        return (2, len(self.intervals), self.n_steps)

    @property
    def motif(self) -> np.ndarray:
        """Materialize a fresh uint8 [onset/hold, descending pitch, time] array."""
        return _dense(self.intervals, self.n_steps, split=True)

    def save(self, path: Union[str, os.PathLike]) -> None:
        """Write a standalone Python file that recreates intervals and motif as lists."""
        with _output(path) as out:
            out.write("# Each [start, end] is one note. MIDI pitch = top_midi - row.\n")
            out.write(f"top_midi = {self.top_midi}\nsteps_per_quarter = {self.steps_per_quarter}\n")
            out.write(f"n_steps = {self.n_steps}\n\nintervals = [\n")
            for row in self.intervals:
                out.write(f"    {row!r},\n")
            out.write("]\n\n"
                      "motif = [[[0] * n_steps for _ in intervals] for _ in range(2)]\n"
                      "for row, notes in enumerate(intervals):\n"
                      "    for start, end in notes:\n"
                      "        motif[0][row][start] = 1\n"
                      "        motif[1][row][start + 1:end] = [1] * (end - start - 1)\n")


@dataclass
class SparseEncoding(_Encoding):
    """Fixed, ascending MIDI pitch rows as a binary uint8 array."""

    array: np.ndarray

    @property
    def shape(self) -> tuple[int, ...]:
        return self.array.shape

    def save(self, path: Union[str, os.PathLike]) -> None:
        """Write browser-compatible JSON, one row at a time."""
        with _output(path) as out:
            split = self.array.ndim == 3
            layers = self.array if split else (self.array,)
            if split:
                out.write("[\n")
            for i, layer in enumerate(layers):
                if i:
                    out.write(",\n")
                out.write("[\n")
                for j, row in enumerate(layer):
                    if j:
                        out.write(",\n")
                    out.write(json.dumps(row.tolist(), separators=(",", ":")))
                out.write("\n]")
            if split:
                out.write("\n]")


def encode_midi(source: Source, *, tonic: str = "C", mode: Literal["sparse", "time"] = "sparse",
                steps_per_quarter: int | None = None, track: int | None = None,
                channel: int | None = None, split: bool = False) -> SparseEncoding | TimeEncoding:
    """Transpose pitched notes to C and quantize them on a quarter-note grid.

    Accepts a path, MIDI bytes, or an open binary stream at its current position.
    Track and channel numbers are 1-based. Supplying neither merges all pitched parts.
    sparse defaults to 48 steps/quarter, time to 12. split is a sparse-mode option.
    """
    if mode not in ("sparse", "time"):
        raise ValueError("mode must be 'sparse' or 'time'.")
    if not isinstance(split, bool) or (split and mode != "sparse"):
        raise ValueError("split must be a boolean and only applies to sparse mode.")
    grid = steps_per_quarter if steps_per_quarter is not None else (12 if mode == "time" else 48)
    if type(grid) is not int or grid <= 0:
        raise ValueError("steps_per_quarter must be a positive integer.")
    if track is not None and (type(track) is not int or track < 1):
        raise ValueError("track must be a positive, 1-based track number.")
    if channel is not None and (type(channel) is not int or not 1 <= channel <= 16):
        raise ValueError("channel must be a 1-based channel number in 1..16.")
    shift = _shift_to_c(tonic)
    score = read_midi(source)
    chosen = [(t, notes) for (t, c), notes in score.notes.items()
              if (track is None or t == track) and (channel is None or c == channel)]
    if not chosen:
        raise ValueError("No pitched notes in the selected tracks/channels. Channel 10 is skipped.")

    if track is None and channel is None:
        end_tick = max(score.ends.values())
    else:
        end_tick = max(score.ends[t] for t, _ in chosen)
    padded = _bar_end(score, end_tick, grid) if mode == "time" else 0
    length = padded
    rows: PitchRows = [[] for _ in range(128)]
    for _, notes in chosen:
        for pitch, on, off, _ in notes:
            pitch += shift
            if not 0 <= pitch <= 127:
                raise ValueError("Transposition would move a note outside MIDI pitch range 0..127.")
            start = _nearest(on * grid, score.ppq)
            if padded:
                start = min(start, padded - 1)
            end = max(start + 1, _nearest(off * grid, score.ppq))
            rows[pitch].append([start, end])
            length = max(length, end)

    metadata = dict(steps_per_quarter=grid, n_steps=length, shift=shift,
                    note_count=sum(map(len, rows)), repaired_notes_in_file=score.repaired)
    if mode == "sparse":
        return SparseEncoding(**metadata, array=_dense(rows, length, split))
    pitches = [p for p, notes in enumerate(rows) if notes]
    top = pitches[-1]
    intervals = [sorted(rows[p]) for p in range(top, pitches[0] - 1, -1)]
    return TimeEncoding(**metadata, top_midi=top, intervals=intervals)
