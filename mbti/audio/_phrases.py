"""Rank four-bar candidates against other nonoverlapping phrases in a full song."""

import numpy as np
from scipy.ndimage import gaussian_filter1d

FPS = 25
MIDI_NOTES = 128


def tempo(beats: np.ndarray) -> float:
    # Prefer the dominant interbeat interval, then estimate its precise length
    # from many beat pairs spaced much farther apart.
    steps = np.diff(beats)
    times = np.arange(0.31, 1.04, 0.005)
    density = np.exp(-0.5 * ((steps[:, None] - times) / 0.025) ** 2).sum(0)
    dt = times[density.argmax()]
    for gap in [4, 8, 16, 32, 64]:
        estimates = (beats[gap:] - beats[:-gap]) / gap
        valid = estimates[abs(estimates / dt - 1) < max(0.006, 0.065 / gap)]
        if len(valid) >= max(10, 0.15 * len(beats)):
            dt = np.median(valid)
    bpm = 60 / dt
    if bpm < 82:
        bpm *= 2
    return round(bpm) if abs(bpm - round(bpm)) < 0.09 else bpm


def bar_starts(beats: np.ndarray, down: np.ndarray, bpm: float, duration: float) -> np.ndarray:
    """Fit a fixed beat interval to each downbeat with room for sixteen beats."""
    dt = 60 / bpm
    windows = []
    for anchor in down:
        if anchor + dt * 15.35 > duration:
            continue
        local = beats[(beats >= anchor - 0.12) & (beats <= anchor + dt * 16.3)]
        if len(local) < 6:
            continue
        indices = np.round((local - anchor) / dt)
        close = abs(local - anchor - dt * indices) < dt * 0.26
        if close.sum() < 6 or np.ptp(indices[close]) < 10:
            continue
        step, offset = np.polyfit(indices[close], local[close], 1)
        if abs(step / dt - 1) < 0.005:
            step = dt
            offset = np.median(local[close] - indices[close] * dt)
        start = max(0, offset)
        if start + step * 16 > duration:
            continue
        err = np.median(abs(local - (start + step * indices))) / step
        bar_times = start + np.arange(4) * step * 4
        down_ok = (np.min(abs(bar_times[:, None] - down), axis=1) < 0.085).mean()
        windows.append([start, step, err, down_ok])
    return np.asarray(windows).reshape(-1, 4).T


def normalize(x: np.ndarray) -> np.ndarray:
    return x / np.maximum(1e-7, np.linalg.norm(x, axis=-1, keepdims=True))


def profiles(data, start, step):
    # Use a center and a stereo-difference view to reduce the influence of
    # centered singing. Contrast narrow peaks against neighboring semitones.
    mid, side = data["mid"], data["side"]
    length = min(len(mid), len(side))
    x = mid[:length] + 2 * side[:length]
    sample_times = start[:, None] + step[:, None] * (np.arange(64) + 0.5) / 4
    indices = np.clip(np.rint(FPS * sample_times).astype(int), 0, length - 1)
    smooth = gaussian_filter1d(x, 1.25, axis=0)[indices]

    def view(lo, hi):
        block = smooth[:, :, lo:hi]
        peaks = np.maximum(0, block - 0.77 * gaussian_filter1d(block, 2.4, axis=2))
        energy = np.linalg.norm(peaks, axis=-1)
        level = np.mean(energy, axis=1)
        # Suppress weak frames without letting the loudest kick drive matching.
        x = peaks**0.8 / (energy[:, :, None] + 0.2 * np.median(energy) + 1e-7) ** 0.68
        base = np.median(x, axis=1, keepdims=True)
        component = normalize((x - 0.70 * base).reshape(len(x), -1))
        return component @ component.T, level

    if x.shape[1] == MIDI_NOTES:
        # Keep the crossover pitches shared by adjacent bands.
        bass, low_level = view(0, 49)
        midrange, mid_level = view(48, 81)
        upper, high_level = view(73, MIDI_NOTES)
    elif x.shape[1] == 76:
        # Earlier spectra started at MIDI pitch 25 and used a lower upper cutoff.
        bass, low_level = view(0, 24)
        midrange, mid_level = view(23, 56)
        upper, high_level = view(48, 72)
    else:
        raise ValueError(f"Unsupported pitch spectrum width: {x.shape[1]}")
    similarity = 0.19 * bass + 0.54 * midrange + 0.27 * upper
    return similarity, mid_level + 0.65 * high_level, low_level


def rank(data) -> list[dict[str, float]]:
    """Score full four-bar windows. The scores are relative to this recording."""
    beats, down = data["beats"], data["down"]
    if len(beats) < 6 or not len(down):
        return []
    start, step, err, support = bar_starts(beats, down, tempo(beats), float(data["duration"]))
    if not len(start):
        return []
    similarity, energy, low = profiles(data, start, step)
    difference = np.abs(start[:, None] - start)
    similarity[difference < 15.95 * np.maximum(step[:, None], step)] = -1
    # Similarity to several independent occurrences favors persistent riffs.
    best = np.sort(similarity, axis=1)[:, -4:]
    recur = 0.48 * best[:, -1] + 0.52 * best.mean(1)
    # A bass-only recording can have zero energy throughout both higher bands.
    reference = np.quantile(energy, 0.62)
    strength = np.minimum(1, energy / reference) if reference > 0 else (energy > 0).astype(float)
    bass = np.minimum(1, low / (np.quantile(low, 0.65) + 1e-6))
    # Favor phrase boundaries where an arrangement changes and the first
    # statement of a riff. Don't default to the start of every recording.
    first = 0.095 * np.exp(-start / 13) + 0.177 * ((start < 1.25) & (best[:, -1] > 0.65))
    starts = np.array([np.any(abs(t - down - 16 * dt) < 0.10) for t, dt in zip(start, step)])
    score = (
        recur
        + first
        + 0.08 * strength
        + 0.025 * bass
        + 0.055 * support
        - 1.1 * err
        - 0.14 * (strength < 0.43)
        - 0.03 * (~starts & (start > 12))
    )
    # Preserve the demo's tie order and its candidate-specific overlap test.
    ordered = np.argsort(-score)
    result = []
    for i in ordered:
        if any(abs(start[i] - r["start"]) < 15.95 * step[i] for r in result):
            continue
        j = np.argmax(similarity[i])
        result.append(
            dict(
                start=float(start[i]),
                end=float(start[i] + 16 * step[i]),
                bpm=float(60 / step[i]),
                error=float(err[i]),
                bars=float(support[i]),
                other=float(start[j]),
                similarity=float(similarity[i, j]),
                score=float(score[i]),
                strength=float(strength[i]),
                bass=float(bass[i]),
            )
        )
    return result
