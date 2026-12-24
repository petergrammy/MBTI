"""Detect separated short attacks using stereo onsets and spectral changes."""

import numpy as np
from scipy.fft import rfft
from scipy.ndimage import gaussian_filter1d, maximum_filter1d

from ._partials import GRID, LENGTH, PADDING


def transient_curve(stereo, rate, bpm):
    """Measure positive spectral changes in short windows to ignore ringing tails."""
    size = round(0.043 * rate)
    hop = round(0.005 * rate)
    windows = np.lib.stride_tricks.sliding_window_view(stereo, size, axis=1)[:, ::hop]
    peaks = np.abs(rfft(windows * np.hanning(size).astype("float32"))).mean(0)
    rise = np.maximum(0, np.diff(peaks**0.6, axis=0)).sum(-1)
    steps = ((np.arange(len(rise)) * hop + size / 2) / rate - PADDING) * bpm / 60 * GRID
    return steps, rise


def observe(views, rate, bpm, predictions, partials, t):
    """Check sixteenth-note attacks against the preceding chord and its decay."""
    frame, onset = predictions[:, 0], predictions[:, 1]
    onset = np.where(onset == maximum_filter1d(onset, 11, axis=1), onset, 0)
    fundamental = partials[:, :, 0]
    amplitude = gaussian_filter1d(np.linalg.norm(partials[:, :, :3], axis=2), 1, axis=0)
    positions, changes = transient_curve(views[:2], rate, bpm)
    scale = changes[(positions >= -1) & (positions < LENGTH)].max()
    reference = fundamental[(t >= 0) & (t < LENGTH)].max()
    events = []
    for k in range(0, LENGTH, 3):
        pulse = changes[abs(positions - k) < 1.05].max() / scale
        strength = onset[:, abs(t - k) <= 1.5].max((0, 1))
        confidence = frame[:, (t >= k) & (t < k + 3)].max((0, 1))
        energy = fundamental[(t >= k - 0.65) & (t < k + 2.4)].max(0)
        previous = fundamental[(t >= k - 2.5) & (t < k - 0.5)]
        before = previous.min(0)
        contrast = 1 - before / np.maximum(energy, 1e-5)
        # Permit a new independent pitch to enter softly over the old chord.
        fresh = (pulse > 0.21) | (
            (contrast > 0.78)
            & (confidence > 0.57)
            & (energy > reference * 0.3)
            & (previous.max(0) < 0.62 * energy)
        )
        candidates = (
            (strength > 0.55)
            & (confidence > 0.30)
            & (energy > reference * 0.09)
            & (energy > 0.24 * energy.max())
            & fresh
        )
        # A broad pulse in the mix can occur while this particular pitch
        # is still fading. Suppress that retrigger before testing octaves.
        if events and events[-1][0] == k - 3:
            p = events[-1][1]
            if pulse <= 0.21 or (energy[p] < previous[:, p].max() and contrast[p] < 0.45):
                candidates[p] = False
        audible = []
        for p in np.flatnonzero(candidates):
            if (
                p >= 12
                and candidates[p - 12]
                and (
                    (confidence[p - 12] > confidence[p] and energy[p - 12] > 1.25 * energy[p])
                    or strength[p - 12] > strength[p] + 0.18
                )
            ):
                continue
            audible.append(int(p))
        if not audible:
            continue
        # Pick the highest independently supported attack, ignoring weak
        # echoes if a better supported neighbour starts at the same time.
        scores = 0.45 * strength + 0.55 * confidence
        limit = max(scores[p] for p in audible) - 0.155
        pitch = max(p for p in audible if scores[p] >= limit)
        events.append((k, pitch, float(scores[pitch])))
    notes = []
    for i, (start, pitch, confidence) in enumerate(events):
        stop = events[i + 1][0] if i + 1 < len(events) else LENGTH
        mask = (t >= start) & (t < stop)
        level = amplitude[mask, pitch]
        peak = int(np.argmax(level[: max(1, int(3 / (t[1] - t[0])))]))
        below = level[peak:] < 0.32 * level[peak]
        lost = np.flatnonzero(np.convolve(below.astype(int), np.ones(4, int), "valid") == 4)
        end = round(float(t[mask][peak + lost[0]])) if len(lost) else stop
        notes.append([pitch, start, min(stop, max(start + 1, end)), round(38 + 68 * confidence)])
    return notes, amplitude
