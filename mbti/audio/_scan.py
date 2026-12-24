"""Decode full recordings, track downbeats, and retain pitch spectra for phrase search."""

import inspect
from functools import cache
from pathlib import Path

import numpy as np
import soundfile as sf
import soxr
from scipy.fft import rfft
from scipy.sparse import csr_matrix

from ._phrases import FPS, MIDI_NOTES, rank

SR = 44100
TRACKER_SR = 22050
FRAME = 8192
NFFT = 2 * FRAME


@cache
def pitch_filters() -> csr_matrix:
    """One magnitude filter per MIDI pitch. DC has no pitch."""
    freq = np.fft.rfftfreq(NFFT, 1 / SR)[1:]
    pitch = 69 + 12 * np.log2(freq / 440)
    # Wider filters in semitones account for limited bass resolution.
    width = np.maximum(0.46, 30 / freq)
    delta = (pitch - np.arange(MIDI_NOTES)[:, None]) / width
    weights = np.exp(-0.5 * delta**2)
    weights /= weights.sum(axis=1, keepdims=True)
    return csr_matrix(weights.astype("float32"))


def spectrum(x: np.ndarray) -> np.ndarray:
    """Return 25 frames per second, with columns indexed by MIDI pitch 0–127."""
    filters = pitch_filters()
    window = np.hanning(FRAME).astype("float32")
    y = np.pad(x, FRAME // 2)
    z = np.lib.stride_tricks.sliding_window_view(y, FRAME)[:: SR // FPS]
    out = []
    for start in range(0, len(z), 512):
        mag = np.abs(rfft(z[start : start + 512] * window, n=NFFT))[:, 1:]
        out.append((filters @ mag.T).T)
    return np.vstack(out)


def _track_beats(mono: np.ndarray, rate: int, beat_path: Path) -> tuple[np.ndarray, np.ndarray]:
    """Run Beat This! on CPU using only the supplied checkpoint."""
    import torch
    from beat_this.inference import split_predict_aggregate
    from beat_this.model.beat_tracker import BeatThis
    from beat_this.model.postprocessor import Postprocessor
    from beat_this.preprocessing import LogMelSpect
    from beat_this.utils import replace_state_dict_key

    # Beat This! normally interprets a missing path as a model name or URL.
    # Load locally and explicitly retain its default Audio2Beats settings.
    checkpoint = torch.load(beat_path, map_location="cpu", weights_only=True)
    params = inspect.signature(BeatThis).parameters
    options = {k: v for k, v in checkpoint["hyper_parameters"].items() if k in params}
    with torch.device("cpu"), torch.random.fork_rng(devices=[]):
        model = BeatThis(**options)
    model.load_state_dict(replace_state_dict_key(checkpoint["state_dict"], "model.", ""))
    model.eval()

    audio = soxr.resample(mono, rate, TRACKER_SR)
    with torch.device("cpu"), torch.inference_mode(), torch.autocast("cpu", enabled=False):
        spect = LogMelSpect()(torch.from_numpy(audio))
        logits = split_predict_aggregate(
            spect, chunk_size=1500, border_size=6, overlap_mode="keep_first", model=model
        )
        return Postprocessor(type="minimal")(logits["beat"], logits["downbeat"])


def find(source: Path, beat_path: Path) -> list[dict[str, float]]:
    """Rank four-bar windows in a local recording, returning [] if none fit."""
    try:
        with sf.SoundFile(source) as recording:
            if recording.channels not in (1, 2):
                raise ValueError("Expected a mono or stereo recording.")
            rate, frames = recording.samplerate, recording.frames
            raw = recording.read(dtype="float32", always_2d=True)
    except sf.SoundFileError as exc:
        raise ValueError(f"Cannot decode audio: {source}") from exc
    if len(raw) != frames or not np.isfinite(raw).all():
        raise ValueError(f"Incomplete or non-finite audio: {source}")

    duration = frames / rate
    # Even at 240 BPM, sixteen beats need four seconds.
    if duration < 4:
        return []
    mono = raw.mean(axis=1)
    if mono.max() == mono.min():
        return []
    beats, down = _track_beats(mono, rate, beat_path)
    if len(beats) < 6 or not len(down):
        return []

    # Resample from the original mix to retain frequencies above 11.025 kHz.
    mid = spectrum(soxr.resample(mono, rate, SR))
    if raw.shape[1] == 1:
        side = np.zeros_like(mid)
    else:
        difference = (raw[:, 0] - raw[:, -1]) * 0.5
        side = spectrum(soxr.resample(difference, rate, SR))
    return rank(dict(mid=mid, side=side, beats=beats, down=down, duration=duration))
