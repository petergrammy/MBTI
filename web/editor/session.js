// History entries retain references to immutable notes, including multi-selections.
const tr = (zh,en) => document.documentElement.lang==='en' ? en : zh;
const $ = id => document.getElementById(id);
const all = selector => Array.from(document.querySelectorAll(selector));
const read = name => JSON.parse($(name).textContent);
let rows=[];
const attachments = new Map();
const audio = createPlayer(read('bank'), showPosition, toast);
const clamp = (x,lo,hi) => Math.max(lo,Math.min(hi,x));
const pad = n => String(n).padStart(2,'0');
const ordered = list => list.slice().sort((a,b)=>a[1]-b[1] || a[0]-b[0]);
const equal = (a,b) => JSON.stringify(a)===JSON.stringify(b);
const title = key => key==='top'?'Top':'Root';
const artist = r => r.song?.split(' - ')[0].replaceAll('; ',' · ') || '';
const pitchName = p => ['C','C♯','D','D♯','E','F','F♯','G','G♯','A','A♯','B'][p%12] + (Math.floor(p/12)-1);
const black = p => [1,3,6,8,10].includes(p%12);
const overlaps = (a,b) => a[1]<b[2] && b[1]<a[2];
const grid = () => Number($('snap').value);
const roundTo = (x,unit) => Math.round(x/unit)*unit;
const audition = (p,v) => { if (!state.playing && !state.loading) audio.preview(p,v); };
const prefix = 'mbti.studio.v1.';
const schema = 'motif-editor/1';
const projects = new Map(), historyMap = new Map(), failedSaves = new Set();
let current, layer='top', selection=new Set(), filtered=[];
let range=[0,192], state={}, drag=null, zoom=1, timer, lastDisplay='';
let defaultDuration=6, defaultStrength=88, hoverPitch=null;
function stamp(seconds) {
  const value=Math.max(0, Math.round(seconds*100));
  return Math.floor(value/6000)+':'+pad(Math.floor(value/100)%60)+'.'+pad(value%100);
}
function toast(message) {
  $('toast').textContent=message;
  $('toast').hidden=false;
  clearTimeout(timer);
  timer=setTimeout(()=>$('toast').hidden=true,4200);
}
function modal(name, paragraphs, actions=[], stack=false) {
  $('dialogTitle').textContent=name;
  $('body').replaceChildren();
  for (const item of paragraphs) {
    if (typeof item!=='string') { $('body').append(item); continue; }
    const p=document.createElement('p');
    p.textContent=item; $('body').append(p);
  }
  $('actions').replaceChildren();
  $('actions').classList.toggle('stack',stack);
  for (const [label,fn,style] of actions) {
    const b=document.createElement('button');
    b.textContent=label;
    b.className=style || '';
    b.onclick=()=>{
      $('dialog').close();
      try { if (fn) fn(); } catch (error) { toast(error.message); }
    };
    $('actions').append(b);
  }
  $('dialog').showModal();
}
$('close').onclick=()=>$('dialog').close();
function confirmEdit(name,details,action,label=tr('确认','Confirm')) {
  modal(name,[details],[[tr('取消','Cancel')],[label,action,'primary']]);
}

function original(r) { return {top:r.top,root:r.root,done:false,memo:'',offset:r.start,tonality:r.tonality || null}; }
function draft(r=current) { return projects.get(r.id) || original(r); }
function changed(r) {
  const d=draft(r);
  return !equal(d.top,r.top) || !equal(d.root,r.root);
}
function take() { return draft(); }
function updateAudio() { const d=take(); audio.setNotes(d.top,d.root); }
function transaction(r=current) {
  if (!historyMap.has(r.id)) historyMap.set(r.id,{past:[],future:[]});
  return historyMap.get(r.id);
}
function validateNotes(list) {
  if (!Array.isArray(list)||list.length>4096) throw Error(tr('无法读取这组音符。','Invalid list or more than 4096 notes.'));
  const last=new Map();
  for (const n of list) {
    if (!Array.isArray(n)||n.length!==4||!n.every(Number.isInteger)) throw Error(tr('音符格式错误。','Invalid note.'));
    const [p,s,e,v]=n;
    if (p<0 || p>127 || s<0 || s>=e || e>192 || v<1 || v>127) throw Error(tr('音高、时值或力度超出范围。','Pitch, duration or velocity out of bounds.'));
    if ((last.get(p)??0)>s) throw Error(pitchName(p)+tr(' 与同音高的音符重叠了。本次修改未写入。',' would overlap another note of the same pitch. Change cancelled.'));
    last.set(p,e);
  }
  return list;
}

// The recording hash and boundaries identify legacy drafts. The extra fingerprint
// prevents silently applying a draft to a newer edition of the same excerpt.
function payload(r) {
  return {id:r.id,sha256:r.sha256,title:r.title,start:r.start,end:r.end,bpm:r.bpm,
    score:r.score,baseHash:r.baseHash,...draft(r)};
}
// Keep backup identity tied to the imported source, even if the user realigns audio.
function exportScore(r) {
  const score=payload(r);
  if (score.offset!==score.start) {
    score.start=score.offset;
    score.end=score.start+960/score.bpm;
  }
  return score;
}
function reviewedLabel(previous,next) {
  const label=previous.tonality;
  if (!label || label.stale) return label;
  const {start,end,tracks}=label.scope;
  const within=n=>n[1]<end && n[2]>start;
  const changed=tracks.some(k=>!equal(previous[k].filter(within),next[k].filter(within)));
  return changed ? {...label,stale:true} : label;
}
function validateImport(r,d,baseline=r && draft(r)) {
  if (!r || d.id!==r.id || d.sha256!==r.sha256 || d.start!==r.start ||
      d.end!==r.end || d.bpm!==r.bpm || (d.baseHash && d.baseHash!==r.baseHash))
    throw Error(tr('备份的曲目、底稿或切点不一致。','Source, original score or excerpt differs.'));
  if (typeof d.memo!=='string'||d.memo.length>4000||typeof d.done!=='boolean' ||
      !Number.isFinite(d.offset??r.start) || (d.offset??r.start)<0)
    throw Error(tr('备注、起点或进度无效。','Invalid notes, offset or progress.'));
  const result={top:validateNotes(d.top),root:validateNotes(d.root),done:d.done,
    memo:d.memo,offset:d.offset??r.start};
  // Early progress files predate the mode panel. An absent field should not
  // erase a later review of the same notes in an open catalog.
  result.tonality=d.tonality ? validateTonality(d.tonality) :
    ('tonality' in d ? null : reviewedLabel(baseline,result));
  return result;
}
function storageKey(r) { return prefix+r.id+'.'+r.baseHash; }
function persist(r) {
  const data=payload(r);
  try {
    localStorage.setItem(storageKey(r),JSON.stringify(data));
    failedSaves.delete(r.id);
  } catch { failedSaves.add(r.id); }
}
function loadSaved() {
  for (const r of rows) {
    try {
      const text=localStorage.getItem(storageKey(r));
      if (text) projects.set(r.id,validateImport(r,JSON.parse(text),original(r)));
    } catch { failedSaves.add(r.id); }
  }
}
function snapshot(r) {
  return {score:draft(r),track:layer,selected:r===current ? [...selection] : []};
}
function setProject(row,score,record=true) {
  if (record) {
    const h=transaction(row);
    h.past.push(snapshot(row)); if (h.past.length>100) h.past.shift();
    h.future.length=0;
  }
  projects.set(row.id,score);
  persist(row);
}
function refresh(replay=true) {
  if (replay) updateAudio();
  if (state.hasSource && state.offset!==draft().offset) {
    if (!audio.setOffset(draft().offset)) {
      attachments.delete(current);
      audio.detach();
    }
    drawWave();
  }
  $('offset').value=Number(draft().offset.toFixed(5));
  renderNotes(); inspector(); renderList();
  $('saved').classList.toggle('alert',failedSaves.size>0);
  $('saved').textContent=failedSaves.size?tr('请导出备份','Backup needed'):projects.has(current.id)?tr('本机已保存','Saved locally'):tr('离线编辑','Offline');
  $('done').classList.toggle('on',draft().done);
  $('done').textContent=draft().done?tr('✓ 已完成','✓ Done'):tr('标为完成','Mark done');
  syncMode();
}
function commit(patch,selected=[],editing=true) {
  const old=draft(), next={...old,...patch};
  try {
    for (const k of ['top','root']) {
      if (k in patch) next[k]=validateNotes(ordered(patch[k]));
    }
  } catch (error) { toast(error.message); renderNotes(); inspector(); return false; }
  if (equal(old,next)) { renderNotes(); inspector(); return false; }
  if (editing) {
    next.done=false;
    next.tonality=reviewedLabel(old,next);
  }
  setProject(current,next);
  selection=new Set(selected);
  refresh(editing);
  return true;
}
function historyStep(undo) {
  if (busy()) return;
  const h=transaction(), from=undo?h.past:h.future;
  if (!from.length) return;
  (undo?h.future:h.past).push(snapshot(current));
  const saved=from.pop();
  setProject(current,saved.score,false);
  selection=new Set(saved.track===layer?saved.selected.filter(n=>saved.score[layer].includes(n)):[]);
  refresh();
}
function busy() { return !!drag; }

// Ratings belong to the reviewed version. They never change with the editable draft.
const ratingBands=new Map([
  ['all',    [tr('全部评分','All ratings'),0,100]],
  ['90',     [tr('正好 90 分','Exactly 90'),90,90]],
  ['direct', [tr('大于 90 分','Above 90'),91,100]],
  ['95plus', [tr('95–100 分','95–100'),95,100]],
  ['91-94',  [tr('91–94 分','91–94'),91,94]],
  ['80-89',  [tr('80–89 分','80–89'),80,89]],
  ['60-79',  [tr('60–79 分','60–79'),60,79]],
  ['lt60',   [tr('低于 60 分','Below 60'),0,59]]
]);
function initRatingFilter() {
  const select=$('ratingFilter');
  select.replaceChildren();
  for (const value of ratingBands.keys()) {
    if (value!=='90' && /^\d+$/.test(value)) ratingBands.delete(value);
  }
  for (const [value,[label]] of ratingBands) select.add(new Option(label,value));
  const exact=document.createElement('optgroup');
  exact.label=tr('按单个分数','Exact rating');
  for (const score of [...new Set(rows.map(r=>r.score).filter(Number.isInteger))].sort((a,b)=>b-a)) {
    if (score===90) continue;
    const value=String(score), label=score+tr(' 分',' pts');
    ratingBands.set(value,[label,score,score]);
    exact.append(new Option(label,value));
  }
  select.append(exact);
}
function matchesRating(row) {
  const [,low,high]=ratingBands.get($('ratingFilter').value);
  if ($('ratingFilter').value==='all') return true;
  return row.score!=null && row.score>=low && row.score<=high;
}
function showRating(el,row,full=false) {
  const score=row.score;
  el.hidden=score==null;
  if (el.hidden) return;
  el.textContent=full?tr('首评 ','Rating ')+score+'/100':String(score);
  el.dataset.band=score>90?'direct':score===90?'review':score>=80?'repair':'redo';
  const action=score>=95?tr('无需微调','Ready'):score>=90?tr('建议微调 5–10 个音','Fine-tune'):
    score>=80?tr('检查漏音和错位','Check missing or misplaced notes'):score>=60?tr('检查乐句结构','Check structure'):tr('复核选段和音符','Review phrase and notes');
  el.title=tr('首轮听评 ','Rating ')+score+' / 100 · '+action;
  el.setAttribute('aria-label',el.title);
}
function filterSong(r) {
  const query=$('search').value.trim().toLowerCase();
  if (query && !pad(r.id).includes(query) && !(r.title+' '+(r.song||'')).toLowerCase().includes(query)) return false;
  switch ($('filter').value) {
    case 'todo': return !draft(r).done;
    case 'done': return draft(r).done;
    case 'active': return changed(r);
    case 'priority': return r.priority;
    case 'changed': return r.changed;
    default: return true;
  }
}
function renderList(center=false) {
  const group=rows.filter(matchesRating);
  filtered=group.filter(filterSong);
  const n=group.filter(r=>draft(r).done).length, list=$('list'), top=list.scrollTop;
  const band=$('ratingFilter').value;
  $('rating90').setAttribute('aria-pressed',String(band==='90'));
  $('rating90').title=band==='90'?tr('取消 90 分筛选','Clear 90 filter'):tr('仅显示首评正好 90 分的曲目','Only tracks rated exactly 90');
  $('progress').textContent=n+' / '+group.length+tr(' 已完成',' done');
  $('progress').title=ratingBands.get(band)[0]+tr(' · 校订进度',' · Progress');
  document.querySelector('.progress i').style.width=(100*n/(group.length||1))+'%';
  $('count').textContent=filtered.length+tr(' 首',' tracks');
  const index=filtered.indexOf(current);
  const position=$('queuePosition');
  position.hidden=filtered.length===rows.length;
  position.textContent=index>=0?(index+1)+' / '+filtered.length:
    filtered.length?tr('当前曲不在筛选内','Outside filter'):tr('无匹配曲目','No results');
  position.title='当前曲目在筛选结果中的位置';
  $('phoneList').replaceChildren(); list.replaceChildren();
  $('phoneList').disabled=!filtered.length;
  if (!filtered.length) {
    const empty=document.createElement('div'); empty.className='emptyList';
    const reset=document.createElement('button');
    reset.textContent=tr('清除筛选','Reset filters');
    reset.onclick=()=>{ $('search').value=''; $('filter').value='all'; $('ratingFilter').value='all'; search(); };
    empty.append(tr('暂无匹配曲目','No results'),document.createElement('br'),reset);
    list.append(empty);
    $('phoneList').add(new Option(tr('暂无匹配曲目','No results'),''));
  }
  for (const r of filtered) {
    const node=document.createElement('button');
    node.className='song'+(r===current?' current':'');
    node.dataset.id=r.id;
    node.innerHTML='<span class="id"></span><span class="name"><b></b><small></small></span>'+
      '<span class="result"><i></i><span class="rating"></span></span>';
    showRating(node.querySelector('.rating'),r);
    node.querySelector('.id').textContent=pad(r.id);
    node.querySelector('b').textContent=r.title;
    node.querySelector('small').textContent=artist(r);
    const flag=draft(r).done?'✓':changed(r)?'●':'';
    node.querySelector('i').textContent=flag;
    node.title=pad(r.id)+' · '+r.title+' — '+artist(r)+(r.score==null?'':' · '+r.score+'/100');
    node.onclick=()=>choose(r);
    list.append(node);
    $('phoneList').add(new Option(pad(r.id)+(r.score==null?'':' · '+r.score+'/100')+' · '+r.title+' '+flag,String(r.id),false,r===current));
  }
  $('prev').disabled=$('next').disabled=!filtered.length;
  list.scrollTop=top;
  const el=list.querySelector('.current');
  if (center && el && list.clientHeight) {
    const y=el.getBoundingClientRect().top-list.getBoundingClientRect().top;
    if (y<0 || y+el.offsetHeight>list.clientHeight) list.scrollTop+=y-list.clientHeight*.32;
  }
  if (filtered.length && index<0) $('phoneList').selectedIndex=-1;
}

function choose(row,force=false) {
  if (!row || (!force && row===current)) return;
  current=row; selection.clear(); drag=null;
  range=[0,192]; lastDisplay=''; zoom=1;
  $('artist').textContent=artist(row);
  $('number').textContent='#'+pad(row.id);
  showRating($('currentRating'),row,true);
  const heading=document.querySelector('main h1');
  heading.textContent=heading.title=row.title;
  $('bpm').textContent=Number(row.bpm.toFixed(3))+' BPM';
  $('segment').textContent=stamp(row.start)+' — '+stamp(row.end);
  $('origin').textContent=row.info || '';
  $('box').hidden=true; $('rowGlow').hidden=true;
  audio.load({...row,...draft()});
  refresh(false); layout(true); renderList(true); drawWave();
  const file=attachments.get(row);
  if (file) attachRecording(file);
}
function moveSong(direction) {
  if (!filtered.length) return;
  const index=filtered.indexOf(current);
  choose(filtered[(index<0 ? (direction>0?0:filtered.length-1) : index+direction+filtered.length)%filtered.length]);
}
function search() {
  renderList(true);
  if (!filtered.includes(current)) choose(filtered[0]);
}
function showPosition(next) {
  state=next;
  const {seconds,step,playing,loading,mode,context,loop,root,top,speed}=state;
  const ratio=clamp(step/192,0,1);
  for (const line of all('.playhead')) line.style.left=(ratio*100)+'%';
  $('time').textContent=stamp((state.hasSource?state.offset:current.start)+seconds);
  const part=clamp(Math.floor(step),0,191);
  $('where').textContent=loading?tr('准备试听…','Loading…'):context?(step<0?tr('句前','Before'):step>=192?tr('句后','After'):tr('原声选段','Excerpt')):
    tr('第 ','Bar ')+(1+Math.floor(part/48))+tr(' 小节 · ',' · Beat ')+(1+Math.floor((part%48)/12))+tr(' 拍','');
  const key=[playing,loading,mode,context,loop,root,top,speed,state.hasSource,state.attaching,state.sourceName].join();
  if (key===lastDisplay) return;
  lastDisplay=key;
  $('playIcon').setAttribute('d',playing||loading?'M7 5h3v14H7ZM15 5h3v14h-3Z':'M7 4v16l13-8Z');
  for (const b of all('[data-mode]')) b.classList.toggle('on',!context&&b.dataset.mode===mode);
  for (const b of all('[data-mode=source],[data-mode=both],#context')) b.disabled=!state.hasSource;
  $('offset').disabled=!!state.attaching;
  $('detach').hidden=!state.hasSource;
  $('audioName').textContent=state.attaching?tr('载入中…','Loading…'):state.sourceName||tr('可选 · 与 MIDI 同步试听','Optional · Compare with MIDI');
  $('waveLabel').textContent=state.hasSource?tr('原声','Audio'):tr('范围','Range');
  $('context').classList.toggle('on',context);
  $('loop').classList.toggle('on',loop);
  $('loop').disabled=context;
  $('speed').value=String(speed).replace(/^0\./,'.');
  for (const [id,on] of [['hearTop',top],['hearRoot',root]]) {
    $(id).classList.toggle('muted',!on);
    $(id).setAttribute('aria-pressed',String(on));
    const waves=on?'M16 8q4 4 0 8M19 5q7 7 0 14':'M16 9l6 6m0-6-6 6';
    $(id).innerHTML='<svg viewBox="0 0 24 24"><path d="M3 9h4l6-5v16l-6-5H3Z"/><path d="'+waves+'"/></svg>';
  }
}
function setRange(start,end) {
  range=[start,end]; shade(); audio.setRange(start,end);
  syncMode();
}
function activate(track) {
  if (busy()) return;
  if (layer!==track) {
    layer=track; selection.clear();
    layout(true); inspector();
  }
  if (panMode) setPan(false);
  if (track==='root') audio.setRoot(true);
  else audio.setTop(true);
}
function soloToggle(track) {
  const other=track==='root'?'top':'root';
  if (state[track] && !state[other]) {
    if (other==='root') audio.setRoot(true); else audio.setTop(true);
  }
  if (track==='root') audio.setRoot(!state.root); else audio.setTop(!state.top);
}
