"""The frozen two-stage phrase search and stereo Top decoder, without dataset rules."""

from __future__ import annotations

from collections import OrderedDict
from contextlib import contextmanager
from dataclasses import asdict, dataclass, replace
from math import isclose, isfinite
from numbers import Real
from pathlib import Path
from threading import RLock
from typing import Callable, Sequence

from ..midi import Note
from ..motif import Motif, _notes, write_motif
from ._weights import (
    BEAT,
    DEMUCS,
    PITCH,
    AudioUnavailable,
    digest,
    model_directory,
    verify,
)

ALGORITHM = "mbti-audio/frozen-1"
Progress = Callable[[str], None]
_LOCK = RLock()


class NoSegmentError(ValueError):
    """No complete four-bar candidate could be measured."""


def _positive(value: float) -> bool:
    return (
        isinstance(value, Real)
        and not isinstance(value, bool)
        and isfinite(value)
        and value > 0
    )


@dataclass(frozen=True)
class Segment:
    """An observed 16-beat window. Times are seconds. Scores are not probabilities."""

    start: float
    end: float
    bpm: float
    score: float | None = None
    similarity: float | None = None
    error: float | None = None
    bars: float | None = None
    other: float | None = None
    strength: float | None = None
    bass: float | None = None
    rank: float | None = None
    sha256: str | None = None

    def __post_init__(self):
        if not (
            _positive(self.start)
            or (type(self.start) in (float, int) and self.start == 0)
        ):
            raise ValueError("Expected a non-negative start time in seconds.")
        if not _positive(self.bpm) or not _positive(self.end) or self.end <= self.start:
            raise ValueError("Expected a positive tempo and an end after the start.")
        if self.end - self.start < 0.1:
            raise ValueError("The excerpt is too short for a four-bar analysis.")
        if not isclose(
            (self.end - self.start) * self.bpm, 960, rel_tol=0, abs_tol=1e-5
        ):
            raise ValueError("The excerpt must contain 16 beats at the given tempo.")

    @classmethod
    def fixed(cls, start, *, end=None, bpm=None):
        """Supply the start in seconds and either the end in seconds or the tempo."""
        if not (_positive(start) or (type(start) in (float, int) and start == 0)):
            raise ValueError("Expected a non-negative start time in seconds.")
        if end is None and _positive(bpm):
            end = start + 960 / bpm
        elif bpm is None and _positive(end) and end > start:
            bpm = 960 / (end - start)
        return cls(start, end, bpm)


@dataclass(frozen=True)
class Transcription:
    """One unreviewed audio estimate, including the evidence for the selected window."""

    segment: Segment
    candidates: tuple[Segment, ...]
    top: tuple[Note, ...]
    root: tuple[Note, ...]
    root_source: str
    detector: str
    quiet_to_loud: float | None
    automatic: bool
    # Optional polyphonic evidence from this window, never part of the frozen Top.
    upper: tuple[Note, ...] = ()

    @property
    def motif(self) -> Motif | None:
        """An empty Top stays empty. It cannot be encoded as a confirmed motif."""
        return Motif(self.top, self.root, bpm=self.segment.bpm) if self.top else None

    def as_dict(self, title="Audio", *, song_id=1) -> dict:
        """Catalog-compatible events plus provenance. No recording data or local path."""
        return {
            "schema": "mbti-motif/1",
            "id": song_id,
            "title": title,
            "sha256": self.segment.sha256,
            "grid": 12,
            "steps": 192,
            "start": self.segment.start,
            "end": self.segment.end,
            "bpm": self.segment.bpm,
            "top": [list(n) for n in self.top],
            "root": [list(n) for n in self.root],
            "has_root": bool(self.root),
            "needs_review": True,
            "audio": {
                "algorithm": ALGORITHM,
                "selection": "automatic" if self.automatic else "fixed",
                "root_source": self.root_source,
                "detector": self.detector,
                "quiet_to_loud": self.quiet_to_loud,
                "status": "candidate" if self.top else "empty_top",
                "candidates": [asdict(s) for s in self.candidates],
            },
        }

    def write_midi(self, output, *, top_only=False) -> None:
        """Write the original-key events with a source marker and four-bar tail."""
        motif = self.motif
        if motif is None:
            raise ValueError(
                "No supported Top attacks. Review the window before exporting MIDI."
            )
        write_motif(motif, output, top_only=top_only, source_start=self.segment.start)


def _upper_candidates(events) -> tuple[Note, ...]:
    """Keep valid observed alternatives without changing or failing the main decode."""
    if not isinstance(events, (list, tuple)):
        return ()
    valid = []
    for event in events:
        try:
            valid.extend(_notes([event], "Upper"))
        except ValueError:
            continue

    # Discard conflicting evidence without shortening or moving any observed note.
    kept = []
    last_end = {}
    for note in sorted(valid, key=lambda n: (n[1], n[0])):
        pitch, start, end, _ = note
        if start >= last_end.get(pitch, 0):
            kept.append(note)
            last_end[pitch] = end
    return tuple(kept)


@contextmanager
def _inference():
    # The research run used four CPU threads. Restore the caller's setting.
    with _LOCK:
        try:
            import torch

            previous = torch.get_num_threads()
            try:
                if previous != 4:
                    torch.set_num_threads(4)
                yield
            finally:
                if previous != 4:
                    torch.set_num_threads(previous)
        except ImportError as exc:
            raise AudioUnavailable(
                'Install the optional "mbti-midi[audio]" dependencies.'
            ) from exc


def _duration(source: Path) -> float:
    try:
        import soundfile as sf
    except ImportError as exc:
        raise AudioUnavailable(
            'Install "mbti-midi[audio]" for local audio input.'
        ) from exc
    try:
        info = sf.info(source)
    except (RuntimeError, OSError) as exc:
        raise ValueError("Cannot decode the recording. Use MP3, WAV or FLAC.") from exc
    if info.channels not in (1, 2) or info.frames <= 0:
        raise ValueError("A non-empty mono or stereo recording is required.")
    return info.frames / info.samplerate


def _fixed_segment(segment, start, end, bpm, sha):
    if segment is not None:
        if not isinstance(segment, Segment) or any(
            x is not None for x in (start, end, bpm)
        ):
            raise ValueError("Pass a Segment or specify times separately.")
        if segment.sha256 and segment.sha256 != sha:
            raise ValueError("This candidate belongs to a different recording.")
        return replace(segment, sha256=sha)
    if any(x is not None for x in (start, end, bpm)):
        return replace(Segment.fixed(start, end=end, bpm=bpm), sha256=sha)
    return None


class AudioEngine:
    """Reusable CPU models and a bounded, process-local cache of events and scores.

    Neither source audio nor stem arrays are cached. Verified weights are pinned
    to the frozen release. A changed checkpoint is rejected before any cache hit.
    """

    def __init__(self, model_dir=None, *, cache_size: int = 8):
        self.model_dir = model_directory(model_dir)
        if type(cache_size) is not int or cache_size < 0:
            raise ValueError("cache_size must be a non-negative integer.")
        self.cache_size = cache_size
        self._cache = OrderedDict()
        self._models = None

    def clear_cache(self):
        with _LOCK:
            self._cache.clear()
            self._models = None

    def _remember(self, key, value):
        if self.cache_size:
            self._cache[key] = value
            while len(self._cache) > self.cache_size:
                self._cache.popitem(last=False)
        return value

    def _search(self, source, sha):
        from ._scan import find

        key = ("scan", sha)
        if key in self._cache:
            self._cache.move_to_end(key)
            return self._cache[key]
        rows = find(source, self.model_dir / BEAT)
        if digest(source) != sha:
            raise ValueError("The recording changed during analysis.")
        return self._remember(key, tuple(Segment(**row, sha256=sha) for row in rows))

    def find_segments(self, source, *, limit=None) -> tuple[Segment, ...]:
        """Return the first-stage shortlist in recurrence order, before stem scoring."""
        if limit is not None and (type(limit) is not int or limit < 1):
            raise ValueError("limit must be a positive integer or None.")
        path = Path(source)
        sha = digest(path)
        _duration(path)
        verify(self.model_dir, [BEAT])
        with _inference():
            return self._search(path, sha)[:limit]

    def transcribe_segment(
        self,
        source,
        segment: Segment | None = None,
        *,
        start=None,
        end=None,
        bpm=None,
        reference_root: Sequence[Note] | None = None,
        progress: Progress | None = None,
    ) -> Transcription:
        """Automatically select four bars or use one exact, user-specified window.

        Automatic mode scores the best two recurrence candidates using the initial
        polyphonic transcription. Only the winning window goes to the lead decoder.
        Explicit reference_root events are accepted for fixed-window comparisons only.
        """
        report = progress if progress is not None else lambda stage: None
        path = Path(source)
        sha = digest(path)
        fixed = _fixed_segment(segment, start, end, bpm, sha)
        reference = None if reference_root is None else _notes(reference_root, "Root")
        if not fixed and reference is not None:
            raise ValueError("A reference Root requires an explicit window.")
        duration = _duration(path)
        if fixed and fixed.end > duration + 1e-7:
            raise ValueError("The selected window extends past the recording.")
        verify(self.model_dir, (DEMUCS, PITCH) if fixed else (BEAT, DEMUCS, PITCH))
        key = ("result", sha, fixed, reference)
        with _inference():
            if key in self._cache:
                self._cache.move_to_end(key)
                return self._cache[key]
            if fixed:
                candidates = (fixed,)
            else:
                report("scan")
                candidates = self._search(path, sha)
                if not candidates:
                    raise NoSegmentError(
                        "No complete phrase found. Specify a four-bar window."
                    )
            report("models")
            if self._models is None:
                from ._models import Models

                self._models = Models(self.model_dir / DEMUCS, self.model_dir / PITCH)
            result = self._decode(path, candidates, fixed is None, reference, report)
            if digest(path) != sha:
                self._cache.pop(("scan", sha), None)
                raise ValueError("The recording changed during analysis.")
            return self._remember(key, result)

    def _decode(self, source, candidates, automatic, reference, report):
        from ._bass import separate_window, infer_root, rank_candidate
        from ._lead import infer

        # Do not borrow a bass line or a note from the other time window.
        ranked = []
        for i, part in enumerate(candidates[:2]):
            report("candidate" if i == 0 else "alternative")
            stems = separate_window(source, part.start, part.end, self._models)
            if reference is None:
                bass = infer_root(
                    source,
                    part.start,
                    part.end,
                    part.bpm,
                    self._models,
                    separation=stems,
                )
                root = _notes(bass["root"], "Root")
                origin = bass["root_source"] if root else "empty"
                upper = bass.get("upper", ())
                if automatic:
                    part = replace(part, rank=rank_candidate(asdict(part), bass))
            else:
                root, origin, upper = reference, "reference", ()
            ranked.append((part, root, origin, stems, upper))

        if automatic:
            ranked.sort(key=lambda item: item[0].rank, reverse=True)
        best, root, origin, stems, upper = ranked[0]
        choices = tuple(row[0] for row in ranked) + candidates[len(ranked) :]
        report("lead")
        result = infer(
            source, best.start, best.end, best.bpm, self._models, separation=stems
        )
        return Transcription(
            best,
            choices,
            _notes(result["top"], "Top"),
            root,
            origin,
            result["detector"],
            result["quiet_to_loud"],
            automatic,
            upper=_upper_candidates(upper),
        )
