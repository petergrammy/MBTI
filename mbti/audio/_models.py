"""Local CPU inference for HDemucs and the Basic Pitch ONNX model."""

from pathlib import Path

import numpy as np
import onnxruntime as ort
import soxr
import torch
import torchaudio

SR = 44100
MIDI_COUNT = 128
FIRST = 21
STOP = 109
SHIFT = 24
SPEED = 4  # Two octaves.


class Transcriber:
    def __init__(self, pitch_path: Path):
        options = ort.SessionOptions()
        options.intra_op_num_threads = 2
        options.inter_op_num_threads = 1
        self.pitch = ort.InferenceSession(
            str(pitch_path),
            sess_options=options,
            providers=["CPUExecutionProvider"],
        )

    def notes(self, x: np.ndarray, sr: float = SR) -> np.ndarray:
        """Return frame and onset scores indexed by time and absolute MIDI pitch."""
        center = self._predict(x, sr)
        count = center.shape[1]
        result = np.zeros((2, count, MIDI_COUNT), dtype=center.dtype)
        result[:, :, FIRST:STOP] = center
        if count == 0:
            return result

        # At 4x speed, MIDI 0..20 appears at 24..44. Interpolate back to the
        # original time grid. This band has only one measurement per four hops.
        fast = self._predict(x, sr * SPEED)[:, :, SHIFT - FIRST : SHIFT]
        if fast.shape[1]:
            left, fraction = np.divmod(np.arange(count), SPEED)
            weight = (fraction / SPEED).astype(center.dtype)[:, None]
            last = fast.shape[1] - 1
            result[:, :, :FIRST] = (1 - weight) * fast[:, np.minimum(left, last)] + weight * fast[
                :, np.minimum(left + 1, last)
            ]

        # At 1/4 speed, MIDI 109..127 appears at 85..103. Preserve narrow
        # onset peaks by pooling the frames nearest each original time.
        slow = self._predict(x, sr / SPEED)
        high = slow[:, :, STOP - SHIFT - FIRST : MIDI_COUNT - SHIFT - FIRST]
        times = np.arange(count) * SPEED
        result[0, :, STOP:] = high[0, np.minimum(times, high.shape[1] - 1)]
        starts = np.maximum(0, times - SPEED // 2)
        result[1, :, STOP:] = np.maximum.reduceat(high[1], starts, axis=0)
        return result

    def _predict(self, x: np.ndarray, sr: float) -> np.ndarray:
        # Each 43844-sample window has 172 frames. Drop 15 edge frames on
        # each side. A stride of 142 hops preserves the source time axis.
        y = soxr.resample(np.asarray(x, dtype=np.float32), sr, 22050)
        if not len(y):
            return np.empty((2, 0, STOP - FIRST), dtype=np.float32)
        stride = 142 * 256
        data = np.pad(y, (15 * 256, 43844))
        predictions = []
        for idx in range(0, len(y), stride):
            chunk = data[None, idx : idx + 43844, None]
            frames = self.pitch.run(
                ["StatefulPartitionedCall:1", "StatefulPartitionedCall:2"],
                {"serving_default_input_2:0": chunk},
            )
            predictions.append(np.stack(frames)[:, 0, 15:157])
        return np.concatenate(predictions, axis=1)[:, : int(np.ceil(len(y) / 256))]


class Models:
    def __init__(self, demucs_path: Path, pitch_path: Path):
        for path in (demucs_path, pitch_path):
            if not path.is_file():
                raise FileNotFoundError(f"Expected a local model file at {path}")
        # Discard the random initialization without advancing the caller's RNG.
        with torch.device("cpu"), torch.random.fork_rng(devices=[]):
            self.demucs = torchaudio.models.hdemucs_high(
                sources=["drums", "bass", "other", "vocals"]
            ).float()
        state = torch.load(demucs_path, map_location="cpu", weights_only=True)
        self.demucs.load_state_dict(state)
        self.demucs.eval()
        self.transcriber = Transcriber(pitch_path)

    @torch.inference_mode()
    def separate(self, x: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """Return four mono stems and their levels from 44.1 kHz sample rows."""
        x = np.asarray(x, dtype=np.float32)
        if x.ndim == 1:
            x = x[:, None]
        if x.ndim != 2 or x.shape[1] not in (1, 2):
            raise ValueError("HDemucs expects mono or stereo audio.")
        if x.shape[1] == 1:
            x = np.repeat(x, 2, axis=1)
        mix = torch.from_numpy(x.T.copy())
        ref = mix.mean(0)
        scale = ref.std().clamp_min(1e-6)
        with torch.device("cpu"), torch.autocast("cpu", enabled=False):
            stems = self.demucs(((mix - ref.mean()) / scale)[None])[0] * scale
        rms = stems.std((1, 2)).numpy()
        return stems.mean(1).numpy(), rms
