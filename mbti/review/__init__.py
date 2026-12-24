"""Optional one-call review of observed four-bar transcription candidates."""

from __future__ import annotations

from contextlib import contextmanager
from copy import deepcopy
from dataclasses import dataclass, replace
from importlib.resources import files
import json
from pathlib import Path

from ..audio import AudioEngine, Transcription
from ..motif import Motif, _notes

DEFAULT_MODEL = "gpt-5-mini"
PROMPT_VERSION = "mbti-review/1"
_PROMPTS = files(__package__).joinpath("prompts")
_INSTRUCTIONS = _PROMPTS.joinpath("review.md").read_text(encoding="utf-8")
_SCHEMA = json.loads(_PROMPTS.joinpath("decision.json").read_text(encoding="utf-8"))
_FLAGS = _SCHEMA["properties"]["flags"]["items"]["enum"]


def _events(row, key):
    for layer, notes in (("T", row.top), ("R", row.root), ("U", row.upper)):
        for number, note in enumerate(notes, 1):
            yield f"{key}{layer}{number}", tuple(note)


def _evidence(row, key):
    """Whitelist measurements. Never forward the catalog or serialized Transcription."""
    part = row.segment
    return {
        "window": key,
        "bpm": part.bpm,
        "rank": part.rank,
        "similarity": part.similarity,
        "beat_error": part.error,
        "bar_support": part.bars,
        "detector": row.detector,
        "quiet_to_loud": row.quiet_to_loud,
        "root_source": row.root_source,
        "events": [[index, *note] for index, note in _events(row, key)],
    }


def _validate(decision, keys):
    if not isinstance(decision, dict) or set(decision) != set(_SCHEMA["required"]):
        raise ValueError("Expected only action, window, drop, use and flags.")
    if decision["window"] not in keys or decision["action"] not in ("edit", "keep", "abstain"):
        raise ValueError("Unknown window or review action.")
    for field in ("drop", "use", "flags"):
        values = decision[field]
        if (
            not isinstance(values, list)
            or not all(isinstance(v, str) for v in values)
            or len(values) != len(set(values))
        ):
            raise ValueError(f"Expected unique identifiers for {field}.")
    if not set(decision["flags"]).issubset(_FLAGS):
        raise ValueError("Unknown review flag.")
    if bool(decision["drop"] or decision["use"]) != (decision["action"] == "edit"):
        raise ValueError("Only an edit can include changes, and an edit cannot be empty.")


@dataclass(frozen=True)
class ReviewPlan:
    """One recording, at most two separately transcribed, self-contained windows."""

    windows: tuple[Transcription, ...]

    def __post_init__(self):
        if not 1 <= len(self.windows) <= 2:
            raise ValueError("Expected one or two windows.")
        if len({row.segment.sha256 for row in self.windows}) != 1:
            raise ValueError("All windows must come from one recording.")
        for row in self.windows:
            for name in ("top", "root", "upper"):
                _notes(getattr(row, name), name)
            if row.detector not in ("short", "sustained", "silent"):
                raise ValueError("Unsupported detector.")
            if row.root_source not in ("bass", "lower voice", "empty"):
                raise ValueError("Only audio-derived Root evidence can be reviewed.")

    @property
    def evidence(self):
        return {
            "version": PROMPT_VERSION,
            "windows": [_evidence(row, k) for k, row in zip("AB", self.windows)],
        }

    def request(self, model=DEFAULT_MODEL):
        """Return the exact Responses API arguments for local inspection. No network."""
        schema = deepcopy(_SCHEMA)
        schema["properties"]["window"]["enum"] = list("AB"[: len(self.windows)])
        return {
            "model": model,
            "store": False,
            "instructions": _INSTRUCTIONS,
            "input": json.dumps(self.evidence, allow_nan=False, separators=(",", ":")),
            "text": {
                "format": {
                    "type": "json_schema",
                    "name": "mbti_review",
                    "strict": True,
                    "schema": schema,
                }
            },
        }

    def apply(self, decision, *, model=None):
        """Validate all edits locally. Only whole measured events can be selected."""
        keys = list("AB"[: len(self.windows)])
        _validate(decision, keys)
        key = decision["window"]
        row = self.windows[keys.index(key)]
        if decision["action"] == "abstain":
            return ReviewResult(self, decision, None, model)

        drop, use = set(decision["drop"]), set(decision["use"])
        events = dict(_events(row, key))
        if not all(i in events and i[1] in "TR" for i in drop):
            raise ValueError("Drop only measured Top or Root IDs from the chosen window.")
        if not all(i in events and i[1] == "U" for i in use):
            raise ValueError("Use only upper candidates from the chosen window.")
        top = [n for i, n in events.items() if (i[1] == "T" and i not in drop) or i in use]
        root = [n for i, n in events.items() if i[1] == "R" and i not in drop]
        motif = Motif(top, root, bpm=row.segment.bpm)
        if decision["action"] == "edit" and (motif.top, motif.root) == (row.top, row.root):
            raise ValueError("The edit does not change the selected events.")
        draft = replace(row, top=motif.top, root=motif.root)
        return ReviewResult(self, decision, draft, model)

    def submit(self, *, model=DEFAULT_MODEL, client=None):
        """Send symbolic evidence only. A supplied SDK client controls its own transport."""
        if client is None:
            with _client() as owned:
                return self.submit(model=model, client=owned)
        response = client.responses.create(**self.request(model))
        if response.status != "completed" or not response.output_text:
            raise ValueError("No complete decision was returned. Keep the local baseline.")
        return self.apply(json.loads(response.output_text), model=model)


@contextmanager
def _client():
    import os

    if not os.environ.get("OPENAI_API_KEY"):
        raise ValueError("Set OPENAI_API_KEY locally to enable review.")
    try:
        from openai import OpenAI, OpenAIError
    except ImportError as exc:
        raise RuntimeError('Install the optional dependency with pip install ".[review]".') from exc
    try:
        with OpenAI(base_url="https://api.openai.com/v1", max_retries=0, timeout=90) as client:
            yield client
    except OpenAIError as exc:
        # Raw service errors may echo headers or request contents in CLI output.
        status = getattr(exc, "status_code", None)
        reason = f"HTTP {status}" if status else type(exc).__name__
        raise RuntimeError(f"OpenAI review failed ({reason}). No draft was accepted.") from None


@dataclass(frozen=True)
class ReviewResult:
    plan: ReviewPlan
    decision: dict
    draft: Transcription | None
    model: str | None

    def save(self, directory):
        """Write a new comparison folder. An abstention never exports a draft MIDI."""
        dest = Path(directory)
        dest.mkdir(parents=True, exist_ok=False)

        def write_json(name, data):
            (dest / name).write_text(
                json.dumps(data, indent=2, ensure_ascii=False, allow_nan=False) + "\n",
                encoding="utf-8",
            )

        meta = {"version": PROMPT_VERSION, "model": self.model, "decision": self.decision}
        write_json("review.json", {**meta, "evidence": self.plan.evidence})
        for name, row in (("baseline", self.plan.windows[0]), ("draft", self.draft)):
            if row is None:
                continue
            data = row.as_dict(title=name)
            if name == "draft":
                data["review"] = meta
                data["audio"]["selection"] = "review"
            write_json(name + ".json", data)
            if row.top:
                row.write_midi(dest / (name + ".mid"))
        return dest


def prepare_review(source, *, engine=None, model_dir=None, start=None, end=None, bpm=None):
    """Run the frozen pipeline locally. A fixed time range locks the selected passage."""
    if engine is None:
        engine = AudioEngine(model_dir)
    first = engine.transcribe_segment(source, start=start, end=end, bpm=bpm)
    windows = [first]
    if first.automatic and len(first.candidates) > 1:
        windows.append(engine.transcribe_segment(source, first.candidates[1]))
    return ReviewPlan(tuple(windows))


def review_audio(source, *, model=DEFAULT_MODEL, client=None, **options):
    """Run local extraction and explicitly request one OpenAI review."""
    if client is None:
        with _client() as owned:
            return prepare_review(source, **options).submit(model=model, client=owned)
    return prepare_review(source, **options).submit(model=model, client=client)
