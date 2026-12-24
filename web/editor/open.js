// Input is validated before replacing any open score. Audio files never enter storage.
let reading=0, replacePart=false;
const hashPattern=/^[a-f0-9]{64}$/;
async function hashBytes(data) {
  const hash=await crypto.subtle.digest('SHA-256',data);
  return Array.from(new Uint8Array(hash),n=>n.toString(16).padStart(2,'0')).join('');
}
function check(ok,zh,en) {
  if (!ok) throw Error(tr(zh,en));
}
function report(error) {
  modal(tr('未导入','Import failed'),[error instanceof SyntaxError?
    tr('JSON 文件无法读取。','Could not parse this JSON file.'):error.message]);
}
function catalogLabel(input) {
  if (!input.tonality) return null;
  const label=TonalityPanel.normalize(input.tonality);
  check(!input.midiHash || !label.midiHash || input.midiHash===label.midiHash,
    '调式与 MIDI 不匹配。','The key label belongs to another MIDI.');
  if (label.scope?.ppq===12 && label.scope.tracks?.every(k=>['top','root'].includes(k)))
    return validateTonality(label);
  if (label.scope) {
    check(MotifMidi.coversPhrase(label,!!input.root?.length),'请导入整段的标签。','Select a full-phrase key label.');
  }
  return validateTonality({...label,schema:TonalityPanel.schema,stale:!!label.stale,
    scope:{ppq:12,start:0,end:192,tracks:['top','root']}});
}
async function prepare(input) {
  const {id,title,bpm,start=0,end=start+960/bpm,score=null}=input;
  check(Number.isSafeInteger(id) && typeof title==='string' && title.trim() &&
    (input.grid??12)===12 && (input.steps??192)===192 &&
    (score===null || (Number.isInteger(score) && score>=0 && score<=100)),
    '请检查编号、标题、评分和网格。','Check the ID, title, rating and grid.');
  check(Number.isFinite(start) && start>=0 && Number.isFinite(end) && end>start &&
    Number.isFinite(bpm) && bpm>0 && Math.abs(end-start-960/bpm)<=1e-6,
    '起止时间与四小节速度不符。','Excerpt duration does not match 16 beats at this tempo.');
  const top=validateNotes(MotifMidi.validate(input.top,'Top'));
  const root=validateNotes(MotifMidi.validate(input.root??[],'Root'));
  check(input.has_root===undefined || input.has_root===!!root.length,
    '低音标记与音符不一致。','Root flag does not match the notes.');
  const row={id,title,bpm,start,end,score,top,root,tonality:catalogLabel(input),
    song:typeof input.song==='string'?input.song:'',info:typeof input.info==='string'?input.info:'',
    priority:!!input.priority,changed:!!input.changed};
  if (input.audio?.algorithm && typeof input.audio.algorithm==='string') {
    row.audio=input.audio;
    row.info=tr('自动提取 · 请复听','Automatic estimate · Review needed');
  }
  const eventHash=await hashBytes(MotifMidi.encode(row));
  row.sha256=input.sha256??input.midiHash??eventHash;
  check(hashPattern.test(row.sha256),'文件摘要无效。','Invalid source fingerprint.');
  const label=row.tonality;
  const identity=JSON.stringify([row.sha256,start,end,bpm,eventHash,
    label && [label.status,label.tonic,label.modes,label.stale,label.scope]]);
  row.baseHash=await hashBytes(new TextEncoder().encode(identity));
  return row;
}
function resetFilters() {
  $('filter').value=$('ratingFilter').value='all';
  $('search').value='';
}
function installRows(group,first,updates=null,track='top',recording=null) {
  if (projects.size && failedSaves.size) {
    confirmEdit(tr('有草稿未能保存','Unsaved drafts'),
      tr('请先导出进度。在新文件打开后，未保存的更改会丢失。','Back up first. Opening another file will discard unsaved work.'),
      ()=>{ failedSaves.clear(); installRows(group,first,updates,track,recording); },
      tr('放弃并打开','Discard and open'));
    return;
  }
  projects.clear(); historyMap.clear(); failedSaves.clear(); attachments.clear();
  rows=group; layer=track;
  if (recording) attachments.set(group[0],recording);
  if (updates) {
    for (const r of group) setProject(r,updates.get(r.id),false);
  } else loadSaved();
  $('welcome').hidden=true;
  $('app').hidden=$('applyEditor').disabled=$('backup').disabled=$('export').disabled=false;
  document.querySelector('aside').hidden=group.length===1;
  $('menu').disabled=false;
  initRatingFilter(); resetFilters();
  choose(group.find(r=>r.id===first) || group[0],true);
}
function validateGroup(group) {
  check(Array.isArray(group) && group.length && new Set(group.map(r=>r?.id)).size===group.length,
    '曲库为空或编号重复。','Expected a non-empty list with unique IDs.');
}
async function openCatalog(data,ticket,first,recording=null) {
  const group=data?.schema==='mbti-motif/1' ? [data] : data;
  validateGroup(group);
  const ready=await Promise.all(group.map(prepare));
  if (ticket===reading) installRows(ready,first,null,'top',recording);
}
async function restoreBackup(data,ticket) {
  check(data.grid===12 && data.steps===192,'备份网格不匹配。','Backup grid mismatch.');
  validateGroup(data.songs);
  // With an open library a backup may patch a subset, but never another source.
  // A legacy backup opened alone has no earlier baseline. Its notes become that baseline.
  const lookup=new Map(rows.map(r=>[r.id,r]));
  const group=current ? rows : await Promise.all(data.songs.map(d=>prepare(d.original??d)));
  if (!current) for (const r of group) lookup.set(r.id,r);
  const updates=new Map(data.songs.map(d=>[d.id,validateImport(lookup.get(d.id),d)]));
  if (ticket!==reading) return;
  const track=data.editing?.track==='root'?'root':'top';
  const id=updates.has(data.editing?.id) ? data.editing.id : data.songs[0].id;
  confirmEdit(tr('恢复备份？','Restore backup?'),
    tr(`将恢复 ${updates.size} 首曲目的音符、备注、调式和完成状态。`,
       `Restore notes, comments, key labels and progress for ${updates.size} tracks?`),()=>{
      if (current) {
        for (const [key,score] of updates) setProject(lookup.get(key),score);
        layer=track; resetFilters(); choose(lookup.get(id),true);
      } else installRows(group,id,updates,track);
      const span=data.editing?.range;
      if (Array.isArray(span) && span.length===2 && span.every(Number.isInteger) &&
          span[0]>=0 && span[0]<span[1] && span[1]<=192) setRange(...span);
    },tr('恢复','Restore'));
}
function assignTracks(midi,select) {
  const controls=document.createElement('div');
  controls.className='assign';
  controls.innerHTML=`<label>Top<select id="partTop"></select></label>
    <label>Root<select id="partRoot"></select></label>
    <label>${tr('起始小节','First bar')}<input id="firstBar" type="number" value="1" min="1" step="1"></label>`;
  const status=document.createElement('p');
  let picked;
  modal(tr('选择四小节','Select four bars'),[controls,status],
    [[tr('取消','Cancel')],[tr('打开选段','Open excerpt'),()=>select(picked),'primary']]);
  const button=$('actions').lastElementChild;
  const top=$('partTop'), root=$('partRoot'), bar=$('firstBar');
  bar.max=Math.ceil(midi.endTick/(4*midi.ppq));
  for (const part of [top,root]) {
    part.add(new Option(tr('空轨','None'),''));
    midi.groups.forEach((g,i)=>part.add(new Option(g.track+' · '+g.name+' / '+g.channel,i)));
  }
  const names=midi.groups.map(g=>g.name.toLowerCase());
  if (names.includes('root')) root.value=String(names.indexOf('root'));
  if (names.includes('top')) top.value=String(names.indexOf('top'));
  else if (names.length===1 && !root.value) top.value='0';
  function update() {
    try {
      picked=MotifMidi.excerpt(midi,bar.valueAsNumber,top.value,root.value,true);
      status.textContent='Top '+picked.top.length+' · Root '+picked.root.length+' · '+
        tr('跨界音符裁到选段内，末尾不足四小节留空。','Crossing notes are clipped. Short excerpts end in silence.');
      button.disabled=false;
    } catch(e) { button.disabled=true; status.textContent=e.message; }
  }
  top.onchange=root.onchange=bar.oninput=update;
  update();
}
function replaceNotesFromFile(part) {
  const patch={};
  if (part.top.length) patch.top=part.top;
  if (part.root.length) patch.root=part.root;
  const choices=[[tr('取消','Cancel')]];
  if (!part.root.length) choices.push([tr('替换 Root','Replace Root'),()=>{commit({root:part.top}); activate('root'); layout(true);}]);
  choices.push([tr('替换 ','Replace ')+Object.keys(patch).map(title).join(' + '),()=>{
    commit(patch); activate(part.top.length?'top':'root'); layout(true);
  },'primary']);
  modal(tr('按拍位替换音符','Replace notes by beat'),[
    current.title+' · Top '+part.top.length+' · Root '+part.root.length,
    tr('本曲速度和未导入的轨道保持不变。','Keep the current tempo and any omitted part.')],choices);
}
async function openMidi(midi,name,ticket,replace=false) {
  check(midi.groups.length,'没有可编辑的音符，已排除打击乐通道。','No pitched notes. Percussion is excluded.');
  const names=midi.groups.map(g=>g.name.toLowerCase());
  async function select(part) {
    if (ticket!==reading) return;
    if (replace) return replaceNotesFromFile(part);
    const info=midi.repaired ? tr('已闭合未结束的音符','Repaired dangling notes') :
      midi.endTick<16*midi.ppq?tr('末尾不足四小节，已留空。','Padded with silence to four bars.'):'';
    try {
      const row=await prepare({...part,id:1,title:name.replace(/\.(mid|midi)$/i,''),
        sha256:midi.sourceHash,info});
      if (ticket===reading) installRows([row],row.id,null,row.top.length?'top':'root');
    } catch(e) { report(e); }
  }
  const simple=names.length===1 || (names.length===2 && names.includes('top') && names.includes('root'));
  if (!simple || midi.endTick>16*midi.ppq) return assignTracks(midi,select);
  const root=names.indexOf('root'),top=names.length===1 ? (root===0?-1:0) : names.indexOf('top');
  await select(MotifMidi.excerpt(midi,1,top<0?'':String(top),root<0?'':String(root),true));
}
async function openFile(file,replace=false) {
  if (!file || busy() || $('dialog').open) return;
  const ticket=++reading;
  try {
    if (!replace && /\.json$/i.test(file.name)) {
      const data=JSON.parse(await file.text());
      if (data?.schema===schema) await restoreBackup(data,ticket);
      else await openCatalog(data,ticket);
    } else {
      const bytes=new Uint8Array(await file.arrayBuffer());
      const midi=readMidi(bytes);
      midi.sourceHash=await hashBytes(bytes);
      if (ticket===reading) await openMidi(midi,file.name,ticket,replace);
    }
  } catch(e) { if (ticket===reading) report(e); }
}
function pickFile(replace=false) {
  replacePart=replace;
  $('file').accept=replace?'.mid,.midi':'.mid,.midi,.json';
  $('file').click();
}
$('file').onchange=e=>{
  const file=e.target.files[0]; e.target.value='';
  openFile(file,replacePart);
};
$('open').onclick=$('startOpen').onclick=()=>pickFile();
document.addEventListener('dragover',e=>e.preventDefault());
document.addEventListener('drop',e=>{
  e.preventDefault();
  const file=e.dataTransfer.files[0];
  if (current && file?.type.startsWith('audio/') && !/\.midi?$/i.test(file.name)) attachRecording(file);
  else openFile(file);
});

async function attachRecording(file) {
  const row=current;
  if (file && await audio.attach(file,draft().offset) && current===row) {
    attachments.set(row,file);
    drawWave();
  }
}
$('attach').onclick=()=>$('audioFile').click();
$('audioFile').onchange=e=>{
  const file=e.target.files[0]; e.target.value='';
  attachRecording(file);
};
$('offset').onchange=e=>{
  const value=e.target.valueAsNumber;
  if (Number.isFinite(value) && value>=0 && (!state.hasSource || audio.setOffset(value))) {
    commit({offset:value},[...selection],false);
    drawWave();
  } else e.target.value=draft().offset;
};
$('detach').onclick=()=>{
  attachments.delete(current);
  audio.detach();
  drawWave();
};
