"""Cross-check note estimates against actual spectral peaks in each isolated stem."""

import numpy as np
from scipy.fft import rfft
from scipy.ndimage import gaussian_filter1d

from ..motif import GRID as GRID
from ..motif import STEPS

LENGTH = STEPS
AUDIO_RATE = 11025  # Reference rate for the frame spacing and analysis windows.
DT = 128 / AUDIO_RATE
PADDING = 0.65
PITCHES = 128


def waveform(data, bass=False):
    index = 0 if bass else 1
    if "native_waves" in data:
        return data["native_waves"][index], int(data["native_rate"])
    return data["waves"][index], AUDIO_RATE


def measure(data, bass=False):
    signal, rate = waveform(data, bass)
    return peaks(signal, bass=bass, sample_rate=rate)


def peaks(audio, bass=False, sample_rate=AUDIO_RATE):
    # Scale the window, hop and FFT together so old and new measurements
    # refer to the same instants. Keep the whole spectrum for both stems.
    size, nfft = (2688, 4096) if bass else (1408, 2048)
    scale = sample_rate / AUDIO_RATE
    size, nfft = round(size * scale), round(nfft * scale)
    padded = np.pad(audio, size // 2)
    windows = np.lib.stride_tricks.sliding_window_view(padded, size)[:: round(sample_rate * DT)]
    x = np.abs(rfft(windows * np.hanning(size).astype("float32"), n=nfft))
    is_peak = (x[:, 1:-1] > x[:, 2:]) & (x[:, 1:-1] >= x[:, :-2])
    t, j = np.where(is_peak & (x[:, 1:-1] > x.max() * 0.007))
    a, b, c = (np.log(x[t, j + i] + 1e-10) for i in range(3))
    k = (j + 1) + 0.5 * (a - c) / (a - 2 * b + c - 1e-8)
    pitch = 69 + 12 * np.log2(k * sample_rate / nfft / 440)
    return t, pitch, x[t, j + 1], len(windows)


def tuning(measurements):
    _, p, a, _ = measurements
    weights = a**1.5
    v = np.sum(np.exp(2j * np.pi * p) * weights) / (weights.sum() + 1e-8)
    shift = np.angle(v) / (2 * np.pi)
    if shift < -0.47:
        shift += 1
    return float(shift) if abs(v) > 0.18 else 0.0


def activity(measurements, shift, frames):
    t, pitch, amp, _ = measurements
    notes = np.rint(pitch - shift).astype(int)
    ok = (notes >= 0) & (notes < PITCHES) & (t < frames)
    mag = np.zeros((frames, PITCHES), "float32")
    np.maximum.at(mag, (t[ok], notes[ok]), amp[ok])
    return gaussian_filter1d(mag, 1.6, axis=0)
