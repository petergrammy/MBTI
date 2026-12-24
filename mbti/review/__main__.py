"""Inspect the outgoing request offline or explicitly send it for review."""

import argparse
import json
from pathlib import Path

from . import DEFAULT_MODEL, prepare_review, review_audio


def main():
    parser = argparse.ArgumentParser(
        prog="python -m mbti.review",
        description="Preview local evidence. Only --send contacts OpenAI.",
    )
    parser.add_argument("source", type=Path)
    parser.add_argument("--start", type=float, help="Lock the start in seconds")
    timing = parser.add_mutually_exclusive_group()
    timing.add_argument("--end", type=float, help="End time in seconds")
    timing.add_argument("--bpm", type=float, help="Tempo of the selected four bars")
    parser.add_argument("--model-dir", type=Path)
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--send", action="store_true", help="Send symbolic evidence to OpenAI")
    parser.add_argument("--out", type=Path, help="New comparison folder required with --send")
    args = parser.parse_args()
    if args.send != (args.out is not None):
        parser.error("Use --send and --out together. Omit both for a local preview.")
    if args.out and (args.out.exists() or args.out.is_symlink()):
        parser.error("Choose a new directory for --out.")
    has_duration = args.bpm is not None or args.end is not None
    if (args.start is not None) != has_duration:
        parser.error("Use --start together with --bpm or --end.")
    options = dict(model_dir=args.model_dir, start=args.start, end=args.end, bpm=args.bpm)
    try:
        if not args.send:
            plan = prepare_review(args.source, **options)
            print(json.dumps(plan.request(args.model), ensure_ascii=False, indent=2))
            return
        result = review_audio(args.source, model=args.model, **options)
        result.save(args.out)
    except (OSError, RuntimeError, ValueError) as exc:
        parser.error(str(exc))
    print(f"{result.decision['action']} · window {result.decision['window']} · {args.out}")
    print(
        "Review the proposal by ear." if result.draft else "Abstained. Review the local baseline."
    )


if __name__ == "__main__":
    main()
