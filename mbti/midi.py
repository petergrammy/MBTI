"""Read Standard MIDI Files without quantizing notes or discarding velocities."""

from __future__ import annotations

import io
import os
from collections import defaultdict, deque
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from typing import BinaryIO, Union

import mido

Source = Union[str, os.PathLike, bytes, BinaryIO]
Part = tuple[int, int]
Note = tuple[int, int, int, int]


@dataclass(frozen=True)
class TrackInfo:
    """A pitched track/channel pair. Both identifiers start at one."""

    track: int
    channel: int
    name: str
    note_count: int


@dataclass
class Score:
    """Original ticks and one-based track/channel identifiers.

    Notes are (pitch, start, end, attack velocity), excluding percussion channel 10.
    Controls are (tick, controller, value), including percussion. Tempos are
    microseconds per quarter note. Defaults at tick zero are 4/4 and 120 BPM.
    'repaired' counts notes released at the end of a track for lack of a note-off.
    """

    ppq: int
    notes: dict[Part, list[Note]]
    names: dict[int, str]
    ends: dict[int, int]
    meters: dict[int, tuple[int, int]]
    tempos: dict[int, int]
    controls: dict[Part, list[tuple[int, int, int]]]
    midi_hash: str
    repaired: int = 0


def _read_track(score: Score, track: int, messages: mido.MidiTrack) -> None:
    pending = defaultdict(deque)
    tick = 0

    def release(key: tuple[int, int]) -> None:
        channel, pitch = key
        start, velocity = pending[key].popleft()
        note = (pitch, start, tick, velocity)
        score.notes.setdefault((track, channel), []).append(note)
        if not pending[key]:
            del pending[key]

    for msg in messages:
        tick += msg.time
        if msg.type == "end_of_track":
            break
        if msg.type == "time_signature":
            score.meters[tick] = (msg.numerator, msg.denominator)
        elif msg.type == "set_tempo":
            score.tempos[tick] = msg.tempo
        elif msg.type == "track_name" and not score.names.get(track):
            # Mido's default latin1 decoding preserves bytes for UTF-8 track names.
            name = msg.name.encode("latin1").decode("utf-8", errors="replace")
            score.names[track] = name.replace("\0", "").strip()
        elif msg.type == "control_change":
            channel = msg.channel + 1
            change = (tick, msg.control, msg.value)
            score.controls.setdefault((track, channel), []).append(change)
            if msg.control in (120, 123):  # All Sound Off, All Notes Off
                for key in list(pending):
                    if key[0] == channel:
                        while key in pending:
                            release(key)
        elif msg.type in ("note_on", "note_off") and msg.channel != 9:
            key = (msg.channel + 1, msg.note)
            if msg.type == "note_on" and msg.velocity:
                pending[key].append((tick, msg.velocity))
            elif key in pending:
                release(key)

    score.ends[track] = tick
    for key in list(pending):
        score.repaired += len(pending[key])
        while key in pending:
            release(key)


def read_midi(source: Source) -> Score:
    """Parse a path, MIDI bytes or a binary stream at its current position."""
    if isinstance(source, bytes):
        data = source
    elif hasattr(source, "read"):
        data = source.read()
    else:
        data = Path(source).read_bytes()
    if not isinstance(data, bytes):
        raise TypeError("MIDI input must be binary.")
    try:
        file = mido.MidiFile(file=io.BytesIO(data))
    except (EOFError, IndexError, OSError) as exc:
        raise ValueError("Incomplete or invalid MIDI data.") from exc
    if file.type == 0 and len(file.tracks) != 1:
        raise ValueError("Format 0 MIDI must contain exactly one track.")
    if file.type not in (0, 1) or file.ticks_per_beat <= 0 or not file.tracks:
        raise ValueError("Expected a beat-timed Standard MIDI File (format 0 or 1).")

    score = Score(
        ppq=file.ticks_per_beat, notes={}, names={}, ends={},
        meters={0: (4, 4)}, tempos={0: 500_000}, controls={},
        midi_hash=sha256(data).hexdigest(),
    )
    for track, messages in enumerate(file.tracks, 1):
        _read_track(score, track, messages)
    return score


def list_tracks(source: Source) -> list[TrackInfo]:
    """List pitched track/channel pairs available for selection."""
    score = read_midi(source)
    return [
        TrackInfo(track, channel, score.names.get(track) or "Untitled", len(notes))
        for (track, channel), notes in sorted(score.notes.items())
    ]
