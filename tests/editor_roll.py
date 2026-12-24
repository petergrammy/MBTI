"""Exercise the editor with the existing notes in tests.test_motif.padded_example."""

from collections import Counter

from playwright.sync_api import Frame, Page


def check_roll(frame: Frame | Page):
    page = frame.page if isinstance(frame, Frame) else frame
    mouse = page.mouse
    keyboard = page.keyboard
    click = frame.click
    select = frame.select_option

    def score():
        notes = frame.locator("#notes .note").evaluate_all(
            "notes => notes.map(({dataset:n}) => [+n.pitch, +n.step, +n.end, +n.velocity])"
        )
        return [tuple(note) for note in notes]

    def fields():
        return [frame.input_value("#" + name) for name in ("pitch", "start", "duration", "velocity")]

    def edit(selector, value):
        frame.fill(selector, str(value))
        frame.press(selector, "Enter")

    def drag(selector, steps, *, resize=False, cancel=False):
        note = frame.locator(selector)
        note.scroll_into_view_if_needed()
        box = note.bounding_box()
        step_width = frame.locator("#plane").bounding_box()["width"] / 192
        x = box["x"] + (box["width"] - 1 if resize else box["width"] / 2)
        y = box["y"] + box["height"] / 2
        mouse.move(x, y)
        mouse.down()
        mouse.move(x + steps * step_width, y, steps=4)
        if cancel:
            keyboard.press("Escape")
        mouse.up()

    click('[data-track="top"]')
    click("#fit")
    original = score()
    assert len(original) == 36 and frame.locator("#keys button").count() == 128
    width = frame.locator("#plane").bounding_box()["width"]
    click("#zoomIn")
    assert frame.locator("#plane").bounding_box()["width"] == 2 * width
    click("#pan")
    viewport = frame.locator("#viewport")
    viewport.scroll_into_view_if_needed()
    before = viewport.evaluate("el => el.scrollLeft")
    drag("#viewport", -3)
    assert viewport.evaluate("el => el.scrollLeft") > before
    assert score() == original
    click("#pan")
    click("#fit")
    original_snap = frame.input_value("#snap")
    select("#snap", "4")
    assert score() == original
    select("#snap", "3")
    drag('.note.top[data-pitch="70"][data-step="15"]', 4)
    assert fields() == ["70", "18", "6", "90"]
    drag(".note.sel", 3, resize=True)
    edit("#velocity", 61)
    assert fields() == ["70", "18", "9", "61"]
    edited = score()
    keyboard.press("Alt+ArrowRight")
    assert fields() == ["70", "19", "9", "61"]
    click("#undo")
    assert score() == edited

    # The previous note on this pitch ends at step 12.
    edit("#start", 10)
    assert frame.is_visible("#toast") and score() == edited
    assert fields() == ["70", "18", "9", "61"]
    drag(".note.sel", 6, cancel=True)
    assert score() == edited and frame.locator(".note.sel").count() == 1

    click("#quantize")
    assert frame.input_value("#qScope") == "selection"
    assert frame.input_value("#qStep") == "3" and frame.is_disabled("#qApply")
    select("#qStep", "4")
    select("#qEdges", "start")
    assert frame.locator("#qPreview td").all_text_contents()[-2:] == ["18–27", "16–25"]
    select("#qEdges", "both")
    assert frame.locator("#qPreview td").all_text_contents()[-2:] == ["18–27", "16–28"]
    select("#qScope", "track")
    assert frame.locator("#qPreview tbody tr").count() == 36
    select("#qStep", "12")
    assert frame.is_visible("#qWarning") and frame.is_disabled("#qApply")
    click("#actions button:first-child")
    assert score() == edited and frame.input_value("#snap") == "3"

    click("#quantize")
    select("#qStep", "4")
    click("#qApply")
    assert fields() == ["70", "16", "12", "61"]
    assert frame.input_value("#snap") == "3"
    assert len(set(edited) - set(score())) == 1
    click("#undo")
    assert score() == edited and fields() == ["70", "18", "9", "61"]

    click("#quantize")
    select("#qScope", "both")
    select("#qStep", "4")
    click("#qApply")
    aligned = score()
    assert all(start % 4 == end % 4 == 0 and start < end for _, start, end, _ in aligned)
    assert Counter((n[0], n[3]) for n in aligned) == Counter((n[0], n[3]) for n in edited)
    click("#undo")
    assert score() == edited
    click("#redo")
    assert score() == aligned
    click("#undo")

    click('.note.top[data-pitch="70"][data-step="0"]', modifiers=["Shift"])
    assert frame.locator(".note.sel").count() == 2
    assert fields() == ["", "", "", ""]
    keyboard.press("Delete")
    assert len(score()) == 34
    click("#undo")
    assert score() == edited and frame.locator(".note.sel").count() == 2
    for _ in range(3):  # velocity, resize and move
        click("#undo")
    assert score() == original
    keyboard.press("Escape")
    select("#snap", original_snap)
