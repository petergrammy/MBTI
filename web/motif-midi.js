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

  // Both the converter and the editor clip and round notes with the same rules.
  // Only the editor permits trailing silence after the file ends.
  function excerpt(midi, bar, topId, rootId, pad = false) {
    const grid = GRID, steps = STEPS;
    const tr = (cn, english) => en ? english : cn;
    function require(ok, cn, english) {
      if (!ok) throw Error(tr(cn, english));
    }
    const start = (bar-1)*4*midi.ppq, end = start+16*midi.ppq;
    require(Number.isInteger(bar) && bar>=1 && (end<=midi.endTick || (pad && start<midi.endTick)),
      '从所选小节起需要完整的 16 拍。','The selected window needs 16 complete beats.');
    const meter = midi.meters.findLast(m=>m.tick<=start);
    require(meter && midi.meters.filter(m=>m===meter || (m.tick>start && m.tick<end))
      .every(m=>m.numerator===4 && m.denominator===4) &&
      midi.meters.filter(m=>m.tick<start).every(m=>m.numerator===4 && m.denominator===4),
      '请选择连续的 4/4 小节。','Choose four bars in continuous 4/4.');
    const micros = midi.tempos.findLast(([t])=>t<=start)[1];
    require(midi.tempos.every(([t,v])=>t<=start || t>=end || v===micros),
      '选段内有变速，请选择匀速片段。','Choose a passage with a single tempo.');
    require((topId!=='' || pad) && topId!==rootId, '请选择不同的 Top 和 Root 轨。','Choose Top and a different or empty Root.');
    const carried_in=[], carried_out=[];
    function layer(id, name) {
      if (id==='') return [];
      const snap = t => Math.round((t-start)*grid/midi.ppq);
      const notes=[];
      for (const note of midi.groups[Number(id)].notes) {
        if (note.start>=end || note.end<=start) continue;
        if (note.start<start) carried_in.push([name,note.pitch]);
        if (note.end>end) carried_out.push([name,note.pitch]);
        const on = Math.max(0,Math.min(steps-1,snap(note.start)));
        const off = Math.min(steps, Math.max(on+1,snap(note.end)));
        notes.push([note.pitch,on,off,note.velocity]);
      }
      return MotifMidi.validate(notes,name);
    }
    const top = layer(topId,'Top'), root = layer(rootId,'Root');
    require(top.length>0 || (pad && root.length),'选段没有 Top 音符。','The selected Top is empty.');
    const full = start===0 && end===midi.endTick &&
      midi.groups.every((g,i)=>[topId,rootId].includes(String(i)));
    const offset = midi.tempos.reduce((seconds,[tick,tempo],i) => {
      if (tick >= start) return seconds;
      const stop = Math.min(start, midi.tempos[i+1]?.[0] ?? start);
      return seconds + (stop-tick)*tempo/(1e6*midi.ppq);
    },midi.sourceStart ?? 0);
    return {top, root, bpm:60000000/micros, start:offset, carried_in, carried_out, full};
  }

  function coversPhrase(label, hasRoot) {
    if (!label?.scope) return true;
    const {start,end,ppq,tracks}=label.scope;
    if (start!==0 || !Number.isInteger(ppq) || ppq<=0 || end!==16*ppq ||
        !Array.isArray(tracks) || new Set(tracks).size!==tracks.length) return false;
    if (tracks.length===2 && tracks.includes('top') && tracks.includes('root')) return true;
    return tracks.length===(hasRoot?2:1) && (hasRoot || tracks[0]!=='root');
  }
  return {encode, validate, excerpt, coversPhrase};
})();
