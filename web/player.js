"use strict";
// Convert the original MIDI ticks in both directions. Export quantization never changes playback.
function makePerformance(midi, choice, shift) {
  const groups = choice === "all" ? midi.groups : [midi.groups[Number(choice)]];
  const endTick = choice === "all" ? midi.endTick : groups[0].endTick;
  const changes = [];
  let seconds = 0, lastTick = 0, secondsPerTick = 0;
  for (const [tick, micros] of midi.tempos) {
    seconds += (tick - lastTick) * secondsPerTick;
    secondsPerTick = micros / 1e6 / midi.ppq;
    changes.push({tick, seconds, secondsPerTick});
    lastTick = tick;
  }

  function segment(value, field) {
    let low = 0, high = changes.length;
    while (high - low > 1) {
      const mid = Math.floor((low + high) / 2);
      if (changes[mid][field] <= value) low = mid;
      else high = mid;
    }
    return changes[low];
  }
  function timeAt(tick) {
    const c = segment(tick, "tick");
    return c.seconds + (tick - c.tick) * c.secondsPerTick;
  }
  function beatAt(seconds) {
    const c = segment(seconds, "seconds");
    return (c.tick + (seconds - c.seconds) / c.secondsPerTick) / midi.ppq;
  }

  const notes = [], keys = new Set();
  let duration = Math.max(0.05, timeAt(endTick));
  for (const group of groups) {
    for (const n of group.notes) {
      const pitch = n.pitch + shift;
      const key = Math.min(108, Math.max(21, Math.round(pitch / 3) * 3));
      const start = timeAt(n.start), end = Math.max(start + 0.025, timeAt(n.end));
      const rate = 2 ** ((pitch - key) / 12);
      notes.push({start, end, key, rate, velocity:n.velocity});
      keys.add(key);
      duration = Math.max(duration, end);
    }
  }
  notes.sort((a,b) => a.start - b.start);
  return {notes, keys, duration, beatAt, timeAt, beats:endTick / midi.ppq};
}

function createPiano() {
  const zh = document.documentElement.lang === "zh-CN";
  const labels = zh ? ["钢琴播放", "暂停", "继续", "准备中"] : ["Play piano", "Pause", "Resume", "Loading"];
  const play = $("play"), stop = $("stop"), seek = $("seek"), loop = $("loop");
  const cache = new Map(), voices = new Set();
  let audio, output, samples, score;
  let position = 0, origin = 0, cycle = 0, cursor = 0, generation = 0;
  let loading = false, playing = false, timer, frame;

  function clock(t) {
    const tenths = Math.round(t * 10);
    return Math.floor(tenths / 600) + ":" + String(Math.floor(tenths / 10) % 60).padStart(2, "0") + "." + tenths % 10;
  }
  function display() {
    const total = score ? score.duration : 0;
    seek.value = position;
    $("time").textContent = clock(position) + " / " + clock(total);
    seek.setAttribute("aria-valuetext", $("time").textContent);
    movePlayhead(score ? score.beatAt(position) : 0);
  }
  function controls() {
    play.disabled = !score || loading;
    play.classList.toggle("playing", playing);
    $("playText").textContent = labels[loading ? 3 : playing ? 1 : position > 0 ? 2 : 0];
    stop.disabled = !score || !(playing || loading || position);
    seek.disabled = loop.disabled = !score;
  }
  function sample(key) {
    if (!samples) samples = JSON.parse($("pianoBank").textContent);
    if (!cache.has(key)) {
      const bytes = Uint8Array.from(atob(samples[key]), c => c.charCodeAt(0));
      const decoded = audio.decodeAudioData(bytes.buffer).catch(error => {
        cache.delete(key);
        throw error;
      });
      cache.set(key, decoded);
    }
    return cache.get(key);
  }
  function enableAudio() {
    if (!audio) {
      const Context = window.AudioContext || window.webkitAudioContext;
      audio = new Context();
      output = audio.createDynamicsCompressor();
      output.threshold.value = -9;
      output.knee.value = 8;
      output.connect(audio.destination);
    }
    return audio.resume();
  }
  // Unlock audio while the file picker still has a user gesture (especially on mobile).
  $("file").addEventListener("click", () => {
    try { enableAudio().catch(() => {}); } catch { /* start() can still report unsupported audio */ }
  });
  let buffers = new Map();
  function noteOn(note, when, elapsed) {
    const buffer = buffers.get(note.key);
    const offset = elapsed * note.rate;
    if (offset >= buffer.duration) return;
    const source = audio.createBufferSource(), volume = audio.createGain();
    source.buffer = buffer;
    source.playbackRate.value = note.rate;
    const level = 0.68 * (note.velocity / 127) ** 1.35;
    const release = when + note.end - note.start - elapsed;
    volume.gain.setValueAtTime(0, when);
    volume.gain.linearRampToValueAtTime(level, Math.min(release, when + 0.004));
    volume.gain.setTargetAtTime(0, release, 0.055);
    source.connect(volume).connect(output);
    source.start(when, offset);
    source.stop(release + 0.35);
    const voice = {source, volume};
    voices.add(voice);
    source.onended = () => voices.delete(voice);
  }
  function halt(at) {
    generation++;
    playing = loading = false;
    clearInterval(timer);
    cancelAnimationFrame(frame);
    for (const {source, volume} of voices) {
      const now = audio.currentTime;
      volume.gain.cancelScheduledValues(now);
      volume.gain.setTargetAtTime(0, now, 0.005);
      source.stop(now + 0.03);
    }
    voices.clear();
    position = at;
    controls();
    display();
  }

  // Schedule ahead across loop boundaries so the first attack does not wait for a UI timer.
  function schedule() {
    const now = audio.currentTime;
    const current = Math.floor((now - origin) / score.duration);
    if (!loop.checked && current >= 1) {
      clearInterval(timer);
      cancelAnimationFrame(frame);
      playing = false;
      position = 0;
      controls();
      display();
      return;
    }
    if (cycle < current) {
      cycle = current;
      cursor = 0;
    }
    while (origin + cycle * score.duration < now + 0.35) {
      const base = origin + cycle * score.duration;
      while (cursor < score.notes.length) {
        const note = score.notes[cursor];
        const start = base + note.start;
        if (start >= now + 0.35) return;
        cursor++;
        if (base + note.end > now) noteOn(note, Math.max(start, now), Math.max(0, now - start));
      }
      if (!loop.checked) return;
      cycle++;
      cursor = 0;
    }
  }
  function animate() {
    const elapsed = Math.max(0, audio.currentTime - origin);
    position = loop.checked ? elapsed % score.duration : Math.min(score.duration, elapsed);
    display();
    frame = requestAnimationFrame(animate);
  }
  async function start() {
    if (!score || loading || playing) return;
    const id = ++generation;
    $("playError").textContent = "";
    loading = true;
    controls();
    try {
      // Some browsers require an explicit button tap after the file picker closes.
      const ready = enableAudio();
      const keys = [...score.keys];
      const [data] = await Promise.all([
        Promise.all(keys.map(sample)),
        Promise.race([ready, new Promise(resolve => setTimeout(resolve, 1200))])
      ]);
      if (generation !== id) return;
      if (audio.state !== "running") throw Error();
      buffers = new Map(keys.map((key,i) => [key,data[i]]));
      loading = false;
      playing = true;
      if (position >= score.duration) position = 0;
      origin = audio.currentTime + 0.02 - position;
      cycle = cursor = 0;
      controls();
      timer = setInterval(schedule, 50);
      schedule();
      if (playing) animate();
    } catch (error) {
      if (generation !== id) return;
      halt(position);
      $("playError").textContent = zh ? "请点击钢琴播放，或检查浏览器的音频权限。" : "Press Play piano or check the browser's audio permissions.";
    }
  }
  play.onclick = () => playing ? halt(position) : start();
  stop.onclick = () => halt(0);
  loop.onchange = () => {
    if (playing && !loop.checked) {
      // Cancel notes queued for a future cycle and finish just the current pass.
      halt(position);
      start();
    }
  };
  let resumeAfterSeek = false;
  seek.oninput = () => {
    resumeAfterSeek ||= playing || loading;
    halt(Number(seek.value));
  };
  seek.onchange = () => {
    if (resumeAfterSeek) start();
    resumeAfterSeek = false;
  };
  return {
    async preview(pitch, velocity, duration) {
      const id = generation;
      const key = Math.min(108, Math.max(21, Math.round(pitch / 3) * 3));
      await enableAudio();
      const buffer = await sample(key);
      if (generation !== id || audio.state !== "running") return;
      buffers.set(key, buffer);
      noteOn({key, velocity, rate:2 ** ((pitch-key)/12), start:0, end:duration}, audio.currentTime, 0);
    },
    load(next, autoplay) {
      const restart = autoplay || playing || loading;
      resumeAfterSeek = false;
      score = next;
      seek.max = next ? next.duration : 1;
      $("playError").textContent = "";
      halt(0);
      if (next && restart) start();
    }
  };
}
