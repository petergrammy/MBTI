"""Build the bilingual converter and editor with shared MIDI and tonality code."""

import argparse
import json
import re
from pathlib import Path
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
LANGUAGES = ("en", "zh-CN")


def source(name):
    return (HERE / name).read_text(encoding="utf-8").strip()


def editor_template(lang, page, tonality):
    # Reuse the localized Standard MIDI reader from the existing converter.
    reader = page[
        page.index("function readMidi(") : page.index("function stepsThroughLastBar(")
    ]
    scripts = [
        reader,
        tonality,
        source("panel.js"),
        source("motif-midi.js"),
        source("audio.js"),
    ]
    scripts.extend(
        source(f"editor/{name}.js")
        for name in (
            "player",
            "archive",
            "session",
            "roll",
            "mode",
            "quantize",
            "open",
            "files",
            "app",
            "embed",
        )
    )
    if any("</script" in text.lower() for text in scripts):
        raise ValueError("Unexpected editor script terminator")
    css = "\n".join(
        source(name)
        for name in (
            "panel.css",
            "editor/editor.css",
            "editor/mode.css",
            "editor/quantize.css",
            "audio.css",
        )
    )
    template = re.sub(
        r"\[\[([^|]+)\|(.+?)\]\]",
        lambda m: m[2 if lang == "en" else 1],
        source("editor/editor.html"),
    )
    return (
        template.replace("@@lang@@", lang)
        .replace("@@styles@@", css)
        .replace("@@modules@@", "\n\n".join(scripts))
    )


def render():
    scales = json.loads((ROOT / "mbti/scales.json").read_text(encoding="utf-8"))
    tonality = source("tonality.js.in").replace("@@scale_steps@@", json.dumps(scales))
    scripts = [
        tonality,
        source("panel.js"),
        source("site.js"),
        source("motif-midi.js"),
        source("motif.js"),
        source("audio.js"),
        source("studio.js"),
    ]
    if any("</script" in text.lower() for text in scripts):
        raise ValueError("Unexpected script terminator")
    fragments = {
        "styles": "\n".join(
            source(name) for name in ("panel.css", "site.css", "motif.css", "audio.css")
        ),
        "bank.json": source("bank.json"),
        "player.js": source("player.js"),
        "modules": "\n\n".join(scripts),
    }
    pages = {}
    for lang in LANGUAGES:
        page = source(f"page.{lang}.html")
        editor = editor_template(lang, page, tonality)
        standalone = editor.replace("@@bank.json@@", fragments["bank.json"])
        pages[f"midi-editor.{lang}.html"] = (standalone + "\n").encode()
        # Reuse the parent's sample bank. Encode the static template as inert JSON.
        embedded = json.dumps(editor, ensure_ascii=False).replace("<", r"\u003c")
        for name, value in {**fragments, "studio": embedded}.items():
            tag = f"@@{name}@@"
            if page.count(tag) != 1:
                raise ValueError(f"Expected one {tag} in {lang}")
            page = page.replace(tag, value)
        pages[f"midi-to-c.{lang}.html"] = (page + "\n").encode()
    return pages


def build(output, check=False):
    pages = render()
    if check:
        for name, data in pages.items():
            if (output / name).read_bytes() != data:
                raise SystemExit(f"{name} is out of date. Run python web/build.py")
        return
    output.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output) as temp:
        for name, data in pages.items():
            (Path(temp) / name).write_bytes(data)
        for name in pages:
            (Path(temp) / name).replace(output / name)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    build(args.output, args.check)
