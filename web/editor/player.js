// Top, Root and an optional local recording share a single Web Audio clock.
// Switching the mix changes gains without rescheduling any of the three.
function createPlayer(bank, report, fail) {
  const STEPS = 192, CONTEXT_SECONDS = 2;
  const samples = new Map(), renders = new Map();
  let audio, item, session, frame, audition, referenceGain;
  let recording = null, attaching = false, attachmentId = 0;
  let operation = 0, previewId = 0;
  let left = 0, right = STEPS, position = 0;
  let playingContext = false, loading = false, loop = true;
  let mode = 'top', top = true, root = true, speed = 1;

  const copyNotes = notes => notes.map(note => note.slice());
  const keyFor = pitch => Math.min(108, Math.max(21, Math.round(pitch / 3) * 3));
  const secondsPerStep = () => (item.end - item.start) / STEPS;

  function getAudio() {
    if (!audio) audio = new (window.AudioContext || window.webkitAudioContext)();
    return audio;
  }

  // Cache promises as well as finished buffers. Changing a note invalidates
  // just its own layer. An old, slow render can never overwrite a later edit.
  function cached(cache, key, count, create) {
    let result = cache.get(key);
    if (result) cache.delete(key);
    else {
      result = create().catch(error => {
        if (cache.get(key) === result) cache.delete(key);
        throw error;
      });
    }
    cache.set(key, result);
    if (cache.size > count) cache.delete(cache.keys().next().value);
    return result;
  }

  function sample(pitch) {
    const key = keyFor(pitch);
    return cached(samples, key, 30, () => {
      const data = Uint8Array.from(atob(bank[key]), c => c.charCodeAt(0));
      return audio.decodeAudioData(data.buffer);
    });
  }

  function levels(buffer) {
    let peak = 0, power = 0;
    for (let channel = 0; channel < buffer.numberOfChannels; channel++) {
      const data = buffer.getChannelData(channel);
      for (let i = 0; i < data.length; i++) {
        peak = Math.max(peak, Math.abs(data[i]));
        power += data[i] * data[i];
      }
    }
    return {buffer, peak, rms: Math.sqrt(power / buffer.length / buffer.numberOfChannels)};
  }

  function waveform(buffer, start, frames) {
    const peaks = new Float32Array(STEPS * 4);
    for (let c = 0; c < buffer.numberOfChannels; c++) {
      const data = buffer.getChannelData(c);
      for (let i = 0; i < frames; i++) {
        const bin = Math.floor(i * peaks.length / frames);
        peaks[bin] = Math.max(peaks[bin], Math.abs(data[start + i]));
      }
    }
    const max = Math.max(...peaks);
    return max ? peaks.map(value => 100 * value / max) : peaks;
  }

  // Keep the full recording in memory only for changing the offset. Stretch
  // and analyse just the requested phrase plus up to two seconds either side.
  function selectClip(buffer, name, offset) {
    if (!Number.isFinite(offset) || offset < 0) {
      fail(tr('原声起点必须是非负秒数。', 'Enter a non-negative start time in seconds.'));
      return false;
    }
    const sr = buffer.sampleRate;
    const start = Math.round(offset * sr);
    const frames = Math.max(1, Math.round((item.end - item.start) * sr));
    if (start + frames > buffer.length) {
      const needed = ((start + frames) / sr).toFixed(3);
      const actual = buffer.duration.toFixed(3);
      fail(tr(`原声只有 ${actual} 秒，按当前起点至少需要 ${needed} 秒。`,
              `Audio is ${actual} s long. This start time requires at least ${needed} s.`));
      return false;
    }
    const before = Math.min(start, CONTEXT_SECONDS * sr);
    const after = Math.min(buffer.length - start - frames, CONTEXT_SECONDS * sr);
    const clip = audio.createBuffer(buffer.numberOfChannels, before + frames + after, sr);
    for (let c = 0; c < buffer.numberOfChannels; c++) {
      const part = buffer.getChannelData(c).subarray(start - before, start + frames + after);
      clip.copyToChannel(part, c);
    }
    recording = {
      name, buffer, offset, clip, before, after,
      peaks: waveform(buffer, start, frames), variants: new Map()
    };
    refreshRecording();
    return true;
  }

  function refreshRecording() {
    attachmentId++;
    attaching = false;
    if (!recording) mode = 'top';
    if (playingContext) stop();
    else if (session || loading) start(false, true);
    else update();
  }

  async function attach(file, offset = 0) {
    if (!item || !file) return false;
    const id = ++attachmentId;
    attaching = true;
    update();
    try {
      const bytes = await file.arrayBuffer();
      if (id !== attachmentId) return false;
      const buffer = await getAudio().decodeAudioData(bytes);
      if (id !== attachmentId) return false;
      return selectClip(buffer, file.name, offset);
    } catch {
      if (id === attachmentId) {
        fail(tr('无法读取原声，请选择浏览器支持的音频文件。',
                'Could not read this recording. Choose an audio format your browser supports.'));
      }
      return false;
    } finally {
      if (id === attachmentId) {
        attaching = false;
        update();
      }
    }
  }

  // Overlap-add adjacent short frames, matching the phase of the shared part
  // by local normalized correlation. One offset for both stereo channels.
  // Frame centers stay close to the source clock even over a long phrase.
  function slowRecording(raw, rate, length) {
    if (rate === 1) return raw;
    const sr = raw.sampleRate;
    const result = audio.createBuffer(raw.numberOfChannels, length, sr);
    const input = Array.from({length: raw.numberOfChannels}, (_, i) => raw.getChannelData(i));
    const output = input.map((_, i) => result.getChannelData(i));
    const hop = Math.min(Math.round(.023 * sr), Math.floor(raw.length / 2));
    if (!hop) {
      output.forEach((channel, i) => channel.fill(input[i][0]));
      return result;
    }
    const radius = Math.round(.008 * sr);
    const stride = Math.max(1, Math.round(sr / 6400));
    const fade = Float32Array.from({length: hop}, (_, i) => .5 - .5 * Math.cos(Math.PI * i / hop));
    let previous = 0;
    for (let at = 0; at < length; at += hop) {
      const size = Math.min(hop * 2, length - at);
      const end = raw.length - size;
      const center = Math.min(end, Math.max(0, Math.round((at + hop) * rate - hop)));
      let best = center, score = -Infinity;
      if (at > 0 && size > hop) {
        const low = Math.max(0, center - radius), high = Math.min(end, center + radius);
        function test(offset) {
          let product = 0, power = 1e-9, reference = 1e-9;
          for (const wave of input) {
            for (let k = 0; k < hop; k += stride) {
              const a = wave[previous + hop + k], b = wave[offset + k];
              product += a * b;
              reference += a * a;
              power += b * b;
            }
          }
          const match = product / Math.sqrt(power * reference) - .045 * Math.abs(offset - center) / radius;
          if (match > score) {
            score = match;
            best = offset;
          }
        }
        for (let j = low; j <= high; j += stride) test(j);
        const coarse = best;
        for (let j = Math.max(low, coarse - stride); j <= Math.min(high, coarse + stride); j++) test(j);
      }
      for (let c = 0; c < input.length; c++) {
        const source = input[c], dst = output[c];
        for (let k = 0; k < size; k++) {
          const blend = at && k < hop ? fade[k] : 1;
          dst[at + k] += (source[best + k] - dst[at + k]) * blend;
        }
      }
      previous = best;
    }
    return result;
  }

  function recordingTrack(length) {
    if (!recording) return null;
    const {variants, clip, before, after} = recording;
    if (!variants.has(speed)) {
      // Round each side separately so the loop itself always has exactly as
      // many samples as the MIDI layers, even after stretching.
      const pre = Math.round(before / speed);
      const frames = pre + length + Math.round(after / speed);
      const data = slowRecording(clip, speed, frames);
      variants.set(speed, {...levels(data), leadIn: pre / clip.sampleRate});
    }
    return variants.get(speed);
  }

  function piano(notes, length) {
    const key = length + '/' + JSON.stringify(notes);
    return cached(renders, key, 5, async () => {
      if (!notes.length) return levels(audio.createBuffer(1, length, audio.sampleRate));
      const buffers = await Promise.all(notes.map(n => sample(n[0])));
      const Context = window.OfflineAudioContext || window.webkitOfflineAudioContext;
      const ctx = new Context(1, length, audio.sampleRate);
      const unit = length / audio.sampleRate / STEPS;
      notes.forEach(([pitch, start, end, velocity], index) => {
        const source = ctx.createBufferSource(), output = ctx.createGain();
        source.buffer = buffers[index];
        source.playbackRate.value = 2 ** ((pitch - keyFor(pitch)) / 12);
        const at = start * unit, release = end * unit;
        output.gain.setValueAtTime(0, at);
        output.gain.linearRampToValueAtTime((velocity / 127) ** 1.35, Math.min(release, at + .004));
        output.gain.setTargetAtTime(0, release, .045);
        source.connect(output).connect(ctx.destination);
        source.start(at);
        source.stop(release + .3);
      });
      return levels(await ctx.startRendering());
    });
  }

  function prepare() {
    const length = Math.max(1, Math.round((item.end - item.start) * audio.sampleRate / speed));
    const raw = recordingTrack(length);
    return Promise.all([piano(item.top, length), piano(item.root, length), raw]);
  }

  function mix(initial = false) {
    if (!session) return;
    const {voices, pianoGain, rawGain} = session;
    const gain = mode === 'source' ? 0 : pianoGain * (mode === 'both' ? .59 : 1);
    const weights = [
      top ? gain : 0,
      root ? gain : 0,
      mode === 'top' ? 0 : rawGain * (mode === 'both' ? .41 : 1)
    ];
    for (const {volume, index} of voices) {
      const value = session.context ? rawGain : weights[index];
      if (initial) volume.value = value;
      else {
        volume.cancelScheduledValues(audio.currentTime);
        volume.setTargetAtTime(value, audio.currentTime, .005);
      }
    }
  }

  function cursor(s, now) {
    const elapsed = Math.max(0, now - s.when);
    const fraction = s.offset + elapsed / s.duration;
    return s.start + s.span * (s.repeat ? fraction % 1 : Math.min(1, fraction));
  }

  function update() {
    if (!item) return;
    let step = position;
    if (session) step = cursor(session, audio.currentTime);
    else if (playingContext) step = -recording.before / recording.clip.sampleRate / secondsPerStep();
    if (!playingContext) position = step;
    report({
      playing: !!session, loading, context: playingContext,
      seconds: step * secondsPerStep(), step, mode, top, root, loop, speed,
      hasSource: !!recording, sourceName: recording?.name ?? '',
      offset: recording?.offset ?? 0, attaching
    });
  }

  function animate() {
    update();
    if (session) frame = requestAnimationFrame(animate);
  }

  function release(s, when) {
    const gain = s.master.gain;
    gain.cancelScheduledValues(when);
    gain.setValueAtTime(gain.value, when);
    gain.linearRampToValueAtTime(0, when + .006);
    for (const {source} of s.voices) {
      source.onended = null;
      source.stop(when + .009);
    }
  }

  function halt() {
    operation++;
    loading = false;
    cancelAnimationFrame(frame);
    if (session) release(session, audio.currentTime);
    session = null;
    playingContext = false;
  }

  function stop() {
    halt();
    position = left;
    update();
  }

  function install(tracks, preserve) {
    const [lead, bass, raw] = tracks;
    const previous = session, context = playingContext;
    const when = audio.currentTime + .014;
    const unit = secondsPerStep();
    const start = context ? -raw.leadIn * speed / unit : left;
    const span = context ? raw.buffer.duration * speed / unit : right - left;
    const duration = context ? raw.buffer.duration : lead.buffer.duration * span / STEPS;
    const repeat = !context && loop;
    let step = context ? start : position;
    if (preserve && previous) step = cursor(previous, when);
    if (step >= start + span && preserve && !repeat) return stop();
    const offset = Math.max(0, (step - start) / span) % 1;
    const master = audio.createGain();
    master.connect(audio.destination);
    if (previous) {
      release(previous, when);
      master.gain.setValueAtTime(0, when);
      master.gain.linearRampToValueAtTime(1, when + .006);
    }
    const layers = context ? [2] : raw ? [0, 1, 2] : [0, 1];
    const voices = layers.map(index => {
      const source = audio.createBufferSource(), out = audio.createGain();
      source.buffer = tracks[index].buffer;
      source.loop = repeat;
      source.loopStart = context ? 0 : lead.buffer.duration * left / STEPS + (index === 2 ? raw.leadIn : 0);
      source.loopEnd = Math.min(source.buffer.duration, source.loopStart + duration);
      source.connect(out).connect(master);
      return {source, volume: out.gain, index};
    });
    // Keep the listening level fixed across edits. Renormalizing after each
    // change would cancel velocity edits, especially on a single-note take.
    if (referenceGain == null) {
      referenceGain = Math.min(2, .11 / Math.max(lead.rms, bass.rms, .01));
    }
    const pianoGain = Math.min(referenceGain, .9 / (lead.peak + bass.peak));
    const rawGain = raw ? Math.min(.12 / Math.max(raw.rms, .01), .9 / raw.peak) : 0;
    const current = {master, voices, pianoGain, rawGain, when, start, span, offset, duration, repeat, context};
    session = current;
    loading = false;
    mix(true);
    voices[0].source.onended = () => { if (session === current) stop(); };
    for (const {source} of voices) {
      const at = source.loopStart + offset * duration;
      if (repeat) source.start(when, at);
      else source.start(when, at, (1 - offset) * duration);
    }
    cancelAnimationFrame(frame);
    animate();
  }

  // Keep the old clock live while a modified take is rendering. At handoff,
  // align both the old and new timelines at the *same future sample time*.
  async function start(context = false, preserve = false) {
    if (!item) return;
    if (!preserve) halt();
    const id = ++operation;
    playingContext = context;
    loading = !session;
    update();
    try {
      const ready = getAudio().resume();
      const [tracks] = await Promise.all([prepare(), ready]);
      if (operation === id) install(tracks, preserve);
    } catch (error) {
      if (operation !== id) return;
      stop();
      console.error(error);
      fail(tr('无法播放，请检查浏览器的音频权限。',
              'Playback failed. Check your browser’s audio permissions.'));
    }
  }

  function seek(step) {
    const active = !!session || loading;
    halt();
    position = Math.max(left, Math.min(right, step));
    if (active) return start();
    update();
  }

  function silencePreview() {
    previewId++;
    if (!audition) return;
    const now = audio.currentTime;
    audition.gain.cancelScheduledValues(now);
    audition.gain.setTargetAtTime(0, now, .003);
    audition.source.stop(now + .02);
    audition = null;
  }

  async function preview(pitch, velocity = 85) {
    silencePreview();
    const id = previewId;
    try {
      const ready = getAudio().resume();
      const [buffer] = await Promise.all([sample(pitch), ready]);
      if (id !== previewId) return;
      const source = audio.createBufferSource(), out = audio.createGain();
      source.buffer = buffer;
      source.playbackRate.value = 2 ** ((pitch - keyFor(pitch)) / 12);
      const when = audio.currentTime;
      out.gain.setValueAtTime(0, when);
      out.gain.linearRampToValueAtTime((velocity / 127) ** 1.35, when + .004);
      out.gain.setTargetAtTime(0, when + .2, .035);
      source.connect(out).connect(audio.destination);
      audition = {source, gain: out.gain};
      source.onended = () => { if (audition?.source === source) audition = null; };
      source.start(when);
      source.stop(when + .42);
    } catch (error) {
      if (id === previewId) fail(tr('无法预听当前音符。', 'Could not preview this note.'));
    }
  }

  function hasRecording() {
    if (recording) return true;
    fail(tr('请先选择原声音频。', 'Choose a recording first.'));
    return false;
  }

  return {
    load(row) {
      silencePreview();
      attachmentId++;
      attaching = false;
      recording = null;
      mode = 'top';
      top = root = true;
      referenceGain = null;
      item = {...row, top: copyNotes(row.top), root: copyNotes(row.root)};
      left = 0;
      right = STEPS;
      stop();
    },
    attach,
    detach() {
      recording = null;
      refreshRecording();
      return true;
    },
    setOffset(seconds) {
      return hasRecording() && selectClip(recording.buffer, recording.name, seconds);
    },
    waveform() { return recording?.peaks ?? []; },
    setNotes(lead, bass) {
      item = {...item, top: copyNotes(lead), root: copyNotes(bass)};
      if (!playingContext && (session || loading)) return start(false, true);
      update();
    },
    listen(next) {
      if (next !== 'top' && !hasRecording()) return;
      mode = next;
      if (playingContext || (!session && !loading)) return start();
      mix();
      update();
    },
    setRoot(enabled) { root = enabled; mix(); update(); },
    setTop(enabled) { top = enabled; mix(); update(); },
    toggle() {
      if (!session && !loading) return start();
      update();
      halt();
      update();
    },
    context() {
      if (!hasRecording()) return;
      if (playingContext) stop();
      else return start(true);
    },
    seek,
    setRange(begin, end) {
      if (!(begin >= 0 && begin < end && end <= STEPS)) return;
      left = begin;
      right = end;
      return seek(left);
    },
    setLoop(enabled) {
      loop = enabled;
      if (session && !playingContext) return start(false, true);
      update();
    },
    setSpeed(rate) {
      if (![.5, .75, 1].includes(rate)) return;
      speed = rate;
      if (session || loading) return start(playingContext, true);
      update();
    },
    preview,
    stop() { silencePreview(); stop(); }
  };
}
