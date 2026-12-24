"""Run offline Chromium checks. Optionally compare a local catalog to Python."""

import argparse
import json
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from playwright.sync_api import sync_playwright

from mbti import analyze_tonality, encode_motif, open_library, select_motif
from tests.test_motif import padded_example

ROOT = Path(__file__).resolve().parents[1]


def export(page, selector):
    with page.expect_download() as transfer:
        page.click(selector)
    return transfer.value.path().read_bytes()


def check_catalog(page, catalog):
    library = open_library(catalog)
    page.set_input_files("#libraryFile", catalog)
    page.wait_for_function("midi?.catalog || document.getElementById('libError').textContent")
    assert not page.inner_text("#libError"), page.inner_text("#libError")
    for index, entry in enumerate(library.values()):
        page.select_option("#libSong", str(index))
        page.wait_for_function("id => midi?.catalog?.id===id", arg=entry.id)
        data = page.evaluate("""async () => {
          const row = motifSite.select();
          const shift = row.tonality ? shiftToC(row.tonality.tonic) : 0;
          const hashes = [];
          for (const n of [0,shift]) {
            const {roll,velocity} = motifSite.arrays(row,n);
            hashes.push(await digest(Uint8Array.from(roll.flat(3))),
                        await digest(Uint8Array.from(velocity.flat(2))));
          }
          const tracks = [row.top,row.root].map(notes=>({notes}));
          const locked = Array.from({length:12}, (_,tonic)=>
            Tonality.analyze({tracks,tonic}).candidates.filter(c=>!c.outside.length).map(c=>c.mode));
          return {row,hashes,locked,analysis:Tonality.analyze({tracks})};
        }""")
        m = entry.motif
        row = data["row"]
        assert row["id"] == entry.id and row["has_root"] == m.has_root
        assert row["top"] == list(map(list, m.top)) and row["root"] == list(map(list, m.root))
        assert data["analysis"] == analyze_tonality(m), entry.id
        expected = [analyze_tonality(m, tonic=t)["compatibleModes"] for t in range(12)]
        assert data["locked"] == expected, entry.id
        confirmed = m.tonality and m.tonality["status"] == "confirmed" and not m.tonality["stale"]
        if confirmed:
            for field in ("tonic", "modes", "mode"):
                assert row["tonality"][field] == m.tonality[field], (entry.id, field)
        hashes = []
        for shift in (False, bool(confirmed)):
            result = encode_motif(m, transpose_to_c=shift)
            hashes.extend(sha256(a.tobytes()).hexdigest() for a in (result.roll, result.velocity))
        assert data["hashes"] == hashes, entry.id
        if index == 0:
            if confirmed:
                page.check("#mfToC")
            output = json.loads(export(page, "#mfJson"))
            np.testing.assert_array_equal(output["roll"], result.roll)
            np.testing.assert_array_equal(output["velocity"], result.velocity)
            for button in ("#mfMidi", "#mfSolo"):
                exported = select_motif(export(page, button))
                assert exported.top == m.top
                assert exported.root == (m.root if button == "#mfMidi" else ())
    print(f"{len(library)} records checked against Python")


def run(browser, lang, catalog, screenshots):
    page = browser.new_page(offline=True, viewport={"width": 1260, "height": 940})
    page.set_default_timeout(5000)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("request", lambda request: errors.append(request.url) if request.url.startswith("http") else None)
    page.goto((ROOT / f"midi-to-c.{lang}.html").as_uri())
    page.evaluate("() => {const load=piano.load; piano.load=score=>load(score,false)}")
    page.set_input_files("#file", ROOT / "two-bar.mid")
    page.wait_for_function("midi?.sourceHash")
    page.select_option("#mode", "time")
    page.select_option("#root", "2")
    assert page.inner_text("#shape") == "2 × 25 × 96"
    assert page.is_disabled("#mfJson")
    page.click("#findMode")
    page.select_option('[data-tm="tonic"]', "2")
    if page.is_enabled('[data-tm="clear"]'):
        page.click('[data-tm="clear"]')
    for mode in ("ionian", "dorian"):
        page.check(f'[data-tm="modes"] input[value="{mode}"]')
    page.click('[data-tm="save"]')
    saved = page.evaluate("modeSite.getConfirmed()")
    assert saved["modes"] == ["ionian", "dorian"] and saved["mode"] is None
    page.click('[data-tm="auto"]')
    assert page.evaluate("modeSite.getConfirmed()") == saved
    # The fixture already contains all sounding notes. Only its trailing rest is extended.
    data = padded_example()
    page.set_input_files("#file", dict(name="four.mid", mimeType="audio/midi", buffer=data))
    page.wait_for_function("value=>midi?.sourceHash===value", arg=sha256(data).hexdigest())
    assert page.evaluate("modeSite.getConfirmed()") is None
    page.click("#motifPanel summary")
    payload = export(page, "#mfJson")
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "motif.json"
        path.write_bytes(payload)
        motif = open_library(path)[1].motif
        assert motif.top == select_motif(data).top and not motif.has_root
        assert not encode_motif(motif).roll[..., 96:].any()
        assert select_motif(export(page, "#mfMidi")).top == motif.top
        page.set_input_files("#libraryFile", path)
        page.wait_for_function("midi?.catalog?.id===1")
        assert not page.inner_text("#libError")
    page.set_input_files("#file", ROOT / "two-bar.mid")
    page.wait_for_function("value=>midi?.sourceHash===value", arg=saved["midiHash"])
    assert page.evaluate("modeSite.getConfirmed()") == saved
    if catalog:
        check_catalog(page, catalog)
    for width in (1260, 375, 320):
        page.set_viewport_size({"width": width, "height": 940})
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth"), width
        if screenshots:
            page.screenshot(path=str(screenshots / f"{lang}-{width}.png"), full_page=True)
    assert not errors, errors
    page.close()
    print(f"{lang}: offline playback interface, dual selection and layouts OK")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", type=Path)
    parser.add_argument("--screenshots", type=Path)
    args = parser.parse_args()
    with sync_playwright() as pw:
        chromium = pw.chromium.launch()
        for language in ("zh-CN", "en"):
            run(chromium, language, args.catalog, args.screenshots)
        chromium.close()
