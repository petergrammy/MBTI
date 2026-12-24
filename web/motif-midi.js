const MotifMidi = (() => {
  const en = document.documentElement.lang === 'en';
  const PPQ = 480, GRID = 12, STEPS = 192;
  const TICKS_PER_STEP = PPQ / GRID;
  const utf8 = new TextEncoder();

  const u16be = n => [n >>> 8, n & 255];
  const u32be = n => [...u16be(n >>> 16), ...u16be(n & 65535)];
  const inRange = (value, low, high) => Number.isInteger(value) && value >= low && value <= high;

  function ensure(ok, message) {
    if (!ok) throw new Error(en ? 'Invalid motif. Check MIDI range, note lengths, same-pitch overlaps and tempo.' : message);
  }

  function join(chunks) {
    const data = new Uint8Array(chunks.reduce((size, chunk) => size + chunk.length, 0));
    let position = 0;
    for (const chunk of chunks) {
      data.set(chunk, position);
      position += chunk.length;
    }
    return data;
  }

  function validate(notes, name) {
    ensure(Array.isArray(notes), name + ' 轨音符列表无效。');
    for (const note of notes) {
      ensure(Array.isArray(note) && note.length === 4, name + ' 轨音符格式无效。');
      const [pitch, start, end, velocity] = note;
      ensure(inRange(pitch, 0, 127) && inRange(velocity, 1, 127), name + ' 轨音高或力度超出 MIDI 范围。');
      ensure(inRange(start, 0, STEPS - 1) && inRange(end, start + 1, STEPS),
        name + ' 轨音符起止必须在四小节内，且时值至少一格。');
    }
    const ordered = [...notes].sort((a, b) => a[1] - b[1] || a[0] - b[0]);
    const releases = new Uint16Array(128);
    for (const [pitch, start, end] of ordered) {
      ensure(releases[pitch] <= start, name + ' 轨同一音高的音符不可重叠，请检查音高 ' + pitch + '。');
      releases[pitch] = end;
    }
    return ordered;
  }

  function varlen(value) {
    const bytes = [value & 127];
    while ((value >>>= 7)) bytes.unshift(128 | (value & 127));
    return bytes;
  }

  function makeTrack(name, events) {
    const bytes = [0, 255, 3, name.length, ...utf8.encode(name)];
    let tick = 0;
    for (const [time, ...message] of events) {
      bytes.push(...varlen(time - tick), ...message);
      tick = time;
    }
    bytes.push(...varlen(STEPS * TICKS_PER_STEP - tick), 255, 47, 0);
    return join([utf8.encode('MTrk'), u32be(bytes.length), bytes]);
  }

  function noteTrack(name, notes, channel) {
    const events = [];
    for (const [pitch, start, end, velocity] of validate(notes, name)) {
      events.push([start * TICKS_PER_STEP, 0x90 + channel, pitch, velocity]);
      events.push([end * TICKS_PER_STEP, 0x80 + channel, pitch, 0]);
    }
    // At a retrigger, send the note-off (0x80) before the note-on (0x90).
    events.sort((a, b) => a[0] - b[0] || a[1] - b[1] || a[2] - b[2]);
    return makeTrack(name, events);
  }

  function encode(row, topOnly = false) {
    ensure(row && Number.isFinite(row.bpm) && row.bpm > 0, '请设置有效的 BPM。');
    const tempo = Math.round(60000000 / row.bpm);
    ensure(inRange(tempo, 1, 0xffffff), '当前速度超出 MIDI 能表示的范围。');
    const metadata = [
      [0, 255, 88, 4, 4, 2, 24, 8],
      [0, 255, 81, 3, ...u32be(tempo).slice(1)]
    ];
    if (Number.isFinite(row.start) && Number.isFinite(row.end)) {
      const marker = utf8.encode('Source ' + row.start.toFixed(4) + 's - ' + row.end.toFixed(4) + 's');
      metadata.push([0, 255, 6, ...varlen(marker.length), ...marker]);
    }
    const tracks = [makeTrack('Tempo', metadata)];
    if (!topOnly) tracks.push(noteTrack('Root', row.root, 0));
    tracks.push(noteTrack('Top', row.top, 1));
    return join([utf8.encode('MThd'), u32be(6), u16be(1), u16be(tracks.length), u16be(PPQ), ...tracks]);
  }

  return {encode, validate};
})();
