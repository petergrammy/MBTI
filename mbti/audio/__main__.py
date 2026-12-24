"""Command line entry for the optional local audio tools."""

import argparse
import json
from pathlib import Path

from . import AudioUnavailable, check_installation, transcribe_segment
from ._weights import install_models, model_directory


def main():
    parser = argparse.ArgumentParser(prog="python -m mbti.audio")
    commands = parser.add_subparsers(dest="command", required=True)
    server = commands.add_parser("serve", help="Run the local browser application")
    server.add_argument(
        "--port", type=int, help="Bind a specific local port, or use 0 for a free port"
    )
    server.add_argument("--lang", choices=("zh-CN", "en"), default="zh-CN")
    server.add_argument(
        "--open", action="store_true", help="Open the local page in a browser"
    )
    download = commands.add_parser(
        "models", help="Download and verify the three frozen models"
    )
    check = commands.add_parser(
        "check", help="Check local dependencies and model hashes"
    )
    extract = commands.add_parser("transcribe", help="Transcribe an existing recording")
    extract.add_argument("source", type=Path)
    extract.add_argument("output", type=Path)
    extract.add_argument("--start", type=float)
    extract.add_argument("--end", type=float)
    extract.add_argument("--bpm", type=float)
    extract.add_argument("--top-only", action="store_true")
    extract.add_argument(
        "--json", type=Path, help="Also save the evidence and unreviewed events"
    )
    for sub in (server, download, check, extract):
        sub.add_argument(
            "--model-dir", type=Path, help="Local model directory (or MBTI_MODEL_DIR)"
        )
    args = parser.parse_args()
    directory = model_directory(args.model_dir)
    try:
        if args.command == "models":
            install_models(directory)
            print(f"Verified {directory}")
        elif args.command == "check":
            check_installation(directory)
            print(f"Ready: {directory}")
        elif args.command == "serve":
            from .server import serve

            if args.port is not None and not 0 <= args.port <= 65535:
                parser.error("Expected a port from 0 to 65535.")
            serve(directory, port=args.port, lang=args.lang, open_browser=args.open)
        else:
            targets = [args.output] + ([args.json] if args.json else [])
            if len(set(path.resolve() for path in targets)) != len(targets) or any(
                path.exists() or path.is_symlink() for path in targets
            ):
                parser.error("Choose separate new output files.")
            result = transcribe_segment(
                args.source,
                start=args.start,
                end=args.end,
                bpm=args.bpm,
                progress=lambda stage: print(stage, flush=True),
                model_dir=directory,
            )
            if args.json:
                data = result.as_dict(title=args.source.stem)
                args.json.write_text(
                    json.dumps(data, ensure_ascii=False, allow_nan=False, indent=2),
                    encoding="utf-8",
                )
            result.write_midi(args.output, top_only=args.top_only)
            part = result.segment
            print(
                f"{part.start:.4f}–{part.end:.4f}s · {part.bpm:.3f} BPM · "
                f"Top {len(result.top)} · Root {len(result.root)}"
            )
    except (AudioUnavailable, OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
