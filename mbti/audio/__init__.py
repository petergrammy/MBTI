"""Optional local audio-to-MIDI tools. Models are loaded only on first inference."""

from ._pipeline import ALGORITHM, AudioEngine, NoSegmentError, Segment, Transcription
from ._weights import AudioUnavailable, check_installation

__all__ = [
    "ALGORITHM",
    "AudioEngine",
    "AudioUnavailable",
    "NoSegmentError",
    "Segment",
    "Transcription",
    "audio_to_midi",
    "check_installation",
    "find_segments",
    "transcribe_segment",
]


def find_segments(source, *, model_dir=None, limit=None) -> tuple[Segment, ...]:
    """Find four-bar windows by recurrence, without running source separation."""
    return AudioEngine(model_dir).find_segments(source, limit=limit)


def transcribe_segment(
    source,
    segment=None,
    *,
    model_dir=None,
    start=None,
    end=None,
    bpm=None,
    reference_root=None,
    progress=None,
) -> Transcription:
    """Transcribe a Segment or fixed times. Omit both for automatic selection."""
    return AudioEngine(model_dir).transcribe_segment(
        source,
        segment,
        start=start,
        end=end,
        bpm=bpm,
        reference_root=reference_root,
        progress=progress,
    )


def audio_to_midi(source, output, *, top_only=False, **options) -> Transcription:
    """Transcribe, write MIDI, and return the measurements. Never replace the source."""
    from pathlib import Path

    if not hasattr(output, "write"):
        dest = Path(output)
        if dest.resolve() == Path(source).resolve() or (
            dest.exists() and dest.samefile(source)
        ):
            raise ValueError(
                "Choose a MIDI destination different from the source recording."
            )
    result = transcribe_segment(source, **options)
    result.write_midi(output, top_only=top_only)
    return result
