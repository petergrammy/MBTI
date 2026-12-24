// Keep the fixed four-bar representation separate from the legacy variable-length roll.
window.motifSite = (() => {
  'use strict';
  const zh = document.documentElement.lang === 'zh-CN';
  const tr = (cn, en) => zh ? cn : en;
  const grid = 12, steps = 192;
  const host = $('motifHost');
  let current = null, records = [], active = null;

  $('libraryHost').innerHTML = `
    <div class="lib-actions">
      <input type="file" class="sr" id="libraryFile" accept=".json,application/json">
      <label for="libraryFile" class="lib-button">${tr('打开曲库或动机 JSON','Open catalog or motif JSON')}</label>
      <span id="libCount"></span>
    </div>
    <div id="libNav" hidden>
      <button type="button" id="libBack" aria-label="${tr('上一首','Previous')}">‹</button>
      <select id="libSong" aria-label="${tr('曲库','Catalog')}"></select>
      <button type="button" id="libNext" aria-label="${tr('下一首','Next')}">›</button>
    </div>
    <p id="libError" class="error" role="alert"></p>`;
  host.innerHTML = `
    <details id="motifPanel">
      <summary>${tr('四小节动机','Four-bar motif')} <span id="motifSummary"></span></summary>
      <div class="mf-content">
        <div class="mf-grid">
          <label>Top<select id="mfTop"></select></label>
          <label>Root<select id="mfRoot"></select></label>
          <label>${tr('起始小节','First bar')}<input id="mfBar" type="number" value="1" min="1" step="1"></label>
        </div>
        <div id="mfInfo" role="status"></div>
        <div class="mf-options">
          <label><input type="checkbox" id="mfToC">${tr('用已确认主音将数组移到 C','Shift arrays to C using the confirmed tonic')}</label>
          <span id="mfShift"></span>
        </div>
        <div class="mf-actions">
          <button id="mfEdit" type="button">${tr('校订与贴网格','Edit & quantize')}</button>
          <button id="mfClip" type="button">${tr('打开此选段','Open selection')}</button>
          <button id="mfMidi" type="button">${tr('分轨 MIDI','Root + Top MIDI')}</button>
          <button id="mfSolo" type="button">${tr('仅旋律 MIDI','Top MIDI')}</button>
          <button id="mfJson" class="mf-accent" type="button">${tr('动机 JSON','Motif JSON')}</button>
        </div>
        <p class="sub">${tr('MIDI 和音符事件保留原调。数组依次为声部、起音与延续、音高、时间。每拍 12 格，力度另存。',
          'MIDI and note events retain original pitches. Array axes are part, onset/hold, pitch and time. Velocity is stored separately at 12 steps per beat.')}</p>
      </div>
    </details>`;

  function require(ok, cn, en) {
    if (!ok) throw Error(tr(cn, en));
  }
  function catalogEntry(row) {
    require(row && Number.isSafeInteger(row.id) && typeof row.title === 'string' &&
      Number.isFinite(row.bpm) && row.bpm > 0 && row.top?.length,
      '请使用曲目.json 或动机 JSON。','Select a catalog or motif JSON.');
    require((row.grid ?? grid) === grid && (row.steps ?? steps) === steps,
      '动机需为每拍 12 格，共 192 格。','Expected 12 steps per beat and 192 steps total.');
    const top = MotifMidi.validate(row.top, 'Top');
    const root = MotifMidi.validate(row.root ?? [], 'Root');
    require(row.has_root === undefined || row.has_root === !!root.length,
      '低音标记与音符不一致。','Root flag does not match the notes.');
    const label = row.tonality ? TonalityPanel.normalize(row.tonality) : null;
    require(!row.midiHash || !label?.midiHash || row.midiHash === label.midiHash,
      '调式标签与当前谱稿不匹配。','Label does not match the score.');
    const {start,end,score,sha256,song,priority,changed}=row;
    return {start,end,score,sha256,song,priority,changed,audio:row.audio,needs_review:row.needs_review,id:row.id, title:row.title, top, root, bpm:row.bpm, tonality:label,
            midiHash:row.midiHash || label?.midiHash || null};
  }
  function closeLibrary() {
    records = [];
    active = null;
    $('libNav').hidden = true;
    $('libSong').replaceChildren();
    $('libCount').textContent = $('libError').textContent = '';
  }
  async function openSong(index,fromEditor=false) {
    const ticket = ++requestNumber;
    const row = records[index];
    const bytes = MotifMidi.encode(row);
    const score = readMidi(bytes);
    // A catalog identifies the original split file. Repacking notes may
    // produce different bytes, so keep the event digest in the session key.
    const eventId = await digest(bytes);
    score.sourceHash = row.midiHash || eventId;
    score.catalogKey = score.sourceHash + '/' + eventId;
    if (ticket !== requestNumber) return;
    score.catalog = row;
    active = row;
    $('root').value = '0';
    $('libSong').selectedIndex = index;
    $('libCount').textContent = (index+1)+' / '+records.length;
    $('libError').textContent = '';
    showScore(score, row.title);
    if (fromEditor) modeSite.setConfirmed(null);
    if (row.tonality?.status === 'confirmed' && MotifMidi.coversPhrase(row.tonality,!!row.root.length)) {
      const {tonic, modes, mode, stale, status} = row.tonality;
      modeSite.setConfirmed({tonic, modes, mode, stale, status, midiHash:score.sourceHash});
    }
    render();
  }
  const error = e => { $('libError').textContent = e.message; };
  $('libraryFile').onchange = async event => {
    const file = event.target.files[0];
    if (!file) return;
    event.target.value = '';
    const ticket = ++requestNumber;
    try {
      const input = JSON.parse(await file.text());
      if (ticket !== requestNumber) return;
      const rows = input?.schema === 'mbti-motif/1' ? [input] : input;
      require(Array.isArray(rows) && rows.length && new Set(rows.map(r=>r?.id)).size===rows.length,
              '曲目清单为空或编号重复。','Expected a list with distinct song IDs.');
      const catalog = rows.map(catalogEntry);
      records = catalog;
      $('libSong').replaceChildren(...records.map((row,i)=>new Option('#'+row.id+' · '+row.title,String(i))));
      $('libNav').hidden = false;
      await openSong(0);
      $('motifPanel').open = true;
    } catch(e) { if (requestNumber === ticket || requestNumber === ticket+1) error(e); }
  };
  $('libSong').onchange = () => openSong($('libSong').selectedIndex).catch(error);
  for (const [button,delta] of [['libBack',-1],['libNext',1]]) {
    $(button).onclick = () => openSong(($('libSong').selectedIndex+delta+records.length)%records.length).catch(error);
  }

  function refresh() {
    host.hidden = !midi;
    if (!midi || current === midi) {
      current = midi;
      if (midi) render();
      return;
    }
    current = midi;
    active = midi.catalog || null;
    const names = midi.groups.map(g=>g.name.toLowerCase());
    function fill(id, role) {
      const options = midi.groups.map((g,i)=>new Option(g.track+' · '+g.name+' / '+g.channel, String(i)));
      $(id).replaceChildren(new Option(role==='top'?tr('选轨','Choose'):tr('空轨','None'),''),...options);
      if (names.filter(name=>name===role).length===1) $(id).value = String(names.indexOf(role));
    }
    fill('mfTop','top');
    fill('mfRoot','root');
    if (names.length===1 && names[0]!=='root') $('mfTop').value = '0';
    $('mfBar').value = '1';
    $('mfBar').max = String(Math.max(1,Math.floor(midi.endTick/(4*midi.ppq))-3));
    $('mfToC').checked = false;
    render();
  }

  function select() {
    const bar = $('mfBar').valueAsNumber;
    const {top,root,bpm,carried_in,carried_out,full} =
      MotifMidi.excerpt(midi,bar,$('mfTop').value,$('mfRoot').value);
    const end = 16*midi.ppq;
    const label = modeSite.getConfirmed();
    const tonality = full && label && !label.stale && label.scope?.start===0 &&
      label.scope.end===end && label.scope.tracks.length===midi.groups.length ? label : null;
    const provenance=full && active?.audio ? {
      audio:active.audio,needs_review:active.needs_review,sha256:active.sha256,
      start:active.start,end:active.end
    } : {};
    return {schema:'mbti-motif/1',id:active?.id??1,title:active?.title??basename,top,root,...provenance,
            bpm:active?.bpm??bpm,has_root:!!root.length,grid,steps,
            carried_in,carried_out,tonality,midiHash:full ? midi.sourceHash : null,full};
  }

  function arrays(row, shift) {
    const empty = () => Array.from({length:128},()=>Array(steps).fill(0));
    const roll = [[empty(),empty()],[empty(),empty()]], velocity = [empty(),empty()];
    [row.root,row.top].forEach((notes,i)=>{
      for (const [pitch,on,off,value] of notes) {
        const p = pitch+shift;
        require(p>=0 && p<128,'移调后音高超出 MIDI 范围。','Transposition is outside MIDI range.');
        roll[i][0][p][on] = 1;
        roll[i][1][p].fill(1,on+1,off);
        velocity[i][p][on] = value;
      }
    });
    return {layers:['Root','Top'],channels:['onset','hold'],shift,roll,velocity};
  }

  function render() {
    if (!midi) return;
    const info = $('mfInfo');
    try {
      const row = select();
      $('motifSummary').textContent = 'Top '+row.top.length+' · Root '+row.root.length;
      const canShift = !!row.tonality;
      $('mfToC').disabled = !canShift;
      if (!canShift) $('mfToC').checked = false;
      const shift = $('mfToC').checked ? shiftToC(row.tonality.tonic) : 0;
      $('mfShift').textContent = shift ? (shift>0?'+':'')+shift : tr('原调','Original');
      info.textContent = '2 × 2 × 128 × 192 · '+row.bpm.toFixed(2)+' BPM';
      info.classList.remove('error');
      if (!row.full) info.textContent+=tr(' · 打开选段后可单独确认调式。',' · Open the selection to confirm its key.');
      else if (!canShift) info.textContent+=tr(' · 请按全曲和全部音轨确认主音。',' · Confirm the tonic with all tracks and bars selected.');
      $('mfClip').hidden = row.full;
      for (const id of ['mfJson','mfMidi','mfSolo','mfClip']) $(id).disabled=false;
    } catch(e) {
      info.classList.add('error');
      info.textContent=e.message;
      $('motifSummary').textContent=tr('检查选段','Check selection');
      $('mfShift').textContent='';
      for (const id of ['mfJson','mfMidi','mfSolo','mfClip','mfToC']) $(id).disabled=true;
    }
  }
  function download(data, type, filename) {
    const link = document.createElement('a');
    link.href=URL.createObjectURL(new Blob([data],{type}));
    link.download=filename;
    link.click();
    setTimeout(()=>URL.revokeObjectURL(link.href),30000);
  }
  function action(button, fn) {
    $(button).onclick = async () => {
      try { await fn(select()); }
      catch(e) { $('mfInfo').textContent=e.message; $('mfInfo').classList.add('error'); }
    };
  }
  action('mfJson', row => {
    const shift = $('mfToC').checked ? shiftToC(row.tonality.tonic) : 0;
    delete row.full;
    const value = {...row,...arrays(row,shift)};
    download(JSON.stringify(value),'application/json',basename+'.motif.json');
  });
  action('mfMidi', row=>download(MotifMidi.encode(row),'audio/midi',basename+'.parts.mid'));
  action('mfSolo', row=>download(MotifMidi.encode(row,true),'audio/midi',basename+'.top.mid'));
  action('mfClip', async row=>{
    const name = basename+'.excerpt.mid';
    requestNumber++;
    clear();
    await install(MotifMidi.encode(row),name);
    $('findMode').click();
  });
  for (const id of ['mfTop','mfRoot','mfBar','mfToC']) $(id).onchange=render;
  window.addEventListener('mbti-tonality',render);
  function editorInput() {
    if (!midi) return null;
    let row;
    try { row=select(); }
    catch { return {midi,name:basename}; }
    const label=modeSite.getConfirmed();
    if (row.full && label && label.scope?.start===0 &&
        label.scope.end===midi.endTick && label.scope.tracks.length===midi.groups.length)
      row.tonality=label;
    if (active && row.full) {
      const catalog=records.map(r=>r===active ? {...r,top:row.top,root:row.root,
        tonality:row.tonality??r.tonality} : r);
      return {catalog,id:active.id,inPlace:true};
    }
    const excerpt=MotifMidi.excerpt(midi,$('mfBar').valueAsNumber,$('mfTop').value,$('mfRoot').value);
    row.start=excerpt.start;
    row.sha256=midi.sourceHash;
    return {catalog:[row],id:row.id};
  }

  async function applyEditor(input,originalGroup) {
    const row=catalogEntry(input);
    const index=originalGroup ? records.findIndex(r=>r.id===row.id && r.title===row.title) : -1;
    if (index>=0) {
      records[index]={...records[index],...row,sha256:records[index].sha256,song:records[index].song};
    } else if (active && !originalGroup) {
      // Editing an excerpt or an unrelated file should not discard the active library.
      row.id=records.reduce((largest,r)=>Math.max(largest,r.id),0)+1;
      require(Number.isSafeInteger(row.id),'无法分配曲目编号。','Cannot allocate another track ID.');
      records.push(row);
      $('libSong').add(new Option('#'+row.id+' · '+row.title,String(records.length-1)));
    } else {
      closeLibrary();
      records=[row];
      $('libSong').add(new Option('#'+row.id+' · '+row.title,'0'));
      $('libNav').hidden=false;
    }
    await openSong(index>=0?index:records.length-1,true);
    $('motifPanel').open=true;
    return row.id;
  }
  return {refresh,closeLibrary,select,arrays,editorInput,applyEditor};
})();
