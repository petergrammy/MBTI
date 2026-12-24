"""Build both offline pages from the same player, scales and analysis code."""

import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
LANGUAGES = ("en", "zh-CN")


def source(name):
    return (HERE / name).read_text(encoding="utf-8").strip()


def render():
    scales = json.loads((ROOT / "mbti/scales.json").read_text(encoding="utf-8"))
    tonality = source("tonality.js.in").replace("@@scale_steps@@", json.dumps(scales))
    scripts = [tonality, source("panel.js"), source("site.js"),
               source("motif-midi.js"), source("motif.js")]
    if any("</script" in text.lower() for text in scripts):
        raise ValueError("Unexpected script terminator")
    fragments = {
        "styles": "\n".join(source(name) for name in ("panel.css", "site.css", "motif.css")),
        "bank.json": source("bank.json"),
        "player.js": source("player.js"),
        "modules": "\n\n".join(scripts),
    }
    pages = {}
    for lang in LANGUAGES:
        page = source(f"page.{lang}.html")
        for name, value in fragments.items():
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
