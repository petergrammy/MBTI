// Each lane must remain ordered and non-overlapping. Search nearby grid lines
// jointly so a short note between two long ones is never rounded away.
function quantizeTrack(notes, unit, edges='both', picked=null) {
  if (![1,3,4,6,12].includes(unit) || !['both','start'].includes(edges)) {
    const message='Choose a valid grid and alignment mode.';
    throw RangeError(typeof tr==='function'?tr('请选择有效的网格和对齐方式。',message):message);
  }
  const mono=notes.every((note,i)=>!i || notes[i-1][2]<=note[1]);
  const lanes=new Map(), replacements=new Map();
  for (const note of notes) {
    // In onset-only mode durations are fixed. Different pitches can overlap.
    const key=mono && edges==='both' ? 'melody' : note[0];
    if (!lanes.has(key)) lanes.set(key,[]);
    lanes.get(key).push(note);
  }
  function options(note) {
    // Unselected notes still constrain the free space on either side.
    if (picked && !picked.has(note)) return [[note[1],note[2]]];
    const [,start,end]=note, pairs=[];
    const first=t=>Math.ceil((t-unit)/unit)*unit;
    for (let a=Math.max(0,first(start)); a<=start+unit && a<192; a+=unit) {
      if (edges==='start') {
        if (a+end-start<=192) pairs.push([a,a+end-start]);
      } else {
        for (let b=Math.max(a+unit,first(end)); b<=Math.min(192,end+unit); b+=unit)
          pairs.push([a,b]);
      }
    }
    return pairs;
  }
  for (const lane of lanes.values()) {
    // For each legal interval, keep the cheapest preceding path that ends in time.
    // Equal costs keep the earlier grid line, matching the Python implementation.
    let paths=[{end:0,cost:0}];
    for (const note of lane) {
      const next=[];
      for (const [start,end] of options(note)) {
        let prior=null;
        for (const path of paths) {
          if (path.end<=start && (!prior || path.cost<prior.cost)) prior=path;
        }
        if (!prior) continue;
        const cost=prior.cost+(start-note[1])**2+(end-note[2])**2;
        next.push({note,start,end,cost,prior});
      }
      if (!next.length) return {blocked:note};
      paths=next;
    }
    let path=paths.reduce((a,b)=>a.cost<=b.cost?a:b);
    while (path.note) {
      const {note,start,end}=path;
      if (start!==note[1] || end!==note[2])
        replacements.set(note,[note[0],start,end,note[3]]);
      path=path.prior;
    }
  }
  const result=notes.map(n=>replacements.get(n)||n).sort((a,b)=>a[1]-b[1]||a[0]-b[0]);
  const overlap=mono && result.some((n,i)=>i && result[i-1][2]>n[1]);
  return {notes:result,replacements,overlap};
}

function openQuantize() {
  if (busy()) return;
  const source=draft(), track=layer, selected=new Set(selection);
  const panel=document.createElement('div');
  panel.id='quantizer';
  panel.innerHTML=`
    <div class="qFields">
      <label>${tr('范围','Scope')}<select id="qScope"></select></label>
      <label>${tr('网格','Grid')}<select id="qStep"></select></label>
      <label>${tr('对齐','Align')}<select id="qEdges">
        <option value="both">${tr('起点和终点','Starts and ends')}</option>
        <option value="start">${tr('仅起点，保留时值','Starts only, keep length')}</option>
      </select></label>
    </div>
    <div id="qSummary" role="status"></div>
    <div id="qWarning" role="alert" hidden></div>
    <div id="qPreview" hidden>
      <table>
        <thead><tr>
          <th>${tr('声部','Part')}</th><th>${tr('音高','Pitch')}</th>
          <th>${tr('原起止格','Before')}</th><th>${tr('对齐后','After')}</th>
        </tr></thead>
        <tbody></tbody>
      </table>
    </div>
    <small>${tr('每拍 12 格。保留所有音符的音高和力度。应用后可一次撤销。',
      '12 steps per beat. All notes keep their pitch and velocity. Undo in one step.')}</small>`;
  let patch, keep, count;
  function apply() {
    if (busy() || !patch || !count) return;
    if (layer!==track || draft().top!==source.top || draft().root!==source.root) {
      toast(tr('草稿已变化，请重新预览。','The score changed. Preview it again.'));
      return;
    }
    if (commit(patch,keep)) {
      toast(tr('已对齐 '+count+' 个音符，可撤销。',
        count===1?'Quantized one note. Undo is available.':'Quantized '+count+' notes. Undo is available.'));
    }
  }
  modal(tr('贴齐网格','Quantize to grid'),[panel],[[tr('取消','Cancel')],[tr('应用','Apply'),apply,'primary']]);
  const button=$('actions').lastElementChild;
  button.id='qApply';
  const scope=$('qScope'), step=$('qStep'), edges=$('qEdges');
  if (selected.size) scope.add(new Option(tr('选中 '+selected.size+' 音','Selected ('+selected.size+')'),'selection'));
  scope.add(new Option(tr(title(track)+' 整轨','All of '+title(track)),'track'));
  scope.add(new Option(tr('两轨','Both parts'),'both'));
  for (const opt of $('snap').options) step.add(opt.cloneNode(true));
  step.value=String(grid());
  function preview() {
    const tracks=scope.value==='both'?['top','root']:[track];
    const picked=scope.value==='selection'?selected:null;
    const output=$('qPreview'), body=output.querySelector('tbody');
    const rows=document.createElement('tbody');
    const summary=$('qSummary'), warning=$('qWarning');
    const warnings=[];
    button.disabled=true; output.hidden=true; warning.hidden=true;
    body.replaceChildren();
    patch={}; keep=[]; count=0;
    let total=0, farthest=0;
    for (const key of tracks) {
      const result=quantizeTrack(source[key],Number(step.value),edges.value,picked);
      if (result.blocked) {
        const [pitch,start]=result.blocked;
        patch=null;
        summary.textContent=tr('当前网格放不下所有音符。','The grid is too coarse for these notes.');
        warning.textContent=tr(
          title(key)+' 第 '+start+' 格的 '+pitchName(pitch)+' 附近有音符会重叠。请选更细的网格或调整范围。',
          title(key)+' notes would overlap near '+pitchName(pitch)+' at step '+start+'. Choose a finer grid or change the scope.');
        warning.hidden=false;
        return;
      }
      if (result.overlap) warnings.push(tr(
        title(key)+' 保留时值后有不同音高的音符重叠，可改选「起点和终点」。',
        'Keeping lengths causes different pitches in '+title(key)+' to overlap. Try “Starts and ends”.'));
      patch[key]=result.notes;
      total+=picked?picked.size:source[key].length;
      if (key===track) keep=Array.from(selected,n=>result.replacements.get(n)||n);
      for (const note of source[key]) {
        const after=result.replacements.get(note);
        if (!after) continue;
        count++;
        farthest=Math.max(farthest,Math.abs(note[1]-after[1]),Math.abs(note[2]-after[2]));
        const row=rows.insertRow();
        for (const text of [title(key),pitchName(note[0]),note[1]+'–'+note[2],after[1]+'–'+after[2]])
          row.insertCell().textContent=text;
      }
    }
    if (!total) summary.textContent=tr('范围内没有音符。','No notes in this scope.');
    else if (!count) summary.textContent=tr('全部 '+total+' 个音符已对齐。',
      total===1?'This note is already on the grid.':'All '+total+' notes are already on the grid.');
    else summary.textContent=tr('将调整 '+count+' / '+total+' 个音符，最多移动 '+farthest+' 格。',
      'Notes to move '+count+' / '+total+' · Up to '+farthest+(farthest===1?' step':' steps'));
    warning.textContent=warnings.join(' ');
    warning.hidden=!warnings.length;
    // A conflict in either part prevents showing a partial preview.
    body.replaceWith(rows);
    output.hidden=!count;
    output.scrollTop=0;
    button.disabled=!count;
  }
  scope.onchange=step.onchange=edges.onchange=preview;
  preview();
}

if (typeof document!=='undefined') $('quantize').onclick=openQuantize;
if (typeof module!=='undefined' && module.exports) module.exports=quantizeTrack;
