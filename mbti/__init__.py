"""Public API for MIDI tokenization and motif analysis."""

from .encoding import SparseEncoding, TimeEncoding, encode_midi
from .library import Library, LibraryEntry, open_library, validate_library
from .midi import Score, TrackInfo, list_tracks, read_midi
from .motif import Motif, MotifEncoding, encode_motif, select_motif, write_motif
from .quantize import (
    NoteChange, QuantizationConflict, QuantizationPreview, preview_quantization, quantize_motif,
)
from .tonality import (
    MODES, TONALITY_VERSION, analyze_tonality, confirm_tonality, normalize_tonality,
)

from . import audio

__version__ = "0.4.0"
__all__ = [
    "audio",
    "encode_midi", "list_tracks", "TrackInfo", "SparseEncoding", "TimeEncoding",
    "Score", "read_midi", "Motif", "MotifEncoding", "select_motif", "encode_motif",
    "write_motif", "Library", "LibraryEntry", "open_library", "validate_library",
    "NoteChange", "QuantizationConflict", "QuantizationPreview", "preview_quantization",
    "quantize_motif",
    "MODES", "TONALITY_VERSION", "analyze_tonality", "confirm_tonality", "normalize_tonality",
]
