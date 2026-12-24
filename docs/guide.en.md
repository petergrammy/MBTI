# MBTI 0.2.0 guide

[Home](../README.md) · [中文](guide.zh-CN.md) · [English offline page](../midi-to-c.en.html)

## In the browser

Download the HTML file and open it locally. It processes files on your device.

1. **Open a score.** Choose a MIDI file or use “Open catalog or motif JSON” to load a local catalog or an exported motif. A catalog keeps the original song IDs. Playback uses the existing notes and the embedded piano bank.
2. **Review the key.** Open “Find key and mode”, select the tracks and bars, and pick a tonic in the original key. All twelve pitch classes are available even if the tonic is absent. Selecting the tonic checks every mode that contains the entire pitch set. Add or remove modes manually, allow outside notes, or clear the selection to confirm only the tonic. Blue marks the tonic. Orange indicates notes outside at least one selected mode.
3. **Keep a decision.** Confirm to save in this session. You can undo, rerun analysis, switch files and come back. Export analysis JSON before closing the page. Reimport checks the file digest, tracks and range. Legacy reports without hashes require review.
4. **Export a motif.** Expand “Four-bar motif” and select Top, optional Root and the first bar. For a longer track, open the selection before confirming its key. Part MIDI files and recorded note events keep their original pitches. Motif JSON contains the events, decision, velocity and arrays. A confirmed tonic for all tracks and bars enables transposition of the arrays to C.
5. **Use the original exports.** “Tonic for transposition” controls preview and the sparse and time formats separately. “Use for transposition” copies the selected tonic. Neither operation changes the source. Both original formats still support arbitrary lengths.

## Process a four-bar MIDI file

Install from the repository as described in the README. Supply four complete bars in 4/4 at a steady tempo. Use named Top and Root tracks, an empty Root for melody only, or one unnamed pitched track.

```python
from dataclasses import replace
from mbti import (
    analyze_tonality, confirm_tonality, encode_motif, read_midi,
    select_motif, write_motif,
)

score = read_midi("four-bars.mid")
motif = select_motif(score)
print(analyze_tonality(motif)["candidates"][:3])

tonic = input("Tonic (C, D, Bb, F#...) ")
print(analyze_tonality(motif, tonic=tonic)["compatibleModes"])
modes = input("Confirmed modes (comma-separated, blank for tonic only) ")
choice = [name.strip() for name in modes.split(",") if name.strip()]
label = confirm_tonality(motif, tonic, choice)
reviewed = replace(motif, tonality=label)
original = encode_motif(reviewed)
normalized = encode_motif(reviewed, transpose_to_c=True)
print(original.roll.shape, normalized.velocity.shape, normalized.shift)
write_motif(reviewed, "reviewed-parts.mid")
write_motif(reviewed, "reviewed-top.mid", top_only=True)
```

- Use `list_tracks` for ambiguous parts. For example, `select_motif(score, tracks={"top": (3, 2), "root": (2, 1)})` selects one-based track/channel pairs. Channel 10 is excluded. For longer files add an explicit window such as `span=(0, 16 * score.ppq)` in original ticks.
- Edges round to 12 positions per quarter. Notes crossing a boundary are clipped and marked in `carried_in` or `carried_out`. Left-edge notes retrigger. Different pitches may overlap within a part. Same-pitch collisions raise an error. `read_midi` retains tempo, meter, controls and attack velocity. The motif writer exports notes with velocity, fixed tempo and meter. It omits the original control messages.
- The `uint8[2,2,128,192]` roll uses Root / Top, onset / hold, absolute MIDI pitch and time. The `uint8[2,128,192]` velocity array stores attacks. Empty Root has zeros and `has_root=False`. Moving the tonic to C preserves intervals and mode. Out-of-range shifts fail. Editing the notes with `replace` flags the previous decision for review.
- `analyze_tonality` accepts a MIDI path, bytes, binary stream, Score, Motif or event dictionary. Set `scope={"tracks": ["Top"], "start": 0, "end": 48}` for the first motif bar. For a Score use original ticks. Scores rank candidates and are not probabilities.
- See the [eight supported modes](../mbti/scales.json). Omitting modes in `confirm_tonality` accepts all compatible modes. Pass an empty list for tonic only or supply your choices explicitly. For multiple modes, `mode` is null and `modes` holds the full selection. Use `normalize_tonality(report, midi_hash=score.midi_hash)` to read a browser report. Check status, scope and `stale` before applying it.

## Open or check a library

```python
from mbti import encode_motif, open_library, validate_library

path = "MBTI_Library"
print(validate_library(path))
library = open_library(path)
for song_id, entry in library.items():
    parts = encode_motif(entry.motif)
    print(song_id, entry.title, parts.has_root, entry.motif.tonality)
```

An unpacked library or ZIP contains `曲目.json`, `分轨/`, `仅旋律/`, `编码.npz` and `SHA256.json`. Use `open_library` for access by original song ID. Use `validate_library` to check the manifest, MIDI variants, events, timing, velocity and tensors. Standalone catalog or motif JSON supports structural checks only. The reader rebuilds arrays from events and cannot verify absent source files.

A catalog is a list of records. Provide an integer `id`, `title`, `bpm` and nonempty `top`, with optional `root` and `tonality`. Each event is `[pitch, start, end, velocity]` with an exclusive end. Root is the lower voice. The tonal center is `tonic` with C equal to 0. Recording and MIDI digests are separate fields, `sha256` and `midiHash`.
