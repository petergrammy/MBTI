"""Exercise both delivered editor builds offline using only the repository example."""

import argparse
import io
import json
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

import mido
from playwright.sync_api import sync_playwright

from mbti import open_library, select_motif
from tests.check_web import ROOT, export
from tests.editor_audio import check_audio
from tests.editor_roll import check_roll
from tests.test_motif import padded_example


def upload_json(page, value, target="#file"):
    page.set_input_files(
        target,
        dict(
            name="data.json",
            mimeType="application/json",
            buffer=json.dumps(value).encode(),
        ),
    )


def open_page(browser, lang, errors, *, converter=False):
    page = browser.new_page(viewport=dict(width=1330, height=920))
    page.set_default_timeout(10000)
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.on(
        "request",
        lambda req: errors.append(req.url) if req.url.startswith("http") else None,
    )
    name = "midi-to-c" if converter else "midi-editor"
    page.goto((ROOT / f"{name}.{lang}.html").as_uri())
    return page


def example_rows():
    # Preserve existing events and split their original polyphony into two parts.
    motif = select_motif(padded_example())
    song = dict(
        bpm=motif.bpm,
        title="A < B & C",
        start=0,
        end=960 / motif.bpm,
        sha256=sha256(padded_example()).hexdigest(),
        top=[list(n) for n in motif.top if n[0] > 70],
        root=[list(n) for n in motif.top if n[0] <= 70],
    )
    return [
        dict(song, id=2, score=0),
        dict(song, id=17, score=90, title="Second"),
        dict(song, id=63, score=95, title="Third"),
    ]


def backup(page):
    page.click("#backup")
    return json.loads(export(page, "#actions button:first-child"))


def export_track(page, index):
    page.click("#export")
    return export(page, f"#actions button:nth-child({index})")


def check_catalog(page, catalog):
    rows = json.loads(catalog.read_text(encoding="utf-8"))
    page.set_input_files("#file", catalog)
    page.wait_for_selector("#play")
    assert page.locator("#list .song").count() == len(rows)
    page.click("#rating90")
    assert page.locator("#list .song").count() == sum(r["score"] == 90 for r in rows)
    page.click("#rating90")
    saved = backup(page)["songs"]
    for original, song in zip(rows, saved, strict=True):
        for key in ("id", "top", "root", "score", "start", "end"):
            assert song[key] == original[key]
        if original.get("tonality"):
            for key in ("tonic", "modes", "status"):
                assert song["tonality"][key] == original["tonality"][key]
    print(f"{len(saved)} local scores and labels round-tripped")


def check_files(page):
    rows = example_rows()
    rows[1]["tonality"] = dict(status="confirmed", tonic=2, modes=["ionian"])
    upload_json(page, rows)
    page.wait_for_selector("#play")
    assert page.inner_text("main h1") == rows[0]["title"]
    page.select_option("#ratingFilter", "0")
    assert page.locator("#list .song").count() == 1
    page.click("#rating90")
    assert page.inner_text("#number") == "#17"
    page.click("#detail")
    page.fill("#body textarea", "Check articulation")
    page.click("#actions .primary")
    page.click("#done")
    saved = backup(page)
    assert saved["songs"][1]["memo"] == "Check articulation"
    assert saved["songs"][1]["done"]
    parts = select_motif(export_track(page, 1))
    solo = select_motif(export_track(page, 2))
    assert solo.top == parts.top and not solo.root
    assert parts.root and list(map(list, parts.root)) == rows[1]["root"]
    with TemporaryDirectory() as folder:
        path = Path(folder) / "motif.json"
        path.write_bytes(export_track(page, 3))
        assert open_library(path)[17].motif.top == parts.top
    with ZipFile(io.BytesIO(export_track(page, 4))) as archive:
        assert archive.testzip() is None and len(archive.namelist()) == 3
        assert json.loads(archive.read("progress.json"))["songs"] == [saved["songs"][1]]
    # A v1 progress file has no embedded baseline or secondary fingerprint.
    old = dict(saved, songs=[dict(s) for s in saved["songs"]])
    for song in old["songs"]:
        for key in ("baseHash", "original", "offset"):
            song.pop(key)
    old["songs"][1]["done"] = False
    old["songs"][1].pop("tonality")
    old["songs"][2]["start"] += 1
    upload_json(page, old)
    page.wait_for_selector("#dialog[open]")
    assert page.locator("#actions button").count() == 0
    page.click("#close")
    assert page.locator("#done.on").count() == 1
    old["songs"][2]["start"] -= 1
    upload_json(page, old)
    page.click("#actions .primary")
    assert not page.locator("#done.on").count()
    restored = backup(page)["songs"][1]["tonality"]
    assert restored["tonic"] == 2 and not restored["stale"]
    page.click("#undo")
    assert page.locator("#done.on").count() == 1
    page.reload()
    upload_json(page, rows)
    page.wait_for_selector("#play")
    assert backup(page)["songs"] == saved["songs"]
    page.evaluate("localStorage.clear()")
    page.reload()
    upload_json(page, saved)
    page.click("#actions .primary")
    assert backup(page)["songs"] == saved["songs"]
    for width in (1260, 375, 320):
        page.set_viewport_size({"width": width, "height": 940})
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth"), width


def check_input(page):
    # Only the trailing silence changes. A longer source requires explicit selection.
    data = padded_example(extra_ticks=384)
    page.set_input_files(
        "#file", dict(name="long.midi", mimeType="audio/midi", buffer=data)
    )
    page.wait_for_selector("#firstBar")
    page.fill("#firstBar", "2")
    page.click("#actions .primary")
    page.wait_for_selector("#play")
    expected = select_motif(data, span=(384, 1920))
    assert abs(float(page.input_value("#offset")) - 240 / expected.bpm) < 1e-5
    before = backup(page)["songs"]
    assert before[0]["top"] == list(map(list, expected.top))
    page.set_input_files(
        "#file", dict(name="broken.mid", mimeType="audio/midi", buffer=b"bad")
    )
    page.wait_for_selector("#dialog[open]")
    page.click("#close")
    assert backup(page)["songs"] == before


def check_bridge(page):
    page.click("#openStudio")
    studio = page.frame_locator("#studioFrame")
    studio.locator("#welcome").wait_for()
    studio.locator("#back").click()
    page.set_input_files("#file", ROOT / "two-bar.mid")
    page.wait_for_function("midi?.sourceHash")
    page.click("#mfEdit" if page.is_visible("#mfEdit") else "#openStudio")
    studio.locator("#play").wait_for()
    assert studio.locator("#notes .note").count() == len(
        select_motif(padded_example()).top
    )
    studio.locator("#back").click()

    rows = example_rows()
    rows[0]["tonality"] = dict(
        status="confirmed", tonic=2, modes=["ionian", "dorian"], mode=None
    )
    upload_json(page, rows, "#libraryFile")
    page.wait_for_function("midi?.catalog?.id===2")
    page.click("#mfEdit")
    studio.locator("#play").wait_for()
    assert studio.locator("#list .song").count() == 3
    studio.locator(".note.top").first.click()
    studio.locator("#velocity").fill("61")
    studio.locator("#velocity").press("Enter")
    studio.locator("#applyEditor").click()
    page.wait_for_selector("#studio", state="hidden")
    result = page.evaluate("motifSite.select()")
    assert result["top"][0][3] == 61 and result["root"] == rows[0]["root"]
    assert result["tonality"] is None and page.is_disabled("#mfToC")
    assert page.evaluate("modeSite.getConfirmed().stale")
    page.click("#openStudio")
    studio.locator("#undo").click()
    studio.locator("#applyEditor").click()
    page.wait_for_selector("#studio", state="hidden")
    restored = page.evaluate("motifSite.select()")
    assert restored["tonality"]["modes"] == ["ionian", "dorian"]
    assert restored["top"] == rows[0]["top"]
    page.select_option("#mfRoot", "")
    page.click("#mfEdit")
    studio.locator("#play").wait_for()
    assert studio.locator(".note.root").count() == 0
    studio.locator("#applyEditor").click()
    page.wait_for_selector("#studio", state="hidden")
    assert page.locator("#libSong option").count() == 4
    page.click("#openStudio")
    studio.locator("#applyEditor").click()
    page.wait_for_selector("#studio", state="hidden")
    assert page.locator("#libSong option").count() == 4
    page.select_option("#libSong", "0")
    page.wait_for_function("midi?.catalog?.id===2")
    assert page.evaluate("motifSite.select().root") == rows[0]["root"]
    # A partial decision is not sufficient for whole-phrase normalization.
    rows[0]["tonality"]["scope"] = dict(start=0, end=48, ppq=12, tracks=["top"])
    page.reload()
    upload_json(page, rows, "#libraryFile")
    page.wait_for_function("midi?.catalog?.id===2")
    assert page.is_disabled("#mfToC")


def run(browser, lang, catalog):
    errors = []
    page = open_page(browser, lang, errors)
    page.set_input_files(
        "#file", dict(name="four.mid", mimeType="audio/midi", buffer=padded_example())
    )
    page.wait_for_selector("#play")
    check_roll(page)
    page.close()
    page = open_page(browser, lang, errors)
    data = padded_example(mido.MetaMessage("set_tempo", tempo=250000))
    page.set_input_files(
        "#file", dict(name="audio.mid", mimeType="audio/midi", buffer=data)
    )
    page.wait_for_selector("#play")
    check_audio(page)
    page.close()
    for check in (check_input, check_files, check_bridge):
        page = open_page(browser, lang, errors, converter=check is check_bridge)
        check(page)
        page.close()
    if catalog:
        page = open_page(browser, lang, errors)
        check_catalog(page, catalog)
        page.close()
    assert not errors, errors
    print(f"{lang} editor, grid, audio, backups, downloads and converter OK")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", type=Path)
    args = parser.parse_args()
    with sync_playwright() as pw:
        browser = pw.chromium.launch(args=["--mute-audio"])
        for lang in ("zh-CN", "en"):
            run(browser, lang, args.catalog)
        browser.close()
