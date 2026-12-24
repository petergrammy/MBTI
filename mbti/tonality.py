"""Original-key analysis and explicit human decisions, compatible with Tonality 1.1."""

from __future__ import annotations

import json
from collections.abc import Mapping
from copy import deepcopy
from dataclasses import dataclass
from functools import reduce
from importlib.resources import files
from math import floor, hypot, inf, isfinite, sqrt
from operator import add

from .encoding import _shift_to_c
from .midi import Score, read_midi

TONALITY_VERSION = "1.1"
_STEPS = json.loads(files(__package__).joinpath("scales.json").read_text(encoding="utf-8"))
MODES = tuple(_STEPS)
_PCS = range(12)

# Krumhansl–Kessler profiles form an independent major/minor comparison.
_PROFILES = {
    "major": (6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88),
    "minor": (6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17),
}


def _tonic(value: int | str) -> int:
    if isinstance(value, str):
        return -_shift_to_c(value) % 12
    if type(value) is not int or value not in _PCS:
        raise ValueError("tonic must be an integer in 0..11 or a note name.")
    return value


def _input(source) -> dict:
    """Adapt sources without interpreting library audio offsets as MIDI ticks."""
    if isinstance(source, Mapping):
        if "tracks" in source:
            return source
        if "top" not in source and "root" not in source:
            raise ValueError("Expected top/root events or tracks.")
        top, root = source.get("top", ()), source.get("root", ())
        digest = source.get("midiHash")
    elif hasattr(source, "top") and hasattr(source, "root"):
        top, root, digest = source.top, source.root, getattr(source, "midi_hash", None)
    else:
        score = source if isinstance(source, Score) else read_midi(source)
        tracks = [
            dict(name=score.names.get(t, ""), track=t, channel=c,
                 notes=sorted(notes, key=lambda n: (n[1], n[0])))
            for (t, c), notes in sorted(score.notes.items()) if c != 10
        ]
        # Split MIDI stores Root first. Reviewed motifs use Top first for ties.
        if {t["name"].casefold() for t in tracks} == {"top", "root"}:
            tracks.sort(key=lambda t: t["name"].casefold() != "top")
        return dict(tracks=tracks, ppq=score.ppq, midiHash=score.midi_hash)
    tracks = [dict(name="top", notes=top), dict(name="root", notes=root)]
    return dict(tracks=tracks, ppq=12, end=192, midiHash=digest)


def _matches(track, selector) -> bool:
    if isinstance(selector, str):
        return selector.casefold() == track.get("name", "").casefold()
    if type(selector) is int and selector > 0:
        return selector == track.get("track")
    if isinstance(selector, (tuple, list)) and len(selector) == 2:
        return tuple(selector) == (track.get("track"), track.get("channel"))
    raise ValueError("Select tracks by name, 1-based number or (track, channel).")


def _finite(number) -> bool:
    return type(number) in (int, float) and isfinite(number)


def _window(data, scope):
    if scope is None:
        scope = {}
    if not isinstance(scope, Mapping) or scope.keys() - {"start", "end", "ppq", "tracks"}:
        raise ValueError("scope must be a mapping with start, end, ppq or tracks.")
    ppq = data.get("ppq", 12)
    start = scope.get("start", data.get("start", 0))
    end = scope.get("end", data.get("end", inf))
    if not _finite(ppq) or ppq <= 0 or scope.get("ppq", ppq) != ppq:
        raise ValueError("ppq must be positive and consistent with the source.")
    if not _finite(start) or not (_finite(end) or end == inf):
        raise ValueError("Invalid analysis window.")
    tracks = data["tracks"]
    if not isinstance(tracks, (tuple, list)):
        raise ValueError("tracks must be a sequence.")
    if "tracks" in scope:
        selected = scope["tracks"]
        if not isinstance(selected, (tuple, list)):
            raise ValueError("scope tracks must be a sequence of selectors.")
        tracks = [t for t in tracks if any(_matches(t, s) for s in selected)]
    return tracks, start, end, ppq


def _total(values):
    # Use the browser's left-to-right additions even on Python 3.12+.
    return reduce(add, values, 0)


def _rounded(value: float) -> float:
    # JavaScript Math.round resolves exact half steps towards positive infinity.
    scaled = value * 1e9
    lower = floor(scaled)
    return (lower + (scaled - lower >= 0.5)) / 1e9


def _centered(values):
    mean = _total(values) / 12
    centered = [x - mean for x in values]
    norm = hypot(*centered)
    if norm <= mean * 1e-10:
        return None
    return [x / norm for x in centered]


def _keys(profile, roots):
    keys = []
    for mode, values in _PROFILES.items():
        model = _centered(values)
        for root in roots:
            correlation = _total(model[i] * profile[(i + root) % 12] for i in _PCS)
            keys.append(dict(tonic=root, mode=mode, correlation=_rounded(correlation)))
    return sorted(keys, key=lambda k: -k["correlation"])


@dataclass
class _Layer:
    duration: list[float]
    attacks: list[float]
    endings: list[float]
    first: float = inf
    anchor: int = 0


def _measure(notes, start, end, ppq) -> _Layer:
    layer = _Layer([0] * 12, [0] * 12, [0] * 12)
    last = -inf
    for note in notes:
        if len(note) < 3 or (len(note) > 3 and note[3] == 0):
            continue
        pitch, on, off = note[:3]
        if not (_finite(pitch) and 0 <= pitch <= 127 and int(pitch) == pitch
                and _finite(on) and _finite(off)):
            continue
        span = min(off, end) - max(on, start)
        if span <= 0:
            continue
        pc = int(pitch) % 12
        layer.duration[pc] += span
        if on < layer.first:
            layer.first, layer.anchor = on, pc
        # A note crossing a boundary contributes duration without a new attack or release.
        if on >= start:
            beat = on / ppq
            layer.attacks[pc] += 1.5 if abs(beat - round(beat)) < 1 / 24 else 1
        if last <= off <= end:
            if off > last:
                layer.endings = [0] * 12
            layer.endings[pc] += 1
            last = off
    return layer


def _normalized(values):
    total = _total(values)
    return [x / total for x in values] if total else [0] * 12


def _weights(layers):
    weights, center = [0] * 12, [0] * 12
    for layer in layers:
        lengths = _normalized(layer.duration)
        onsets = _normalized(layer.attacks)
        finals = _normalized(layer.endings)
        # Limit the influence of pedal tones relative to more varied parts.
        reliability = min(1, sqrt(sum(bool(x) for x in lengths) / 4))
        for i in _PCS:
            weights[i] += reliability * (0.75 * lengths[i] + 0.25 * onsets[i])
            center[i] += reliability * (0.48 * lengths[i] + 0.34 * onsets[i] + 0.18 * finals[i])
    return _normalized(weights), center


def _candidates(root, present, importance, center, locked):
    candidates = []
    for mode, steps in _STEPS.items():
        scale = sorted((root + step) % 12 for step in steps)
        outside = [pc for pc in present if pc not in scale]
        missing = [pc for pc in scale if pc not in present]
        coverage = _total(importance[pc] for pc in scale)
        fit = 0.80 * coverage + 0.20 * (1 - len(outside) / len(present))
        score = fit if locked else 0.82 * fit + 0.18 * center[root] / max(center)
        candidates.append(dict(tonic=root, mode=mode, scale=scale, outside=outside,
                               missing=missing, coverage=_rounded(coverage), score=_rounded(score)))
    # Only compare tied modes of the same tonic, after rounding for display.
    for candidate in candidates:
        peers = [c for c in candidates if c["score"] == candidate["score"]]
        candidate["distinguishing"] = [
            pc for pc in candidate["missing"] if any(pc not in c["scale"] for c in peers)
        ]
    return candidates


def analyze_tonality(source, *, tonic: int | str | None = None, scope=None) -> dict:
    """Rank scales in the original key for MIDI input, a Score, a Motif or a library row.

    Optional scope keys are start (inclusive), end (exclusive) and tracks (names,
    track numbers or track/channel pairs). Use native ticks for MIDI and 12 steps
    per quarter for motifs. A locked tonic also returns all compatibleModes.
    """
    data = _input(source)
    tracks, start, end, ppq = _window(data, scope)
    if tonic is None:
        tonic = data.get("tonic")
    if tonic is not None:
        tonic = _tonic(tonic)
    layers = []
    for track in tracks:
        if not track.get("isDrum") and not track.get("percussion"):
            layer = _measure(track["notes"], start, end, ppq)
            if layer.first != inf:
                layers.append(layer)
    histogram = [_total(layer.duration[i] for layer in layers) for i in _PCS]
    present = [i for i in _PCS if histogram[i] > 0]
    profile = _centered(histogram)
    status = "limited" if len(present) < 5 else "ok"
    if profile is None:
        status = "flat" if present else "empty"
    result = dict(status=status, present=present, histogram=histogram, candidates=[], keys=[])
    if tonic is not None:
        result["compatibleModes"] = []
    if not present:
        return result

    # A real first pitch anchors stable tie ordering under transposition.
    anchor = min(layers, key=lambda layer: layer.first).anchor
    roots = [(i + anchor) % 12 for i in _PCS]
    if profile is not None and len(present) > 1:
        result["keys"] = _keys(profile, roots)
    elif tonic is None:
        return result
    importance, center = _weights(layers)
    for root in roots if tonic is None else [tonic]:
        result["candidates"].extend(_candidates(root, present, importance, center, tonic is not None))
    result["candidates"].sort(key=lambda c: -c["score"])
    if tonic is not None:
        result["compatibleModes"] = [c["mode"] for c in result["candidates"] if not c["outside"]]
    return result


def normalize_tonality(label, *, midi_hash: str | None = None) -> dict | None:
    """Validate a decision or browser export, retaining the original MIDI binding.

    A legacy mode becomes a one-element list. Without an explicit saved status
    a selection remains pending, even when it has a tonic and a mode.
    """
    if label is None:
        return None
    if not isinstance(label, Mapping):
        raise ValueError("tonality must be an object or None.")
    if label.get("schema") in ("mbti-tonality/1", "mbti-tonality/2") and "confirmed" in label:
        # The outer record may contain an unsaved draft different from the user's decision.
        if label["confirmed"] is not None:
            label = label["confirmed"]
            if not isinstance(label, Mapping):
                raise ValueError("Invalid saved tonality in the browser report.")
    tonic = label.get("tonic")
    if tonic is not None and (type(tonic) is not int or tonic not in _PCS):
        raise ValueError("Saved tonic must be an integer in 0..11.")
    single = label.get("mode")
    modes = label.get("modes", [single] if single is not None else [])
    if (not isinstance(modes, (list, tuple)) or any(m not in MODES for m in modes)
            or len(set(modes)) != len(modes)):
        raise ValueError("Expected distinct, supported tonality modes.")
    mode = modes[0] if len(modes) == 1 else None
    if "mode" in label and single != mode:
        raise ValueError("mode and modes disagree.")
    status = label.get("status", "pending")
    if (status not in ("confirmed", "partial", "pending", "later")
            or (tonic is None and (modes or status in ("confirmed", "partial")))
            or (status == "partial" and modes)):
        raise ValueError("Inconsistent tonality status, tonic and modes.")
    bound = label.get("midiHash")
    stale = label.get("stale", False)
    if type(stale) is not bool or (bound is not None and (not isinstance(bound, str) or not bound)):
        raise ValueError("Invalid tonality stale flag or midiHash.")
    if midi_hash is not None and bound is not None and bound != midi_hash:
        stale = True
    return dict(label, status=status, tonic=tonic, modes=[m for m in MODES if m in modes],
                mode=mode, midiHash=bound, stale=stale)


def confirm_tonality(source, tonic: int | str, modes=None, *, scope=None, midi_hash=None) -> dict:
    """Record a human choice. None accepts compatible modes, [] confirms only the tonic.

    Explicit modes may contain outside notes. The tonic need not occur in the input.
    """
    data = _input(source)
    tonic = _tonic(tonic)
    if modes is None:
        modes = analyze_tonality(data, tonic=tonic, scope=scope)["compatibleModes"]
    else:
        _window(data, scope)
        if isinstance(modes, str):
            modes = [modes]
    label = dict(status="confirmed", tonic=tonic, modes=modes,
                 midiHash=midi_hash if midi_hash is not None else data.get("midiHash"))
    if scope is not None:
        label["scope"] = deepcopy(dict(scope))
    return normalize_tonality(label, midi_hash=data.get("midiHash"))
