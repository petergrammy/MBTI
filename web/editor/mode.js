let toneView={tonic:null,scale:null,picking:false};
let modeSong=null, locateStep=-1, lastPitchClass=null;

function validateTonality(data) {
  const scope=data?.scope;
  if (![TonalityPanel.legacy,TonalityPanel.schema].includes(data?.schema) ||
      (data.midiHash!=null && !/^[a-f0-9]{64}$/.test(data.midiHash)) ||
      typeof data.stale!=='boolean' || scope?.ppq!==12 ||
      !Number.isInteger(scope.start) || !Number.isInteger(scope.end) ||
      scope.start<0 || scope.end>192 || scope.start>=scope.end ||
      !Array.isArray(scope.tracks) || ![['top'],['root'],['top','root']].some(names=>equal(names,scope.tracks)))
    throw Error(tr('调式标签或分析范围无效，未导入。','Invalid key label or analysis scope.'));
  try {
    return {...TonalityPanel.normalize(data),schema:TonalityPanel.schema};
  } catch { throw Error(tr('调式标签无效，未导入。','Invalid key label.')); }
}

// Hash the exact two-track export. The source row's sha256 identifies the recording.
async function editorMidiHash(row) {
  const digest=await crypto.subtle.digest('SHA-256',MotifMidi.encode(row));
  return Array.from(new Uint8Array(digest),n=>n.toString(16).padStart(2,'0')).join('');
}

const editorPanel=TonalityPanel.create($('tonalPanel'),{
  lang:document.documentElement.lang,
  onHighlight(next) {
    toneView=next;
    if (next.picking && panMode) setPan(false);
    paintMode();
  },
  onPreview(pc) {
    const notes=modeTracks().flatMap(t=>t.notes).filter(n=>n[0]%12===pc && inModeRange(n));
    if (notes.length) audio.preview(notes[0][0],notes[0][3]);
    else toast(tr('当前范围内没有这个音，已保留主音选择。','No matching note in this range.'));
  },
  onLocate:locatePitch,
  onSave(data) {
    if (busy()) return false;
    const ok=commit({tonality:validateTonality(data)},[...selection],false);
    if (ok) toast(tr('本曲的调式判断已记录，可随 JSON 备份导出。','Key saved with this draft.'));
    return ok;
  }
});
const modeControls=$('tonalPanel').querySelector('.tm-extra');
modeControls.innerHTML=`
  <label>${tr('声部','Parts')}<select id="modeTrack">
    <option value="both">Top + Root</option><option value="top">${tr('仅 Top','Top only')}</option><option value="root">${tr('仅 Root','Root only')}</option>
  </select></label>
  <label>${tr('分析范围','Scope')}<select id="modeSpan">
    <option value="all">${tr('整句','Full phrase')}</option><option value="loop">${tr('当前播放范围','Playback range')}</option>
  </select></label>
  <span id="modeMeasure"></span><button type="button" id="modeSaved" hidden>${tr('回到已标范围','Show saved scope')}</button>`;
$('modeTrack').onchange=$('modeSpan').onchange=syncMode;
$('modeSaved').onclick=()=>{
  const {tracks,start,end}=draft().tonality.scope;
  $('modeTrack').value=tracks.length===2?'both':tracks[0];
  $('modeSpan').value=start===0&&end===192?'all':'loop';
  setRange(start,end);
};
function modeTracks() {
  return ['top','root'].filter(k=>['both',k].includes($('modeTrack').value))
    .map(name=>({name,notes:draft()[name]}));
}
function inModeRange(n) {
  return $('modeSpan').value==='all' || (n[1]<range[1] && n[2]>range[0]);
}
function paintMode() {
  const {tonic,scale,picking}=toneView;
  const shown=!$('tonalPanel').hidden;
  $('score').classList.toggle('modePicking',shown && picking);
  for (const key of $('keys').children)
    key.classList.toggle('modeKey',shown && Number(key.dataset.pitch)%12===tonic);
  for (const node of $('notes').children) {
    const track=node.classList.contains('root')?'root':'top';
    const pc=Number(node.dataset.pitch)%12;
    const note=draft()[track][Number(node.dataset.index)];
    const active=shown && note && inModeRange(note) && ['both',track].includes($('modeTrack').value);
    node.classList.toggle('modeCenter',!!active && pc===tonic);
    node.classList.toggle('modeOut',!!active && !!scale && !scale.includes(pc));
  }
}
function locatePitch(pc) {
  if (busy()) return;
  const notes=modeTracks().flatMap(t=>t.notes.filter(n=>n[0]%12===pc && inModeRange(n))
    .map(note=>({name:t.name,note}))).sort((a,b)=>a.note[1]-b.note[1]);
  if (!notes.length) return;
  if (pc!==lastPitchClass) locateStep=-1;
  const {name,note}=notes.find(x=>x.note[1]>locateStep)||notes[0];
  const [pitch,start,end,velocity]=note;
  lastPitchClass=pc; locateStep=start;
  if (start>=range[1] || end<=range[0]) setRange(0,192);
  if (name!==layer) activate(name);
  selectNotes([note]);
  view.scrollTop=yFor(pitch)-view.clientHeight/2;
  view.scrollLeft=start*stepWidth-view.clientWidth*.32;
  audio.seek(Math.max(start,range[0]));
  audition(pitch,velocity);
}
function syncMode() {
  const saved=draft().tonality || null;
  if (modeSong!==current) {
    modeSong=current;
    $('modeTrack').value=saved?.scope.tracks.length===1?saved.scope.tracks[0]:'both';
    $('modeSpan').value='all';
  }
  lastPitchClass=null;
  const [start,end]=$('modeSpan').value==='loop'?range:[0,192];
  const tracks=modeTracks();
  $('modeMeasure').textContent=start+'–'+end+tr(' 格 · ',' steps · ')+tracks.flatMap(t=>t.notes).filter(inModeRange).length+tr(' 音',' notes');
  $('modeSaved').hidden=!saved || (start===saved.scope.start && end===saved.scope.end &&
    equal(tracks.map(t=>t.name), saved.scope.tracks));
  editorPanel.update({
    key:current,source:pad(current.id)+' - '+current.title,ppq:12,start,end,tracks,
    hashPromise:editorMidiHash(exportScore(current))
  },saved);
}
