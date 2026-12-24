"""The frozen checkpoints are local, verified inputs. Inference never fetches them."""

from functools import lru_cache
from hashlib import sha256
from importlib.util import find_spec
import os
from pathlib import Path

BEAT = "small0.ckpt"
DEMUCS = "hdemucs_high_trained.pt"
PITCH = "basic_pitch/saved_models/icassp_2022/nmp.onnx"
CHECKSUMS = {
    BEAT: "6074be2c4d490c5f6101fcc374a1ec72ae93456e23bb6019783b849f5dc7d47b",
    DEMUCS: "a004b2790d73ffeaa535db458a1a79b539dfdbafbccc31f275d07e632ebd7816",
    PITCH: "2c3c1d144bfa61ad236e92e169c13535c880469a12a047d4e73451f2c059a0ec",
}
DEPENDENCIES = (
    "soundfile",
    "soxr",
    "scipy",
    "torch",
    "torchaudio",
    "onnxruntime",
    "beat_this",
    "rotary_embedding_torch",
    "einops",
)


class AudioUnavailable(RuntimeError):
    """Missing optional packages, missing files, or a non-frozen checkpoint."""


def model_directory(directory=None) -> Path:
    default = Path.home() / ".cache" / "mbti" / "models"
    return (
        Path(directory or os.environ.get("MBTI_MODEL_DIR") or default)
        .expanduser()
        .resolve()
    )


def digest(path: Path) -> str:
    h = sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


@lru_cache(maxsize=12)
def _verified_digest(path, inode, size, mtime_ns, ctime_ns):
    # A replaced or modified file needs a new content check before any cache hit.
    return digest(path)


def verify(directory: Path, files=CHECKSUMS) -> None:
    for name in files:
        path = directory / name
        try:
            info = path.stat()
            actual = _verified_digest(
                path, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns
            )
        except OSError as exc:
            raise AudioUnavailable(
                f"Missing model {name}. Set MBTI_MODEL_DIR or run python -m mbti.audio models."
            ) from exc
        if actual != CHECKSUMS[name]:
            raise AudioUnavailable(
                f"Model checksum mismatch for {name}. Expected the frozen release."
            )


def check_installation(model_dir=None) -> None:
    """Check availability without loading a network or analyzing any recording."""
    missing = [module for module in DEPENDENCIES if find_spec(module) is None]
    if missing:
        raise AudioUnavailable(
            'Install "mbti-midi[audio]". Missing modules: ' + ", ".join(missing)
        )
    verify(model_directory(model_dir))


def install_models(directory: Path):
    """Explicit CLI-only download. Never overwrite a different, existing model."""
    import subprocess
    import sys
    from tempfile import TemporaryDirectory
    from urllib.request import urlopen
    from zipfile import ZipFile
    from shutil import copyfileobj

    urls = {
        BEAT: "https://cloud.cp.jku.at/public.php/dav/files/7ik4RrBKTS273gp/small0.ckpt",
        DEMUCS: "https://download.pytorch.org/torchaudio/models/hdemucs_high_trained.pt",
    }
    directory.mkdir(parents=True, exist_ok=True)
    for name in CHECKSUMS:
        dest = directory / name
        if dest.exists():
            verify(directory, [name])
            continue
        print(f"Installing {name}", flush=True)
        with TemporaryDirectory(dir=directory) as tmp:
            path = Path(tmp) / name
            path.parent.mkdir(parents=True, exist_ok=True)
            if name == PITCH:
                # Read only the ONNX file from the official distribution.
                subprocess.run(
                    [
                        sys.executable,
                        "-m",
                        "pip",
                        "download",
                        "--no-deps",
                        "--only-binary=:all:",
                        "-d",
                        tmp,
                        "basic-pitch==0.4.0",
                    ],
                    check=True,
                )
                with ZipFile(next(Path(tmp).glob("*.whl"))) as wheel:
                    path.write_bytes(wheel.read(PITCH))
            else:
                with (
                    urlopen(urls[name], timeout=90) as response,
                    path.open("wb") as out,
                ):
                    copyfileobj(response, out)
            verify(Path(tmp), [name])
            dest.parent.mkdir(parents=True, exist_ok=True)
            path.replace(dest)
    verify(directory)
