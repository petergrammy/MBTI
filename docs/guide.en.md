# MBTI 0.5.0 guide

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

## MIDI editor

Open a local MIDI, catalog, motif JSON or backup in the [standalone editor](../midi-editor.en.html). You can also select parts and a first bar in the [converter](../midi-to-c.en.html) and open **MIDI editor**. **Apply & return** sends the current original-key score back. A subset of a catalog item returns as a separate entry. **Back** hides the editor.

- **Scope.** Each excerpt spans four bars in 4/4 at a single tempo. Pick a start bar for longer files. Short files end in silence. Crossing notes are clipped. Timing is rounded to 12 steps per beat on import. Pitches span 0–127. Channel 10 percussion is excluded. MIDI exports keep pitch, timing, velocity, meter and tempo. Pedal events, pitch bends, timbre and extra tracks are outside this representation.
- **Playback.** Attach a local recording and set the excerpt start in seconds. Use 0 for a pre-cut clip. Press Space to play, then 1, 2 or 3 for recording, MIDI or mix. Drag the waveform to loop a range. Choose 1×, 0.75× or 0.5×. Audio must follow the MIDI tempo. The editor does not track free timing.
- **Editing.** T and R select Top or Root. Click or drag to draw, drag a note to move it and drag either edge to resize. Shift selects multiple notes. Use arrows to nudge, Alt / Option for one step. The inspector edits pitch, start, length and velocity. Editing inside a confirmed analysis scope marks it for review. Undo restores its earlier state.
- **Progress.** Filter by initial score, title or completion. Only 90 means exactly 90. Local drafts are keyed to the source, excerpt and baseline. Some browsers limit local storage. Back up with Ctrl / ⌘ + S before closing. Open a legacy `motif-editor/1` backup on its own or restore it against matching IDs, source hashes, tempi and excerpt bounds. A legacy backup without a baseline uses its own notes as the original when opened alone.
- **Downloads.** Export separate MIDI parts, Top alone, motif JSON or a ZIP. Editor motif JSON stores original-key events and full-phrase labels for `open_library`. Export arrays in the converter or call `encode_motif`. A progress backup also keeps partial reviews, notes, completion and recording offsets. Reattach recordings separately.

## Grid quantization

Snap sets the step for manual edits. Quantize previews changes to existing notes in the selection, current part or both parts. Inspect the old and proposed edges and largest shift. Apply once and undo once. Units 1, 3, 4, 6 and 12 represent a single step, sixteenth, eighth-note triplet, eighth and quarter note.

```python
from mbti import open_library, preview_quantization, quantize_motif

library = open_library("motif.json")
motif = next(iter(library.values())).motif
plan = preview_quantization(motif, unit=3, edges="both", selection="top")
if plan.blocked is None:
    for change in plan.changes:
        print(change.layer, change.index, change.before, change.after)
    aligned = plan.apply()
else:
    print(plan.blocked.layer, plan.blocked.index, plan.blocked.note)

same_length = quantize_motif(motif, unit=3, edges="start", selection={"top": [0]})
```

Use `selection=None` for both parts, `"top"` or `"root"` for one part, or a mapping of zero-based indices in the original parts. Dynamic programming minimizes the sum of squared edge shifts within one grid unit per edge. Unselected notes stay fixed. Equal pitches cannot overlap in the same part. With `both`, both edges align and monophonic parts stay monophonic. With `start`, durations stay fixed. Different pitches may overlap, as reported by `plan.overlap`. A blocked plan has no partial edits. Applying it or quantizing directly raises `QuantizationConflict`. The result is a new motif with the same pitches, velocities and note counts.

## Local audio transcription

MIDI editing needs only the HTML file. Audio transcription also runs Beat This!, HDemucs and Basic Pitch on your computer. The three model files total about 327 MiB and are distributed separately.

### Start and listen

Run these commands from the repository. The extra dependencies are optional for MIDI users.

```bash
python -m pip install ".[audio]"
python -m mbti.audio models
python -m mbti.audio check
python -m mbti.audio serve --lang en --open
```

- The first two commands need network access. If you already have the frozen files, skip `models` and set `MBTI_MODEL_DIR` or use the subcommand option `--model-dir`. The default directory is `~/.cache/mbti/models`. It should contain `small0.ckpt`, `hdemucs_high_trained.pt` and `basic_pitch/saved_models/icassp_2022/nmp.onnx`. The [frozen checksums](../mbti/audio/_weights.py) are checked before inference. The engine runs offline.
- Both converters and both standalone editors include **Audio to MIDI**. Opening an HTML file directly shows a link to the local app. The service binds to `127.0.0.1:18765` by default. If the port is busy, use the address printed in the terminal or pass `--open` to open the available port automatically. The browser sends the selected recording only to the same local origin. Temporary audio is removed after the request. Use Ctrl+C to stop.
- Select a mono or stereo MP3, WAV or FLAC. The browser bridge accepts one file at a time, up to 128 MiB at 8–96 kHz, 20 minutes and 57.6 million frames. A fixed window may span up to 30 seconds. Use Python directly for larger inputs. Memory requirements grow with duration.
- Select **Automatic** and **Extract motif**. Click a candidate to preview it or adjust the window. In **Fixed window**, enter a start time or use the playhead. Set the tempo to calculate the end, or edit the end to infer the tempo. The scores rank candidates and do not estimate accuracy.
- **Review in editor** opens the original recording, time range, Top and Root together. Save the automatic candidate JSON for its rankings, detector, bass source and recording fingerprint. Export either the two-part MIDI or Top alone. Save your edits and human labels separately. Without reliable Top attacks the estimate keeps an empty track. Choose another window or edit by hand before exporting MIDI.

### Python interface

```python
from mbti import audio

engine = audio.AudioEngine()  # Optionally pass model_dir
candidates = engine.find_segments("recording.mp3", limit=5)
result = engine.transcribe_segment("recording.mp3")
print(result.segment, result.detector, result.root_source)
if result.motif is not None:
    result.write_midi("parts.mid")
    result.write_midi("top.mid", top_only=True)
```

`find_segments` gives the first-stage shortlist. Automatic transcription re-ranks the top two candidates and may select the runner-up. Pass a specific window with `engine.transcribe_segment(path, candidates[0])` or supply `start` in seconds plus either `end` or `bpm`. A fixed comparison may explicitly pass existing `reference_root` events. The output identifies this source as `reference`. The default is to re-estimate Root. The shortcut `audio.audio_to_midi(path, output)` writes MIDI and raises if Top is empty. Use `result.as_dict(title=...)` to inspect empty results or export evidence. If no complete window is found, search returns an empty tuple and automatic transcription raises `NoSegmentError`.

For command-line use, run `python -m mbti.audio transcribe recording.mp3 parts.mid --json candidate.json` with new output paths. The four-bar grid has 12 steps per beat, 192 total. MIDI export uses 480 ticks per beat, retaining original key, velocity and a source time marker. The editor can import a JSON candidate with no Top. A valid `Motif` requires at least one Top note.

### What the frozen pipeline reproduces

1. Track beats and downbeats in the channel mean. Compute mid and side pitch spectra over 128 pitches at 25 frames per second. Compare changes in three frequency bands and rank windows by recurrence, downbeat support, timing error and strength.
2. Add 0.65 seconds of context at both ends of each shortlisted window. Separate sources with HDemucs and measure pitch and onset evidence with Basic Pitch. Re-rank the first two windows with the original salience, coverage and clarity features. Use the winning window's isolated bass or observed lower accompaniment for Root. No notes are copied between windows.
3. Decode one Top line within that same window. Combine left, right, mid, side and isolated accompaniment evidence with harmonic peaks. Use the short-attack branch when the ratio of the 20th to 90th percentile of peak strength is below 0.20. Otherwise follow sustained notes. Pitches span MIDI 0–127. Empty results stay empty.
4. Earlier controlled comparisons fixed the excerpt and sometimes kept an earlier Root. A fresh search has no per-song exceptions, manual edits or human labels. Check dense mixtures, strong reverb, soft attacks and variable tempo by ear.

An `AudioEngine` caches up to eight shortlists and results in process memory, keyed by recording contents, window and reference bass. Separated waveforms are discarded. Use `cache_size=0` to disable this cache or `clear_cache()` to release cached results and models. The reference environment used Python 3.12, NumPy 1.26.4, SciPy 1.13.1, PyTorch and torchaudio 2.9.1, ONNX Runtime 1.24.4, Beat This! 1.1.0, SoundFile 0.14.0 and soxr 1.2.0. Hardware and library versions can affect floating-point results.

## Experimental OpenAI review

This optional Python and CLI workflow compares the local baseline with a proposed transcription. The model sees symbolic candidates only. It cannot listen to the recording. Mock tests cover transport and validation. Live transcription quality and labor savings have not been measured. The webpages and the default local audio service never invoke this feature.

### Inspect the request locally

Set up the audio models as described above. From the repository root, install the optional packages. Both previews run without a key or a call to OpenAI.

```bash
python -m pip install ".[audio,review]"
python -m mbti.review recording.mp3
python -m mbti.review recording.mp3 --start 12 --bpm 120
```

A is the frozen first choice. If available, B is transcribed separately. Use `--start` with `--bpm` or `--end` to lock a single passage. Times are seconds. The preview shows the exact request including the [prompt](../mbti/review/prompts/review.md), [decision format](../mbti/review/prompts/decision.json), numeric evidence, detector names and candidate events. Recordings, stems, titles, local paths, file hashes, ratings and human labels stay local. Note events still disclose melodic content. Submit only material you are authorized to share.

### Submit explicitly

Set `OPENAI_API_KEY` locally following the [OpenAI quickstart](https://developers.openai.com/api/docs/quickstart). Keep keys out of HTML and source control. This command makes one billable [Responses API](https://developers.openai.com/api/docs/guides/structured-outputs) request. The default client sets `store=False` and disables retries. The default model is `gpt-5-mini`. Use `--model` to choose a model with strict structured output support.

```bash
python -m mbti.review recording.mp3 --send --out comparison
```

In Python, inspect and reuse a local plan. Uncomment the final lines only when ready to submit.

```python
from mbti.review import prepare_review

plan = prepare_review("recording.mp3")
print(plan.request())
# result = plan.submit()
# result.save("comparison")
```

For a direct call, import `review_audio` from `mbti.review` and run `review_audio("recording.mp3")`. Passing your own `client` gives it control over transport and retries.

### Inspect the result

- T identifies a baseline lead note, R a lower part note and U an additional observation in the accompaniment. The model selects a single window, then keeps it, edits it or abstains. Edits can drop T/R events or select U events for Top within that window.
- Local checks reject unknown or repeated IDs, cross-window edits, same-pitch overlaps, invalid events, and incomplete responses. The model cannot supply pitches or durations. Notes missed by both detectors require human review.
- A new folder contains `baseline.json`, `review.json` with evidence and the decision, and `draft.json` if the model proposed a result. Nonempty transcriptions include MIDI files. Existing folders are never overwritten.
- Open each transcription JSON in the MIDI editor with the local recording. Use a fixed window to compare note choices independently of automatic phrase selection. All drafts require review.
