// Shared offline UI. All pitch classes refer to the untransposed MIDI.
const TonalityPanel = (() => {
  'use strict';
  const names = ['C','C♯','D','E♭','E','F','F♯','G','A♭','A','B♭','B'];
  const modes = {
    ionian:['自然大调','Major (Ionian)'], aeolian:['自然小调','Natural minor (Aeolian)'],
    dorian:['多利亚','Dorian'], phrygian:['弗里几亚','Phrygian'],
    lydian:['利底亚','Lydian'], mixolydian:['混合利底亚','Mixolydian'],
    locrian:['洛克里亚','Locrian'], harmonic_major:['和声大调','Harmonic major']
  };
  const schema='mbti-tonality/2', legacy='mbti-tonality/1';
  const pcs = values => values.map(n => names[n]).join(' · ');
  const same = (a,b) => JSON.stringify(a) === JSON.stringify(b);
  const single = keys => keys.length===1 ? keys[0] : null;
  const validTonic = n => Number.isInteger(n) && n>=0 && n<12;
  const sameScope = (a,b) => a.ppq===b?.ppq && a.start===b.start && a.end===b.end && same(a.tracks,b.tracks);

  // Old drafts hold one mode or null. Never infer a human decision from candidates.
  function normalize(entry) {
    const {tonic,mode}=entry;
    const legacySave=entry.schema===legacy && !('confirmed' in entry) && tonic!==null;
    const status=entry.status===undefined ? (legacySave?'confirmed':'pending') : entry.status;
    const keys=entry.modes===undefined ? (mode===null?[]:[mode]) : entry.modes;
    if (!(tonic===null || validTonic(tonic)) || !Array.isArray(keys) ||
        keys.length>Tonality.modes.length || new Set(keys).size!==keys.length ||
        keys.some(key=>!Tonality.modes.includes(key)) || (tonic===null && keys.length) ||
        (mode!==undefined && mode!==single(keys)) ||
        !['pending','confirmed','partial'].includes(status) ||
        (entry.stale!==undefined && typeof entry.stale!=='boolean') ||
        (status==='partial' && keys.length) || (status && status!=='pending' && tonic===null))
      throw Error('Invalid tonality label');
    const selected=Tonality.modes.filter(key=>keys.includes(key));
    return {...entry,tonic,modes:selected,mode:single(selected),
      status:tonic===null || status==='pending'?'pending':'confirmed'};
  }

  function create(host, hooks={}) {
    const en = hooks.lang==='en', tr = (zh,english) => en?english:zh;
    const label = id => modes[id][Number(en)];
    const nameOf = (tonic,keys) => tonic===null ? tr('待定','Undecided') :
      names[tonic]+' '+(keys.length?keys.map(label).join(' / '):tr('· 仅主音','· tonic only'));
    const el = (tag,cls,text) => {
      const node=document.createElement(tag);
      node.className=cls;
      if (text!==undefined) node.textContent=text;
      return node;
    };
    const panel=el('details','tm-panel');
    const get = id => panel.querySelector('[data-tm="'+id+'"]');
    // Markup below contains localized constants only. File and track names are always text.
    panel.innerHTML=`
      <summary class="tm-head">
        <strong>${tr('调式匹配','Key & mode')}</strong>
        <span data-tm="headline"></span><span class="tm-arrow"></span>
      </summary>
      <div class="tm-inner">
        <div class="tm-extra"></div>
        <div class="tm-controls">
          <label>${tr('主音','Tonic')}<select data-tm="tonic"></select></label>
          <button type="button" data-tm="pick">${tr('点选主音','Pick on roll')}</button>
          <button type="button" data-tm="listen">${tr('试听主音','Hear tonic')}</button>
          <button type="button" data-tm="auto">${tr('重新自动匹配','Run auto analysis')}</button>
          <button type="button" data-tm="restore">${tr('撤回改选','Restore confirmed')}</button>
        </div>
        <div class="tm-prompt" data-tm="prompt" role="status"></div>
        <div class="tm-choices" data-tm="choices"></div>
        <div class="tm-modebar">
          <strong data-tm="count"></strong>
          <button type="button" data-tm="compatible">${tr('全选无外音','Select all that fit')}</button>
          <button type="button" data-tm="clear">${tr('清空','Clear')}</button>
        </div>
        <div class="tm-modes" data-tm="modes" role="group" aria-label="${tr('调式多选','Select modes')}"></div>
        <div class="tm-explanation" data-tm="why"></div>
        <div class="tm-strip" data-tm="strip"></div>
        <div class="tm-caption" data-tm="legend"></div>
        <div class="tm-bottom">
          <span data-tm="state" role="status"></span>
          <div class="tm-actions">
            <input data-tm="file" type="file" accept=".json,application/json" hidden>
            <button type="button" data-tm="import">${tr('导入分析','Import JSON')}</button>
            <button type="button" data-tm="export">${tr('导出分析 JSON','Export JSON')}</button>
            <button type="button" data-tm="undo">${tr('撤销确认','Undo confirmation')}</button>
            <button type="button" data-tm="apply">${tr('应用到移调','Use for transposition')}</button>
            <button type="button" data-tm="save" class="tm-primary"></button>
          </div>
        </div>
        <div data-tm="message" role="status"></div>
      </div>`;
    host.append(panel);
    const tonicInput=get('tonic');
    tonicInput.add(new Option(tr('自动','Auto'),''));
    names.forEach((n,i)=>tonicInput.add(new Option(n,String(i))));
    const boxes=Tonality.modes.map(key=>{
      const row=el('label',''), box=el('input','');
      box.type='checkbox';
      box.value=key;
      box.onchange=()=>stage(tonic,boxes.filter(b=>b.checked).map(b=>b.value));
      row.append(box,label(key));
      get('modes').append(row);
      return box;
    });
    get('listen').hidden=!hooks.onPreview;
    get('apply').hidden=!hooks.onApply;
    get('pick').hidden=!hooks.onHighlight;
    let input=null, saved=null, automatic=null, result=null;
    let tonic=null, selected=[], picking=false, revision=0;

    function scope() {
      return {ppq:input.ppq,start:input.start,end:input.end,tracks:input.scopeTracks??input.tracks.map(t=>t.name)};
    }
    function confirmed() {
      if (!saved || saved.status!=='confirmed') return null;
      return {...saved,stale:saved.stale || !sameScope(scope(),saved.scope)};
    }
    function compatible() {
      if (!result.present.length || tonic===null) return [];
      return Tonality.modes.filter(id=>result.candidates.some(c=>c.mode===id && !c.outside.length));
    }
    function sharedScale() {
      if (tonic===null) return result.candidates[0]?.scale || null;
      if (!selected.length) return null;
      const scales=selected.map(key=>Tonality.scale(tonic,key));
      return scales[0].filter(pc=>scales.every(scale=>scale.includes(pc)));
    }
    function suggestions(analysis) {
      const list=analysis.candidates;
      return list.filter((c,i)=>i<3 || c.score===list[0].score);
    }
    function record(status) {
      const summarize = r => ({
        status:r.status, present:r.present, histogram:r.histogram,
        candidates:suggestions(r), keys:r.keys.slice(0,3)
      });
      return {
        schema,algorithm:Tonality.version,status,
        source:input.source,scope:scope(),midiHash:input.midiHash,
        tonic,modes:selected,mode:single(selected),compatibleModes:compatible(),stale:false,
        automatic:summarize(automatic),locked:tonic===null?null:summarize(result),
        recordedAt:new Date().toISOString()
      };
    }
    function commit(entry) {
      if (hooks.onSave?.(entry)===false) return;
      saved=entry;
      restore();
    }
    function save() {
      if (!input || result.status==='empty' || tonic===null) return;
      commit(record('confirmed'));
    }
    function exportAnalysis() {
      const report={...record('pending'),confirmed:saved};
      const url=URL.createObjectURL(new Blob([JSON.stringify(report,null,2)],{type:'application/json'}));
      const link=document.createElement('a');
      link.href=url;
      link.download=String(input.source||'MIDI').replace(/[\\/:*?"<>|]/g,'_').slice(0,90)+' - tonality.json';
      document.body.append(link); link.click(); link.remove();
      setTimeout(()=>URL.revokeObjectURL(url),30000);
    }
    function message(text,warning=false) {
      get('message').classList.toggle('tm-warning',warning);
      get('message').textContent=text;
    }
    async function importAnalysis(file) {
      if (!file || !input) return;
      const before=revision;
      try {
        if (file.size>5*1024*1024) throw Error();
        const report=JSON.parse(await file.text());
        if (before!==revision) return;
        const old=report.schema===legacy;
        if (!old && report.schema!==schema) throw Error();
        const entry=normalize(report.confirmed??report);
        if (entry.schema!==report.schema || entry.tonic===null ||
            (report.confirmed && entry.status!=='confirmed') || typeof entry.stale!=='boolean') throw Error();
        if (!sameScope(scope(),entry.scope)) {
          message(tr('请切换到导出时的轨道和范围，再导入。','Select the original tracks and range before importing.'),true);
          return;
        }
        // Legacy analysis has no byte digest. Require matching evidence and stage for review only.
        const matches=old ? entry.source===input.source && same(entry.automatic?.histogram,automatic.histogram)
          : input.midiHash && report.midiHash===input.midiHash && entry.midiHash===input.midiHash;
        if (!matches || !automatic.present.length) {
          message(tr('分析与当前 MIDI 不符，未导入。','This analysis does not match the loaded MIDI.'),true);
          return;
        }
        if (!old && !saved && !entry.stale && entry.status==='confirmed') {
          commit(entry);
          return;
        }
        stage(entry.tonic,entry.modes);
        message(old?tr('旧版无文件摘要，已读入待选项，请核对后确认。','Legacy file without a digest. Review before confirming.'):
          tr('已读入待选项，确认后才会保存。','Selection loaded. Confirm to save.'),true);
      } catch {
        if (before===revision) message(tr('无法读取分析，请选择有效的调式 JSON。','Choose a valid tonality JSON file.'),true);
      }
    }
    function stage(pc,keys) {
      revision++;
      message('');
      tonic=pc;
      selected=keys;
      picking=false;
      render();
    }
    function restore() { stage(saved?.tonic??null,saved?.modes??[]); }
    function pick(pc) {
      if (!input || !validTonic(pc)) return;
      tonic=pc;
      result=Tonality.analyze({...input,tonic});
      stage(pc,compatible());
      hooks.onPreview?.(pc);
    }
    function auto() {
      automatic=Tonality.analyze({...input,tonic:null});
      stage(null,[]);
    }

    function makeChoices() {
      const frag=document.createDocumentFragment();
      for (const c of suggestions(result)) {
        const card=el('button','tm-card');
        card.type='button'; card.dataset.candidate=c.mode; card.dataset.tonic=c.tonic;
        card.setAttribute('aria-pressed',String(tonic===c.tonic && selected.includes(c.mode)));
        const match=c.outside.length ? tr('外音 ','Outside ')+pcs(c.outside) :
          tr('已出现的音均在调内','All observed pitches fit');
        card.append(el('b','',nameOf(c.tonic,[c.mode])),el('small','',match));
        card.title=tr('选主音并勾选全部无外音调式','Set tonic and select all fitting modes');
        card.onclick=()=>pick(c.tonic);
        frag.append(card);
      }
      get('choices').replaceChildren(frag);
    }
    function makeStrip(center,scale) {
      const maximum=Math.max(1,...result.histogram);
      const frag=document.createDocumentFragment();
      names.forEach((name,pc)=>{
        const span=result.histogram[pc];
        const isOutside=scale && !scale.includes(pc);
        const cell=el('button','tm-pc');
        cell.type='button'; cell.dataset.pc=pc;
        cell.classList.toggle('tm-out',Boolean(isOutside && span));
        cell.classList.toggle('tm-tonic',pc===center);
        cell.classList.toggle('tm-absent',!span);
        cell.setAttribute('aria-label',name+' · '+Number((span/input.ppq).toFixed(2))+tr(' 拍',' beats'));
        cell.title=cell.getAttribute('aria-label');
        const mark=el('i','');
        mark.style.height=(span?Math.max(3,Math.round(24*span/maximum)):0)+'px';
        cell.append(mark,el('span','',name));
        cell.onclick=()=>{
          if (picking || !span || !hooks.onLocate) pick(pc);
          else hooks.onLocate(pc);
        };
        frag.append(cell);
      });
      get('strip').replaceChildren(frag);
      get('legend').textContent=tr('柱高为累计时值，深色为主音。橙色表示至少一种所选调式中的外音。点音名定位，点空列指定主音。',
        'Bars show duration. Dark marks the tonic. Orange pitches fall outside at least one selected mode. Click to locate a pitch or pick an absent tonic.');
    }
    function explanation(ties,scale) {
      const clues=[...new Set(ties.flatMap(c=>c.distinguishing))].sort((a,b)=>a-b);
      const outside=scale?result.present.filter(pc=>!scale.includes(pc)):[];
      const lines=[];
      if (outside.length) lines.push(tr('调外音 ','Outside ')+pcs(outside));
      if (clues.length) lines.push(tr('未出现的区分音 ','Missing distinguishing pitches ')+pcs(clues));
      return lines.join('　/　');
    }
    function render() {
      if (!input) return;
      if (tonic===null) result=automatic;
      else if (result?.candidates[0]?.tonic!==tonic || result===automatic)
        result=Tonality.analyze({...input,tonic});
      const first=result.candidates[0], ties=result.candidates.filter(c=>c.score===first?.score);
      const summary=first?nameOf(first.tonic,[first.mode]):tr('暂无法判断','Undetermined');
      const pending=ties.length>1 || result.status!=='ok';
      const empty=result.status==='empty', accepted=confirmed();
      const changed=!!accepted && (accepted.tonic!==tonic || !same(accepted.modes,selected));
      const status=accepted ? (accepted.stale?tr('待复核','Review needed'):tr('已确认','Confirmed'))+' · '+
        nameOf(accepted.tonic,accepted.modes) : '';
      get('headline').textContent=status || (empty ? tr('范围内无音符','No notes in range') :
        pending ? tr('待辨别 · ','Ambiguous · ')+result.present.length+tr(' 个音级',' pitch classes') :
        tr('候选 · ','Suggestion · ')+summary);
      tonicInput.value=tonic===null?'':String(tonic);
      get('restore').hidden=!changed;
      get('undo').hidden=!hooks.canUndo?.();
      get('pick').setAttribute('aria-pressed',String(picking));
      get('pick').textContent=picking?tr('取消点选','Cancel pick'):tr('点选主音','Pick on roll');
      get('listen').disabled=tonic===null && !first;
      get('save').disabled=empty || tonic===null || !!input.hashPromise;
      get('export').disabled=get('import').disabled=!!input.hashPromise;
      get('save').textContent=!selected.length && tonic!==null ? tr('只确认主音','Confirm tonic only') :
        tr('确认调式',selected.length>1?'Confirm modes':'Confirm mode');
      get('apply').disabled=tonic===null || empty;
      const fits=compatible(), disabled=tonic===null || empty;
      get('count').textContent=tr('调式 · 已选 '+selected.length+' 项','Modes · '+selected.length+' selected');
      get('compatible').disabled=disabled;
      get('clear').disabled=!selected.length;
      for (const box of boxes) {
        box.disabled=disabled;
        box.checked=selected.includes(box.value);
        box.parentNode.classList.toggle('tm-selected',box.checked);
        const c=result.candidates.find(c=>c.mode===box.value);
        box.parentNode.title=disabled?'':c.outside.length?tr('外音 ','Outside ')+pcs(c.outside):tr('无外音','All pitches fit');
      }
      let prompt=tr('选主音或点候选，自动勾选全部无外音调式。','Choose a tonic or suggestion to select all fitting modes.');
      if (tonic!==null) prompt=fits.length ?
        tr(fits.length+' 种调式无外音，可手动增减。',
          (fits.length===1?'One mode fits':fits.length+' modes fit')+' all pitches. Edit the selection below.') :
        tr('每种调式都有外音，可手选调式或只确认主音。','No exact fit. Choose modes manually or confirm the tonic alone.');
      else if (result.status==='flat') prompt=tr('音级时值均匀，请指定主音。','Equal durations. Choose a tonic to compare modes.');
      else if (ties.length>1) prompt=tr(ties.length+' 项并列。',ties.length+' candidates tie. ')+prompt;
      if (empty) prompt=tr('范围内没有可分析的音符，请更换轨道或选段。','No pitched notes here. Change track or range.');
      if (picking) prompt=tr('在卷帘窗或下方音名上点选主音。','Pick a tonic on the piano roll or the pitch strip.');
      get('prompt').textContent=prompt;
      get('state').textContent=(changed?tr('改选未保存 · ','Unsaved changes · '):'')+(status||tr('尚未确认','Not yet confirmed'));
      get('state').classList.toggle('tm-warning',!!accepted?.stale || changed);
      const center=tonic??first?.tonic??null, scale=sharedScale();
      makeChoices();
      makeStrip(center,scale);
      get('why').textContent=explanation(ties,scale);
      hooks.onHighlight?.({tonic:panel.open?center:null,scale:panel.open?scale:null,picking:panel.open && picking});
    }
    function update(data,annotation=null) {
      const switched=input?.key!==data.key, changed=annotation!==saved;
      input=data;
      saved=annotation;
      revision++;
      message('');
      automatic=Tonality.analyze({...input,tonic:null});
      result=null;
      if (switched || changed) restore();
      else render();
      data.hashPromise?.then(hash=>{
        if (input!==data) return;
        data.midiHash=hash;
        data.hashPromise=null;
        render();
      }).catch(()=>{
        if (input===data) message(tr('无法校验 MIDI，请使用支持本地文件摘要的浏览器。','Cannot verify MIDI. Use a browser with Web Crypto support.'),true);
      });
    }
    tonicInput.onchange=()=>tonicInput.value===''?auto():pick(Number(tonicInput.value));
    get('auto').onclick=auto;
    get('restore').onclick=restore;
    get('compatible').onclick=()=>stage(tonic,compatible());
    get('clear').onclick=()=>stage(tonic,[]);
    get('pick').onclick=()=>{picking=!picking; render();};
    get('listen').onclick=()=>hooks.onPreview?.(tonic??result.candidates[0]?.tonic);
    get('save').onclick=save;
    get('undo').onclick=()=>hooks.onUndo?.();
    get('export').onclick=exportAnalysis;
    get('import').onclick=()=>get('file').click();
    get('file').onchange=()=>{
      const file=get('file').files[0];
      get('file').value='';
      importAnalysis(file);
    };
    get('apply').onclick=()=>{if (tonic!==null) hooks.onApply?.(tonic);};
    panel.ontoggle=()=>{ if (!panel.open) picking=false; render(); };
    return {update, pick, confirmed, scope, open(){panel.open=true;},
      cancelPick(){if (picking) {picking=false; render();}}};
  }
  return {create,normalize,sameScope,schema,legacy};
})();
