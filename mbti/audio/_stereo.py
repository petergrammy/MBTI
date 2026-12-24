"""Read padded stereo audio and measure its harmonic peaks at the source rate."""

from pathlib import Path

import numpy as np
import soundfile as sf
from scipy.fft import next_fast_len, rfft

from ._partials import DT, PADDING, PITCHES


def channels(source: Path, start: float, end: float) -> tuple[np.ndarray, int]:
    """Return left, right, mid and side views. A mono source has a silent side."""
    with sf.SoundFile(source) as f:
        if f.channels not in (1, 2):
            raise ValueError("Expected a mono or stereo recording.")
        rate = f.samplerate
        first = round((start - PADDING) * rate)
        last = round((end + PADDING) * rate)
        offset = max(0, first)
        f.seek(offset)
        audio = f.read(last - offset, always_2d=True, dtype="float32")
        if len(audio) != min(last, f.frames) - offset or not np.isfinite(audio).all():
            raise ValueError("Incomplete or non-finite audio in the selected window.")
        audio = np.pad(audio, ((max(0, -first), max(0, last - f.frames)), (0, 0)))
    left, right = audio[:, 0], audio[:, -1]
    return np.stack([left, right, (left + right) / 2, (left - right) / 2]), rate


def partial_levels(stereo, rate, frames):
    """Measure actual spectral peaks near each partial, separately from onset inference."""
    size = round(0.102 * rate)
    nfft = next_fast_len(rate // 2)
    harmonics = np.arange(1, 9)
    freqs = 440 * 2 ** ((np.arange(PITCHES)[:, None] - 69) / 12) * harmonics
    window = np.hanning(size).astype("float32")
    offsets = np.rint(np.arange(frames) * DT * rate).astype(int)
    padded = np.pad(stereo, ((0, 0), (size // 2, size)))
    windows = np.lib.stride_tricks.sliding_window_view(padded, size, axis=1)
    out = np.zeros((frames, PITCHES, len(harmonics)), "float32")
    for begin in range(0, frames, 32):
        block = windows[:, offsets[begin : begin + 32]] * window
        spectrum = np.abs(rfft(block, n=nfft)).mean(0)
        for j, values in enumerate(spectrum, begin):
            peaks = np.flatnonzero((values[1:-1] > values[:-2]) & (values[1:-1] >= values[2:])) + 1
            if len(peaks) < 2:
                continue
            hz = peaks * rate / nfft
            idx = np.searchsorted(hz, freqs).clip(1, len(hz) - 1)
            idx -= abs(hz[idx - 1] - freqs) < abs(hz[idx] - freqs)
            error = (hz[idx] - freqs) / np.hypot(4.6, 0.011 * freqs)
            out[j] = values[peaks[idx]] * np.exp(-0.5 * error**2)
            out[j][freqs > rate / 2] = 0
    return out
