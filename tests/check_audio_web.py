"""Check real local uploads, UI and MIDI output. Supply --recording for real inference."""

import argparse
from base64 import b64decode
from hashlib import sha256
from contextlib import ExitStack
import json
from pathlib import Path
from threading import Thread
from unittest.mock import patch

from playwright.sync_api import sync_playwright

from mbti import select_motif
from mbti.audio import AudioEngine, Segment, Transcription
from mbti.audio._weights import digest
from mbti.audio.server import DEFAULT_PORT, LocalServer
from tests.check_web import ROOT, export
from tests.test_motif import padded_example


class FixtureEngine:
    """Transport fixture only. Use an existing isolated sample and existing MIDI events."""

    model_dir = None

    def __init__(self, recording):
        self.recording = recording

    def transcribe_segment(self, source, segment, *, progress):
        assert source.read_bytes() == self.recording
        automatic = segment is None
        part = segment or Segment.fixed(0, bpm=240)
        progress("scan")
        notes = select_motif(padded_example()).top
        best = Segment(
            part.start,
            part.end,
            part.bpm,
            similarity=0.9,
            rank=1.0,
            sha256=digest(source),
        )
        return Transcription(best, (best,), notes, (), "empty", "short", 0.1, automatic)


def run(browser, origin, tool, lang, upload, screenshots):
    errors = []
    page = browser.new_page(viewport={"width": 1280, "height": 950})
    page.set_default_timeout(12000)
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on(
        "request",
        lambda r: (
            errors.append(r.url)
            if r.url.startswith("http") and not r.url.startswith(origin + "/")
            else None
        ),
    )
    filename = f"midi-{tool}.{lang}.html"
    page.goto((ROOT / filename).as_uri())
    page.click("#audioTool")
    assert page.is_visible("#auSetup") and not page.is_visible("#auDesk")
    assert page.get_attribute("#auLocal", "href") == (
        f"http://127.0.0.1:{DEFAULT_PORT}/{filename}#audio"
    )
    page.goto(origin + "/" + filename + "#audio")
    page.wait_for_selector("#auDesk")
    page.set_input_files("#auFile", upload)
    page.click("#auRun")
    page.wait_for_selector(
        "#auResult:visible, #auStatus.au-error",
        timeout=240000 if isinstance(upload, Path) else 8000,
    )
    assert page.is_visible("#auResult"), page.inner_text("#auStatus")
    provisional = json.loads(export(page, "#auJson"))
    assert (
        provisional["audio"]["selection"] == "automatic" and provisional["needs_review"]
    )
    assert not provisional.get("tonality")
    assert provisional["sha256"] == (
        digest(upload)
        if isinstance(upload, Path)
        else sha256(upload["buffer"]).hexdigest()
    )
    for selector in ("#auBoth", "#auTop"):
        midi = select_motif(export(page, selector))
        assert list(map(list, midi.top)) == provisional["top"]
        assert list(map(list, midi.root)) == (
            provisional["root"] if selector == "#auBoth" else []
        )
    assert page.locator("#auList button").count() == len(
        provisional["audio"]["candidates"]
    )
    if screenshots:
        screenshots.mkdir(exist_ok=True, parents=True)
        page.screenshot(path=screenshots / filename.replace(".html", ".png"))
    page.set_viewport_size({"width": 360, "height": 850})
    assert page.locator("#recordingPanel").evaluate(
        "el=>el.scrollWidth<=el.clientWidth+1"
    )
    if screenshots:
        page.screenshot(path=screenshots / filename.replace(".html", "-mobile.png"))
    page.set_viewport_size({"width": 1280, "height": 950})
    page.click("#auFixed")
    page.fill("#auStart", "1.234567")
    assert page.is_hidden("#auResult")
    page.locator("#auList button").first.click()
    assert page.is_visible("#auFields") and page.is_visible("#auResult")
    page.click("#auRun")
    page.wait_for_selector(
        "#auResult:visible, #auStatus.au-error",
        timeout=180000 if isinstance(upload, Path) else 8000,
    )
    assert page.is_visible("#auResult"), page.inner_text("#auStatus")
    fixed = json.loads(export(page, "#auJson"))
    assert fixed["audio"]["selection"] == "fixed"
    for key in ("top", "root", "start", "end", "bpm"):
        assert fixed[key] == provisional[key], key
    page.click("#auEdit")
    editor = page.frame_locator("#studioFrame") if tool == "to-c" else page
    editor.locator("#detach").wait_for(state="visible", timeout=30000)
    assert editor.locator(".note.top").count() == len(fixed["top"])
    assert editor.locator(".note.root").count() == len(fixed["root"])
    assert (
        abs(float(editor.locator("#offset").input_value()) - fixed["start"]) < 0.00001
    )
    assert editor.locator("[data-mode=both]").is_enabled()
    if tool == "to-c":
        editor.locator("#applyEditor").click()
        page.wait_for_selector("#studio", state="hidden")
        output = json.loads(export(page, "#mfJson"))
        assert output["top"] == fixed["top"] and output["audio"]["selection"] == "fixed"
        assert page.is_disabled("#mfToC")
        assert sha256(export(page, "#mfMidi")).hexdigest() == output["midiHash"]
    assert not errors, errors
    print(filename, "OK", "Top", len(fixed["top"]), "Root", len(fixed["root"]))
    page.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--recording", type=Path)
    parser.add_argument("--model-dir", type=Path)
    parser.add_argument("--screenshots", type=Path)
    args = parser.parse_args()
    with ExitStack() as stack:
        if args.recording:
            upload = args.recording
            engine = AudioEngine(args.model_dir)
        else:
            bank = json.loads((ROOT / "web/bank.json").read_text())
            data = b64decode(bank["60"])
            engine = FixtureEngine(data)
            upload = dict(name="sample.mp3", mimeType="audio/mpeg", buffer=data)
            stack.enter_context(patch("mbti.audio.server.check_installation"))
            stack.enter_context(
                patch("mbti.audio.server._validate_upload", return_value=None)
            )
        server = stack.enter_context(LocalServer(engine, port=0))
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        stack.callback(server.shutdown)
        pw = stack.enter_context(sync_playwright())
        browser = pw.chromium.launch(args=["--mute-audio"])
        for lang in ("zh-CN", "en"):
            for tool in ("to-c", "editor"):
                run(browser, server.origin, tool, lang, upload, args.screenshots)
        browser.close()


if __name__ == "__main__":
    main()
