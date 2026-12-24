"""Measure a four-bar Root line and the accompanying notes used to rank a window."""

from dataclasses import dataclass
from pathlib import Path

import numpy as np
import soxr
from scipy.ndimage import gaussian_filter1d, maximum_filter1d

from ._models import SR, Models, Transcriber
from ._partials import DT, GRID, LENGTH, PADDING, activity, peaks, tuning
from ._stereo import channels

Separation = tuple[np.ndarray, np.ndarray, np.ndarray]


@dataclass
class Note:
    pitch: int
    start: int
    end: int
    power: float


def separate_window(source: Path, start: float, end: float, models: Models) -> Separation:
    """Retain the uncorrected accompaniment scores for the lead detector too."""
    views, rate = channels(source, start, end)
    stereo = views[:2].T.copy()
    if rate != SR:
        stereo = soxr.resample(stereo, rate, SR)
    stems, rms = models.separate(stereo)
    upper = models.transcriber.notes(stems[2], SR)
    return stems, rms, upper


def estimate(raw: np.ndarray, audio: np.ndarray, offset: float, model: Transcriber) -> np.ndarray:
    """Compensate for detuning, then return scores on the original time grid."""
    if abs(offset) < 0.21 or not raw.any():
        return raw
    ratio = 2 ** (offset / 12)
    tuned = model.notes(audio, SR / ratio)
    idx = np.minimum(tuned.shape[1] - 1, np.rint(np.arange(raw.shape[1]) * ratio).astype(int))
    return tuned[:, idx]


def tick(frame, bpm, onset=False):
    position = (frame * DT - PADDING) * bpm / 60 * GRID
    near = round(position / 3) * 3
    # Keep triplets when an attack sits nearer the triplet grid. Favor
    # straight sixteenths for small deviations caused by attack detection.
    if onset and abs(near - position) < 1.10:
        return int(near)
    return round(position)


def release(frame, amplitude, start):
    """Stop when both the pitch salience and measured peak have decayed."""
    floor = max(0.19, min(0.33, float(frame[start : start + 8].max()) * 0.48))
    level = amplitude[start : start + 9].max() * 0.14
    length = min(360, len(frame) - start)
    mask = (frame[start : start + length] >= floor) & (amplitude[start : start + length] > level)
    weak = np.convolve((~mask).astype(int), np.ones(6, int), "valid")
    fallen = np.flatnonzero(weak == 6)
    return start + (int(fallen[0]) if len(fallen) else length)


def upper_notes(scores, bpm, measurements, offset):
    frames, onsets = scores
    mag = activity(measurements, offset, len(frames))
    ref = max(np.quantile(mag.max(axis=1), 0.83), 1e-6)
    # Candidate attacks require a local maximum and energy at that actual
    # frequency. Penalize echoes of notes already sustained.
    peaks_at = (maximum_filter1d(onsets, size=11, axis=0) == onsets) & (onsets >= 0.39)
    candidates = {}
    for j, p in zip(*np.where(peaks_at)):
        k = tick(j, bpm, True)
        if not -2 <= k < LENGTH:
            continue
        k = max(0, k)
        signal = mag[:, p]
        high = float(signal[j : j + 10].max() / ref)
        if high < 0.045:
            continue
        onset = float(onsets[j, p])
        frame = float(frames[j : j + 8, p].mean())
        prev = float(frames[j - 7 : j - 2, p].mean())
        attack = float(signal[j - 7 : j - 2].mean() / ref)
        if frame < 0.17 or (frame < 0.23 and onset < 0.53):
            continue
        strength = 0.51 * onset + 0.33 * frame + 0.16 * min(1, high**0.55)
        if prev > 0.26 and high < 1.16 * attack and onset < 0.72:
            strength -= 0.12
        if strength < 0.405 and not (frame > 0.27 and onset > 0.42 and high > 0.085):
            continue
        end = tick(release(frames[:, p], signal, j), bpm)
        if end - k < 2:
            if high < 0.20 or onset < 0.6:
                continue
            end = k + 2
        note = Note(int(p), k, min(end, LENGTH), strength)
        candidates.setdefault(k, []).append(note)
    result = []
    for k, attacks in sorted(candidates.items()):
        attacks.sort(key=lambda a: -a.power)
        kept = []
        for n in attacks:
            if n.power < 0.57 * attacks[0].power:
                continue
            if any(abs(n.pitch - a.pitch) <= 1 for a in kept):
                continue
            if any(n.pitch - a.pitch in (12, 19, 24) and n.power < 0.80 * a.power for a in kept):
                continue
            if any(a.pitch - n.pitch in (12, 19, 24) and n.power < 0.67 * a.power for a in kept):
                continue
            kept.append(n)
            if len(kept) >= 5:
                break
        result.extend(kept)
    return result


def clean(notes, mono=False):
    ordered = sorted(notes, key=lambda n: (n.start, -n.power))
    last = {}
    out = []
    for n in ordered:
        key = 0 if mono else n.pitch
        prev = last.get(key)
        if prev and n.start - prev.start < 2:
            if prev.power >= n.power:
                continue
            out.remove(prev)
        last[key] = n
        out.append(n)
    last.clear()
    for n in out:
        key = 0 if mono else n.pitch
        if key in last:
            last[key].end = min(last[key].end, n.start)
        last[key] = n
    return out


def isolated_bass(scores, audio, bpm, offset):
    frames, onsets = scores
    spectrum = peaks(audio, bass=True, sample_rate=SR)
    mag = activity(spectrum, offset, len(frames))
    # A strong 2nd/3rd harmonic and an audible fundamental can indicate
    # the lower pitch even if an overtone is louder.
    extended = np.pad(mag, ((0, 0), (0, 19)))
    harmonics = 0.48 * extended[:, 12:-7] + 0.26 * extended[:, 19:]
    evidence = (mag + np.minimum(mag, harmonics)) * (0.62 + frames)
    evidence = gaussian_filter1d(evidence, 2, axis=0)
    # Continuity costs suppress brief switches to overtones or neighboring
    # bins during a single bass hit. The last state represents silence.
    volume = evidence.max(1)
    reference = max(np.quantile(volume, 0.87), volume.max() * 0.28, 1e-6)
    normalized = evidence / np.maximum(volume[:, None], 0.25 * reference)
    emission = np.sqrt(normalized) * np.minimum(1, volume[:, None] / (0.28 * reference))
    silence = np.clip(1.1 - volume / reference * 2, 0.03, 0.98)
    state = np.column_stack([emission, silence])
    count = state.shape[1]
    penalty = np.full((count, count), 5.0)
    penalty[-1, :] = penalty[:, -1] = 3.2
    np.fill_diagonal(penalty, 0)
    score = state[0]
    trace = np.zeros_like(state, dtype=int)
    for t in range(1, len(state)):
        options = score[:, None] - penalty
        trace[t] = options.argmax(axis=0)
        score = options.max(axis=0) + state[t]
    pitch = np.zeros(len(state), int)
    pitch[-1] = score.argmax()
    for t in range(len(state) - 1, 0, -1):
        pitch[t - 1] = trace[t, pitch[t]]
    pitch[pitch == count - 1] = -1
    boundaries = np.r_[0, np.flatnonzero(np.diff(pitch)) + 1, len(pitch)]
    notes = []
    for a, b in zip(boundaries, boundaries[1:]):
        p = pitch[a]
        if p == -1 or b - a < 8:
            continue
        energy = float(evidence[a:b, p].mean() / reference)
        if energy < 0.155 or (energy < 0.32 and frames[a:b, p].max() < 0.27):
            continue
        # Repeated bass attacks can be separated by a dip or a new onset.
        o = onsets[:, p]
        attacks = np.flatnonzero((maximum_filter1d(o, 13) == o) & (o > 0.42))
        starts = [a]
        for j in attacks[(attacks > a + 9) & (attacks < b - 7)]:
            before = np.min(volume[j - 7 : j])
            after = np.max(volume[j : j + 8])
            if (after > 1.62 * before or o[j] > 0.66) and j - starts[-1] > 11:
                starts.append(j)
        for left, right in zip(starts, starts[1:] + [b]):
            # Slide back to the measured leading edge of this attack when
            # the bass initially bent up/down into its stable pitch.
            first = left
            while (
                first > max(1, left - 7)
                and left == a
                and volume[first - 1] > 0.14 * reference
                and pitch[first - 1] == -1
            ):
                first -= 1
            onset = tick(first, bpm, True)
            end = min(tick(right, bpm), LENGTH)
            if onset < -1 and end < 2:
                continue
            onset = max(0, onset)
            if end - onset >= 2:
                notes.append(Note(int(p), onset, end, min(0.91, 0.36 + 0.34 * energy)))
    return clean(notes, mono=True)


def low_voice(notes):
    # No independent bass part in some intros. Retain the actual lowest
    # attacks of the accompaniment and leave the intervening rests intact.
    roots = []
    for k in sorted(set(n.start for n in notes)):
        now = [n for n in notes if n.start == k]
        lo = min(now, key=lambda n: n.pitch)
        vicinity = [
            n
            for n in notes
            if abs(n.start - k) < GRID * 1.8 or (n.start // 48 == k // 48 and n.start < k)
        ]
        if k % (GRID * 2) == 0 and lo.pitch <= min(x.pitch for x in vicinity) + 4:
            roots.append(lo)
        elif lo.pitch <= min(x.pitch for x in vicinity) + 2 and lo.power > 0.54:
            roots.append(lo)
    if not roots and len(notes) > 1:
        roots.append(min(notes, key=lambda n: n.pitch))
    return clean(roots, mono=True)


def foreground(notes):
    """Keep distinct attacks and salient chord tones, pruning octave bleed."""
    if not notes:
        return []
    power = np.array([n.power for n in notes])
    strong = np.quantile(power, 0.8)
    cutoff = float(np.clip(strong * 0.77, 0.434, 0.565))
    # Estimate whether this part consistently subdivides in twos or threes.
    active = np.array([n.start for n in notes if n.power >= cutoff])
    if not len(active):
        return []
    regular = np.mean(active % 3 == 0) > 0.77
    on_eighths = np.mean(active % 6 == 0) > 0.76
    chosen = []
    for n in notes:
        if regular:
            n.start = round(n.start / 3) * 3
        if n.start >= LENGTH or n.start >= n.end:
            continue
        at_time = [a for a in notes if abs(a.start - n.start) <= 1]
        loud = max(a.power for a in at_time)
        minimum = max(cutoff, loud * 0.69)
        if not n.start % GRID:
            minimum -= 0.033
        if n.start % 6 == 0 and any(
            a.pitch == n.pitch and abs(a.start - n.start) in {48, 96} and a.power > cutoff
            for a in notes
        ):
            minimum -= 0.038
        if on_eighths and n.start % 6:
            minimum += 0.105
        if n.start % 3 and n.start % 4:
            minimum += 0.045
        # Strong repeated chords survive the same criterion as melody notes.
        if n.power < minimum:
            continue
        chosen.append(n)

    return chosen


def prune_octaves(top):
    selected = []

    # Use the register that clearly repeats in the same part when two
    # simultaneous octaves could be a fundamental and its harmonic.
    def priority(n):
        same = sum(m.pitch == n.pitch for m in top if abs(m.start - n.start) <= 48)
        # Discount a possible harmonic only when a simultaneous candidate
        # supports its fundamental. A lone high note carries no penalty.
        octave = max(
            (
                n.pitch - m.pitch
                for m in top
                if m.start == n.start and n.pitch - m.pitch in (12, 24)
            ),
            default=0,
        )
        return n.power + 0.023 * min(same, 7) - 0.005 * octave

    for n in sorted(top, key=priority, reverse=True):
        if any(n.start == m.start and abs(n.pitch - m.pitch) in (12, 24) for m in selected):
            continue
        selected.append(n)
    return clean(selected)


def attacks(notes: list[Note]) -> list[list[int]]:
    return [
        [int(n.pitch), int(n.start), int(n.end), int(np.clip(round(27 + 81 * n.power), 42, 109))]
        for n in notes
    ]


def infer_root(
    source: Path,
    start: float,
    end: float,
    bpm: float,
    models: Models,
    *,
    separation: Separation | None = None,
) -> dict:
    """Extract Root, falling back to observed low attacks in the accompaniment.

    Use the same padded window for both detectors. The polyphonic upper draft
    supplies ranking features before the separate lead detector selects Top.
    """
    if separation is None:
        separation = separate_window(source, start, end, models)
    stems, rms, upper = separation
    measurements = peaks(stems[2], sample_rate=SR)
    shift = tuning(measurements)
    scores = estimate(upper, stems[2], shift, models.transcriber)
    raw = upper_notes(scores, bpm, measurements, shift)
    top = foreground(raw)

    # Ignore residual bleed in a nearly silent bass stem.
    roots = []
    if rms[1] > 0.043 * rms[2]:
        bass = models.transcriber.notes(stems[1], SR)
        if bass.any():
            scores = estimate(bass, stems[1], shift, models.transcriber)
            roots = isolated_bass(scores, stems[1], bpm, shift)

    kind = "bass"
    if not roots or (sum(n.end - n.start for n in roots) < 10 and rms[1] < 0.3 * rms[2]):
        # A quieter low part may still be well supported at half-bar boundaries.
        candidates = top + [
            n
            for n in raw
            if n not in top and n.start % 24 == 0 and n.power >= 0.36 and n.end > n.start
        ]
        roots = low_voice(candidates)
        kind = "lower voice"

    top = prune_octaves(
        [
            n
            for n in top
            if not any(n.pitch == a.pitch and abs(n.start - a.start) < 3 for a in roots)
        ]
    )
    drums, _, other, vocals = rms.tolist()
    low = [n.pitch for n in roots]
    return {
        "root": attacks(roots),
        "root_source": kind,
        "upper": attacks(top),
        "salience": float(np.mean([n.power for n in top])) if top else 0.0,
        "other_level": other,
        "clarity": other / (other + 0.5 * (vocals + drums) + 1e-8),
        "coverage": len({n.start // 48 for n in top}),
        "jump": int(max(abs(np.diff(low)), default=0)),
        "short": sum(n.end - n.start <= 2 for n in top) / max(1, len(top)),
        "cents": round(100 * shift),
    }


def rank_candidate(segment: dict, bass: dict) -> float:
    """Score the measured window using the frozen selection heuristics."""
    root = bass["root"]
    top = bass["upper"]
    return float(
        segment["score"] * 0.46
        + bass["salience"] * 0.91
        + bass["clarity"] * 0.095
        + 0.018 * (bass["root_source"] == "bass")
        + 0.022 * bass["coverage"]
        - 0.14 * (bass["coverage"] < 4)
        - 0.065 * (bass["short"] > 0.33)
        - 0.17 * (len(root) < 3 and sum(n[2] - n[1] for n in root) < 48)
        - 0.11 * (len(top) < 10)
        - 0.08 * (len(top) > 100)
        - 0.0012 * max(0, len(top) - 64)
        - 0.04 * (len(root) > 28)
        - 0.05 * (bass["other_level"] < 0.033)
        - 0.05 * (segment["error"] > 0.045)
        - 5 * (not root or not top)
    )
