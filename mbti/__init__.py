"""Public API for MIDI tokenization and motif analysis."""

from .encoding import SparseEncoding, TimeEncoding, encode_midi
from .midi import Score, TrackInfo, list_tracks, read_midi

__version__ = "0.2.0"
__all__ = [
    "encode_midi", "list_tracks", "TrackInfo", "SparseEncoding", "TimeEncoding",
    "Score", "read_midi",
]
