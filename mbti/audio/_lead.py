"""Estimate a single upper voice from a padded stereo clip, without a guide MIDI."""

from dataclasses import dataclass
from pathlib import Path

import numpy as np
import soxr
from scipy.ndimage import gaussian_filter1d, maximum_filter1d

from ._attacks import observe, transient_curve
from ._partials import DT, GRID, LENGTH, PADDING, PITCHES, peaks, tuning
from ._stereo import channels, partial_levels

SHORT_THRESHOLD = 0.20
STEM_RATE = 44100
# Integer multiples 2...8, rounded to nearest semitones.
HARMONICS = tuple(round(12 * np.log2(order)) for order in range(2, 9))


@dataclass
class Evidence:
    """Frame times in grid steps and pitch scores indexed by absolute MIDI pitch."""

    audio: np.ndarray
    rate: int
    bpm: float
    time: np.ndarray
    stereo: np.ndarray
    stem: np.ndarray
    mix_partials: np.ndarray
    stem_partials: np.ndarray
    rms: np.ndarray
    stem_audio: np.ndarray


def measure(views: np.ndarray, rate: int, bpm: float, models, separation=None) -> Evidence:
    """Combine native-rate stereo evidence with the isolated accompaniment."""
    stereo = views[:2]
    if separation is None:
        separated, rms = models.separate(soxr.resample(stereo.T.copy(), rate, STEM_RATE))
        stem = models.transcriber.notes(separated[2], STEM_RATE)
    else:
        separated, rms, stem = separation
    predictions = np.stack([models.transcriber.notes(ch, rate) for ch in views])
    frames = min(predictions.shape[2], stem.shape[1])
    return Evidence(
        views,
        rate,
        bpm,
        (np.arange(frames) * DT - PADDING) * bpm * GRID / 60,
        predictions[:, :, :frames],
        stem[:, :frames],
        partial_levels(stereo, rate, frames),
        partial_levels(separated[2:3], STEM_RATE, frames),
        rms,
        separated[2],
    )


@dataclass(frozen=True)
class Attack:
    step: int
    pitch: int
    onset: float
    peak: float
    growth: float
    overtone: float
    score: float


def tuned_envelopes(wave, frames):
    """Follow the actual tuning of a ringing string, including its upper partials."""
    spectrum = peaks(wave, sample_rate=STEM_RATE)
    ix, pitches, amplitudes, _ = spectrum
    shift = tuning(spectrum)
    out = np.zeros((frames, PITCHES, 8), dtype=np.float32)
    for order in range(1, 9):
        centers = pitches - 12 * np.log2(order) - shift
        nearest = np.rint(centers).astype(int)
        valid = (
            (abs(centers - nearest) <= 0.38) & (nearest >= 0) & (nearest < PITCHES) & (ix < frames)
        )
        np.maximum.at(out[:, :, order - 1], (ix[valid], nearest[valid]), amplitudes[valid])
    return gaussian_filter1d(out, 1.2, axis=0)


def unit_scale(energy, inside):
    return energy / max(float(energy[inside, :, 0].max()), 1e-7)


class Resonance:
    """Compare the rise of individual partials against the preceding sound."""

    def __init__(self, data: Evidence):
        self.t = t = data.time
        inside = (t >= 0) & (t < LENGTH)
        drums, bass, other, vocal = data.rms
        # With loud drums, bass or voice, the stem is the more reliable pitch view.
        spill = np.linalg.norm([drums, bass, vocal]) / max(other, 1e-7)
        self.isolation = w = float(np.clip((spill - 0.15) / 0.85, 0, 1))
        self.power = (1 - w) * unit_scale(data.mix_partials, inside) + w * unit_scale(
            data.stem_partials, inside
        )
        self.frame, onset = (1 - w) * data.stereo.max(0) + w * data.stem
        self.onsets = np.where(onset == maximum_filter1d(onset, 11, axis=0), onset, 0)
        self.views = data.stereo[:, 1]
        self.positions, changes = transient_curve(data.audio[:2], data.rate, data.bpm)
        region = (self.positions >= -1) & (self.positions < LENGTH)
        self.flux = changes / max(1e-7, changes[region].max())
        self.seconds = 60 / (GRID * data.bpm)
        # A repeatedly audible ridge can disambiguate quieter attacks.
        self.presence = ((self.frame[inside] > 0.5) & (self.power[inside, :, 0] > 0.1)).mean(0)
        self.envelope = gaussian_filter1d(self.power, 1.2, axis=0)
        self.tuned = tuned_envelopes(data.stem_audio, len(t)) if w > 0.5 else None

    def group(self, k: int) -> list[Attack]:
        """One sixteenth-note neighbourhood, preserving the measured attack time."""
        t = self.t
        near = (t >= k - 1.5) & (t < k + 1.5)
        after = (t >= k - 0.4) & (t < k + 2.4)
        before = (t >= k - 2.7) & (t < k - 0.6)
        attack = self.onsets[near].max(0)
        active = self.frame[(t >= k - 0.5) & (t < k + 2.7)].max(0)
        views = (self.views[:, near].max(1) > 0.55).sum(0)
        old = self.power[before].mean(0)
        peak = self.power[after].max(0)
        rise = np.maximum(0, peak - old)
        pulse = self.flux[abs(self.positions - k) < 1.05].max()
        w = self.isolation
        result = []
        for p in np.flatnonzero(attack > 0.38):
            a, f, votes = attack[p], active[p], views[p]
            level = peak[p, 0]
            fresh = rise[p, 0] / max(1e-7, level)
            extra = rise[p, 1:].max()
            # A weak fundamental can still be confirmed by independently rising
            # harmonics. Require confirmation in the actual mix as well.
            audible = level >= 0.095 or (level > 0.012 and extra > 0.015 and w > 0.5)
            rising = fresh >= 0.40 - 0.10 * w
            bright = f > 0.62 - 0.20 * w and extra > 0.10 - 0.08 * w
            supported = (
                a >= 0.65 and f >= 0.42 and votes >= 2 and audible and (rising or bright)
            )

            # A persistent ridge in an exposed instrument can be masked in
            # the pitch model. Require a new rise plus an independent cue.
            recurrent = w < 0.5 and level >= 0.16 and self.presence[p] >= 0.08
            strong_rise = fresh > 0.48 and rise[p, 0] > 0.16
            pitched = f > 0.60 and fresh > 0.30 and ((a > 0.55 and extra > 0.02) or strong_rise)
            percussive = pulse > 0.50 and a > 0.58 and fresh > 0.43 and extra > 0.055
            clear = recurrent and (pitched or percussive)
            if not (supported or clear):
                continue
            # Stronger evidence at an integer submultiple can explain a
            # weak upper component without a second independent attack.
            parents = [p - shift for shift in HARMONICS if p >= shift]
            if f < 0.55 and any(attack[q] > 0.7 and rise[q, 0] > 0.035 for q in parents):
                continue
            raw = t[near][self.onsets[near, p].argmax()]
            step = max(0, round(float(raw)))
            if (k % GRID == 0 and pulse > 0.4) or k == 0:
                step = k
            score = 0.50 * a + 0.35 * f + 0.10 * fresh + 0.05 * min(1, extra / 0.08)
            result.append(Attack(step, int(p), a, level, fresh, extra, score))
        return result

    def follow(self) -> list[Attack]:
        path = []
        for k in range(0, LENGTH, 3):
            group = [a for a in self.group(k) if not self.reject(path, a)]
            if not group:
                continue
            best = max(a.score for a in group)
            # Prefer the upper voice only among comparably strong attacks.
            choices = [a for a in group if a.score >= best - 0.16]
            loudest = max(a.peak for a in choices)
            if self.isolation < 0.5:
                choices = [a for a in choices if a.peak >= 0.30 * loudest]
            path.append(max(choices, key=lambda a: a.pitch))
        return path

    def reject(self, path: list[Attack], event: Attack) -> str | None:
        """Allow silence and sustained notes instead of forcing a new pitch."""
        if not path:
            return None
        last = path[-1]
        distance = event.step - last.step
        if distance < 2:
            return "simultaneous"
        if last.pitch == event.pitch:
            if event.growth < 0.50 and event.overtone < 0.06:
                return "swell"
            if distance * self.seconds < 0.14 or event.growth < 0.36:
                return "tail"
            trough = self.envelope[
                (self.t > last.step) & (self.t < event.step), event.pitch, 0
            ].min()
            if event.peak < 1.5 * trough:
                return "tail"
        if distance * self.seconds < 0.14 and event.growth < 0.4 and event.onset < 0.7:
            return "overlap"
        if last.pitch - event.pitch > 8:
            window = (self.t >= event.step - 1.6) & (self.t < event.step + 0.4)
            held = self.envelope[window, last.pitch, :2].max()
            if held > 0.28 * last.peak:
                return "lower"
        return None

    def notes(self, path: list[Attack]) -> list[list[int]]:
        result = []
        for index, event in enumerate(path):
            start, pitch = event.step, event.pitch
            end = path[index + 1].step if index + 1 < len(path) else LENGTH
            region = (self.t >= start) & (self.t < end)
            values = self.envelope[region, pitch]
            times = self.t[region]
            magnitude = np.linalg.norm(values[:, :2], axis=1)
            if self.tuned is not None:
                # Track the strongest newly excited partial and the octave,
                # which often remains audible when the attack has died out.
                previous = (self.t >= start - 2) & (self.t < start - 0.5)
                before = self.tuned[previous, pitch].mean(0)
                trace = self.tuned[region, pitch]
                delta = trace[times < start + 2].max(0) - before
                dominant = int(delta.argmax())
                if delta.max() > 0:
                    magnitude = np.hypot(trace[:, dominant], trace[:, 1])

            attack = int(magnitude[times < start + 3].argmax())
            quiet = magnitude[attack:] < (0.27 - 0.08 * self.isolation) * magnitude[attack]
            hold = round(0.065 / DT)
            drops = np.flatnonzero(
                np.convolve(quiet.astype(int), np.ones(hold), "valid") == hold
            )
            if drops.size:
                end = min(end, max(start + 1, round(float(times[attack + drops[0]]))))
            velocity = round(32 + 68 * float(event.onset))
            result.append([pitch, start, end, velocity])
        return result


def contrast_ratio(data: Evidence) -> float | None:
    """Ratio of quiet to loud spectral peaks within the excerpt."""

    inside = (data.time >= 0) & (data.time < LENGTH)
    max_peak = data.mix_partials[inside, :, 0].max(1)
    floor, typical = np.quantile(max_peak, [0.20, 0.90])
    if typical <= 1e-7:
        return None
    return float(floor / typical)


def infer(source: Path, start: float, end: float, bpm: float, models, *, separation=None) -> dict:
    """Transcribe one four-bar window. An empty Top means no supported attacks.

    If Root was already measured, reuse its stems, RMS levels and raw pitch
    scores for the accompaniment from this same padded window.
    """
    views, rate = channels(source, start, end)
    data = measure(views, rate, bpm, models, separation)
    contrast = contrast_ratio(data)
    if contrast is None:
        return dict(top=[], detector="silent", quiet_to_loud=None)
    # For sharply separated chords, the gaps between attacks provide a
    # reliable reference level. Otherwise trace the sound through its decay.
    if contrast < SHORT_THRESHOLD:
        detector = "short"
        notes, _ = observe(
            data.audio, data.rate, data.bpm, data.stereo, data.mix_partials, data.time
        )
    else:
        detector = "sustained"
        tracker = Resonance(data)
        notes = tracker.notes(tracker.follow())
    return dict(top=notes, detector=detector, quiet_to_loud=contrast)
