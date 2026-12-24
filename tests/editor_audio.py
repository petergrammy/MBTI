"""Offline recording and MIDI playback checks for the standalone editor."""

from base64 import b64decode
from math import isclose


# Observe the real source nodes and output gains. Leave decoding, offline
# rendering, the audio clock and all playback controls to the browser.
PROBE = """
() => {
  const create = AudioContext.prototype.createBufferSource;
  const voices = [];
  AudioContext.prototype.createBufferSource = function() {
    const node = create.call(this);
    const connect = node.connect.bind(node), start = node.start.bind(node);
    const voice = {node, ended: false};
    node.connect = output => {
      voice.gain = output.gain;
      return connect(output);
    };
    node.start = (when, offset, ...rest) => {
      voices.push(Object.assign(voice, {when, offset}));
      return start(when, offset, ...rest);
    };
    node.addEventListener('ended', () => voice.ended = true);
    return node;
  };
  window.audioProbe = {
    voices,
    active: () => voices.filter(v => !v.ended),
    remove() {
      AudioContext.prototype.createBufferSource = create;
      delete window.audioProbe;
    }
  };
}
"""


def check_audio(page):
    """Start with padded_example at 250000 µs/beat, loop on, and no recording."""
    page.evaluate(PROBE)
    try:
        _exercise_controls(page)
    finally:
        page.evaluate("audioProbe.remove()")


def _exercise_controls(page):
    def active(count):
        page.wait_for_function("n => audioProbe.active().length === n", arg=count)

    def edit(field, value):
        page.fill(field, str(value))
        page.press(field, "Tab")

    def synchronized(rate, begin=0, end=4):
        # Wait for the previous voices to finish their crossfade as well.
        page.wait_for_function(
            """seconds => audioProbe.active().length === 3 &&
               audioProbe.active().every(({node}) => node.loop &&
                 Math.abs(node.loopEnd - node.loopStart - seconds) < .0001)""",
            arg=(end - begin) / rate,
        )
        top, root, recording = page.evaluate(
            "audioProbe.active().map(v => [v.when, v.offset, v.node.loopStart])"
        )
        assert top == root and top[0] == recording[0]
        assert isclose(recording[1] - top[1], 0.5 / rate, abs_tol=0.0001)
        assert isclose(top[2], begin / rate, abs_tol=0.0001)
        assert isclose(recording[2], (begin + 0.5) / rate, abs_tol=0.0001)

    assert page.is_disabled("[data-mode=source]") and page.is_disabled("#context")
    page.click("#play")
    active(2)
    page.click("#reset")
    active(0)

    # Use a single six-second piano sample already packaged in the editor.
    sample = b64decode(
        page.evaluate("JSON.parse(document.getElementById('bank').textContent)[60]")
    )
    with page.expect_file_chooser() as chooser:
        page.click("#attach")
    chooser.value.set_files(dict(name="key.mp3", mimeType="audio/mpeg", buffer=sample))
    page.wait_for_selector("#detach:visible")
    assert "key.mp3" in page.inner_text("#audioName")
    wave = page.locator("#wave canvas")
    before = wave.evaluate("canvas => canvas.toDataURL()")
    edit("#offset", 0.5)
    assert wave.evaluate("canvas => canvas.toDataURL()") != before

    # Reject an offset beyond the available duration and a corrupt replacement.
    edit("#offset", 3)
    assert float(page.input_value("#offset")) == 0.5
    message = page.inner_text("#toast")
    assert "7.000" in message
    page.set_input_files(
        "#audioFile", dict(name="bad.mp3", mimeType="audio/mpeg", buffer=b"invalid")
    )
    page.wait_for_function(
        "old => document.getElementById('toast').textContent !== old", arg=message
    )
    assert "key.mp3" in page.inner_text("#audioName")

    page.click("[data-mode=source]")
    synchronized(1)
    starts = page.evaluate("audioProbe.voices.length")
    for mode, piano, original in (
        ("source", False, True),
        ("both", True, True),
        ("top", True, False),
    ):
        page.click(f"[data-mode={mode}]")
        page.wait_for_function(
            """([piano, original]) => {
              const [top, root, audio] = audioProbe.active();
              return [top, root].every(v => (v.gain.value > .001) === piano)
                && (audio.gain.value > .001) === original;
            }""",
            arg=[piano, original],
        )
        assert page.evaluate("audioProbe.voices.length") == starts

    for speed in (".75", ".5", "1"):
        page.select_option("#speed", speed)
        synchronized(float(speed))

    page.click('[data-range="96,192"]')
    synchronized(1, begin=2)
    page.click('[data-range="0,192"]')
    synchronized(1)

    # Editing a velocity should replace only the rendered Top buffer, while
    # keeping the unchanged Root and recording at the same playback position.
    page.click(".note.top[data-index='0']")
    page.evaluate("audioProbe.before = audioProbe.active().map(v => v.node.buffer)")
    edit("#velocity", 61)
    page.wait_for_function(
        "audioProbe.active()[0]?.node.buffer !== audioProbe.before[0]"
    )
    synchronized(1)
    assert page.evaluate(
        "audioProbe.active().slice(1).every((v, i) => v.node.buffer === audioProbe.before[i+1])"
    )
    page.click("#reset")
    active(0)
    page.click("#undo")

    page.click("#context")
    active(1)
    assert page.evaluate("!audioProbe.active()[0].node.loop")
    page.click("#detach")
    active(0)
    assert page.is_disabled("[data-mode=source]")
    assert page.is_disabled("[data-mode=both]")
    assert page.is_disabled("#context") and page.is_hidden("#detach")
    edit("#offset", 0)
