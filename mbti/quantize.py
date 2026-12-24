"""Preview and apply the offline editor's grid alignment to existing motifs."""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping, Sequence
from copy import deepcopy
from dataclasses import dataclass, field, replace
from math import ceil
from numbers import Integral

from .midi import Note
from .motif import STEPS, Motif

Selection = str | Mapping[str, Iterable[int]] | None
_LAYERS = ("top", "root")


@dataclass(frozen=True)
class NoteChange:
    """One change, identified by the layer and zero-based index before sorting."""

    layer: str
    index: int
    before: Note
    after: Note


@dataclass
class QuantizationConflict(ValueError):
    """The first note for which no non-overlapping placement remains."""

    layer: str
    index: int
    note: Note

    def __post_init__(self) -> None:
        super().__init__(self.layer, self.index, self.note)

    def __str__(self) -> str:
        pitch, step, _, _ = self.note
        return (f"Cannot align {self.layer}[{self.index}] at step {step} (pitch {pitch}). "
                "Try a finer grid or a different selection.")


@dataclass(frozen=True)
class QuantizationPreview:
    """Changes in source order and layers that would become polyphonic.

    A blocked preview has no partial changes. Its blocked attribute identifies
    the conflict, which may be a fixed note next to the selected notes.
    """

    _source: Motif = field(repr=False)
    total: int
    changes: tuple[NoteChange, ...] = ()
    overlap: tuple[str, ...] = ()
    blocked: QuantizationConflict | None = None

    @property
    def max_shift(self) -> int:
        """Largest absolute movement of any start or end, in grid steps."""
        return max((abs(change.after[i] - change.before[i])
                    for change in self.changes for i in (1, 2)), default=0)

    def apply(self) -> Motif:
        """Apply the full preview to its source or raise QuantizationConflict."""
        if self.blocked is not None:
            # Keep the traceback on the raised exception out of the preview.
            raise replace(self.blocked)
        parts = {"top": list(self._source.top), "root": list(self._source.root)}
        for change in self.changes:
            parts[change.layer][change.index] = change.after
        # Motif sorts the result and invalidates the original file hash and
        # confirmed tonality only if the musical content actually changed.
        return replace(self._source, **parts, tonality=deepcopy(self._source.tonality))


def _selection(motif: Motif, selection: Selection) -> dict[str, set[int]]:
    parts = {"top": motif.top, "root": motif.root}
    if selection is None or isinstance(selection, str):
        scope = "both" if selection is None else selection.casefold()
        if scope not in (*_LAYERS, "both"):
            raise ValueError("Select 'top', 'root', 'both' or a mapping of note indices.")
        return {key: set(range(len(notes))) for key, notes in parts.items()
                if scope in (key, "both")}

    if not isinstance(selection, Mapping):
        raise ValueError("Expected a layer name or mapping of note indices.")
    picked = {}
    for key, indices in selection.items():
        layer = key.casefold() if isinstance(key, str) else None
        if layer not in parts or layer in picked:
            raise ValueError("Select each of 'top' and 'root' at most once.")
        if not isinstance(indices, Iterable) or isinstance(indices, (str, bytes)):
            raise ValueError(f"Expected an iterable of {layer} note indices.")
        picked[layer] = set()
        for index in indices:
            if (isinstance(index, bool) or not isinstance(index, Integral)
                    or not 0 <= index < len(parts[layer])):
                raise ValueError(f"Invalid {layer} note index {index!r}.")
            picked[layer].add(int(index))
    return picked


def _nearby(step: int, unit: int) -> range:
    """All grid lines within one unit, including both limits when aligned."""
    first = max(0, ceil((step - unit) / unit) * unit)
    return range(first, min(STEPS, step + unit) + 1, unit)


def _options(note: Note, unit: int, edges: str, picked: bool) -> Iterator[tuple[int, int]]:
    _, start, end, _ = note
    if not picked:
        yield start, end
        return
    for left in _nearby(start, unit):
        if edges == "start":
            right = left + (end - start)
            if right <= STEPS:
                yield left, right
        else:
            for right in _nearby(end, unit):
                if right > left:
                    yield left, right


@dataclass(frozen=True)
class _Path:
    start: int
    end: int
    cost: int
    previous: _Path | None = None


def _align_lane(notes: list[Note], lane: list[int], picked: set[int],
                unit: int, edges: str) -> int | None:
    """Update a working copy with the cheapest ordered path, or return a blocked index."""
    paths = [_Path(0, 0, 0)]
    for index in lane:
        note = notes[index]
        candidates = []
        for start, end in _options(note, unit, edges, index in picked):
            # Stable minima and ascending options match the editor's tie breaks.
            previous = min((p for p in paths if p.end <= start),
                           key=lambda p: p.cost, default=None)
            if previous is not None:
                cost = previous.cost + (start - note[1]) ** 2 + (end - note[2]) ** 2
                candidates.append(_Path(start, end, cost, previous))
        if not candidates:
            return index
        paths = candidates

    best = min(paths, key=lambda p: p.cost)
    for index in reversed(lane):
        pitch, _, _, velocity = notes[index]
        notes[index] = (pitch, best.start, best.end, velocity)
        best = best.previous
    return None


def _monophonic(notes: Sequence[Note]) -> bool:
    return all(left[2] <= right[1] for left, right in zip(notes, notes[1:]))


def preview_quantization(motif: Motif, *, unit: int, edges: str = "both",
                         selection: Selection = None) -> QuantizationPreview:
    """Find the least squared displacement within one unit of each original edge.

    Grid lines are 1, 3, 4, 6 or 12 steps apart (12 steps per quarter note).
    "both" aligns both edges and keeps monophonic parts monophonic. "start"
    preserves durations and permits overlap between different pitches.

    Select both parts by default, a single "top" or "root" part, or a mapping
    like {"top": [0, 2]} of zero-based source indices. Unselected notes stay
    fixed. Layer names are case-insensitive. No changes are made to motif.
    """
    if not isinstance(motif, Motif):
        raise TypeError("Expected a Motif.")
    if isinstance(unit, bool) or not isinstance(unit, Integral) or unit not in (1, 3, 4, 6, 12):
        raise ValueError("unit must be one of 1, 3, 4, 6 or 12.")
    if edges not in ("both", "start"):
        raise ValueError("edges must be 'both' or 'start'.")

    picked = _selection(motif, selection)
    total = sum(len(indices) for indices in picked.values())
    changes, overlap = [], []
    for layer in _LAYERS:
        if not picked.get(layer):
            continue
        source = getattr(motif, layer)
        mono = _monophonic(source)
        # In polyphony only consecutive attacks at the same pitch constrain
        # each other. Duration-preserving edits use this rule for all parts.
        lanes = {}
        for index, note in enumerate(source):
            key = None if mono and edges == "both" else note[0]
            lanes.setdefault(key, []).append(index)

        notes = list(source)
        for lane in lanes.values():
            blocked = _align_lane(notes, lane, picked[layer], int(unit), edges)
            if blocked is not None:
                conflict = QuantizationConflict(layer, blocked, source[blocked])
                return QuantizationPreview(motif, total, blocked=conflict)
        changes.extend(NoteChange(layer, i, before, notes[i])
                       for i, before in enumerate(source) if before != notes[i])
        if mono and not _monophonic(sorted(notes, key=lambda n: (n[1], n[0]))):
            overlap.append(layer)
    return QuantizationPreview(motif, total, tuple(changes), tuple(overlap))


def quantize_motif(motif: Motif, *, unit: int, edges: str = "both",
                   selection: Selection = None) -> Motif:
    """Return a newly aligned motif or raise QuantizationConflict.

    See preview_quantization for the available grids, edges and selections.
    """
    return preview_quantization(motif, unit=unit, edges=edges, selection=selection).apply()
