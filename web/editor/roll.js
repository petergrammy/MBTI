// All pointer coordinates are measured against the same 192-step timeline.
const view=$('viewport'), plane=$('plane');
let rowHeight=18, stepWidth=5, panMode=false;
const yFor=p=>(127-p)*rowHeight;
const percent=t=>100*t/192+'%';
function scaleCanvas(canvas,width,height) {
  // At 4× zoom the entire 128-row grid can exceed a mobile canvas's pixel budget.
  const scale=Math.min(window.devicePixelRatio||1,2,Math.sqrt(15_000_000/(width*height)));
  canvas.style.width=width+'px'; canvas.style.height=height+'px';
  canvas.width=Math.round(width*scale); canvas.height=Math.round(height*scale);
  const ctx=canvas.getContext('2d');
  ctx.scale(scale,scale);
  return ctx;
}
function drawWave() {
  const el=$('wave'), w=el.clientWidth, h=el.clientHeight, peaks=audio.waveform();
  const ctx=scaleCanvas(el.querySelector('canvas'),w,h);
  if (!peaks.length) {
    ctx.fillStyle='#59786d';
    ctx.font='12px system-ui, sans-serif';
    ctx.textAlign='center';
    ctx.textBaseline='middle';
    ctx.fillText(tr('点按定位，拖选播放范围','Click to seek or drag to select a range'),w/2,h/2,w);
    return;
  }
  ctx.fillStyle='#5e9985';
  peaks.forEach((v,i)=>{
    const size=Math.max(1,h*v*.0095);
    ctx.fillRect(w*i/peaks.length,(h-size)/2,Math.max(.75,w/peaks.length-.55),size);
  });
}
function align() {
  $('keys').style.transform='translateY('+(-view.scrollTop)+'px)';
  $('ruler').style.transform='translateX('+(-view.scrollLeft)+'px)';
}
view.onscroll=align;
function centerPitch() {
  const notes=take()[layer], pitches=notes.map(n=>n[0]);
  const p=pitches.length?(Math.max(...pitches)+Math.min(...pitches))/2:(layer==='top'?66:42);
  view.scrollTop=yFor(p)+rowHeight/2-view.clientHeight/2;
  align();
}
function layout(fit=false) {
  const oldWidth=stepWidth;
  const oldCenter=(view.scrollLeft+view.clientWidth/2)/oldWidth;
  if (fit) {
    const pitches=take()[layer].map(n=>n[0]);
    const span=pitches.length?Math.max(...pitches)-Math.min(...pitches)+5:18;
    rowHeight=clamp(Math.floor(view.clientHeight/span),12,22);
  }
  const height=rowHeight*128;
  plane.style.height=height+'px';
  const width=Math.max(660,view.clientWidth)*zoom;
  stepWidth=width/192;
  plane.style.width=width+'px';
  $('wave').parentElement.style.paddingRight=(view.offsetWidth-view.clientWidth)+'px';
  $('keys').style.height=height+'px';
  $('ruler').style.width=width+'px';
  $('keys').replaceChildren(); $('ruler').replaceChildren();
  const ctx=scaleCanvas($('lines'),width,height);
  for (let p=127;p>=0;p--) {
    const y=yFor(p), key=document.createElement('button');
    key.tabIndex=-1; key.dataset.pitch=p; key.title=pitchName(p)+' · MIDI '+p;
    key.style.top=y+'px'; key.style.height=rowHeight+'px';
    key.className=black(p)?'black':p%12===0?'c':'';
    key.textContent=black(p)&&rowHeight<16?'':pitchName(p);
    key.onpointerdown=e=>{
      e.preventDefault();
      if (toneView.picking) editorPanel.pick(p%12);
      else audio.preview(p);
    };
    $('keys').append(key);
    ctx.fillStyle=black(p)?'#eff3ef':'#fcfdfa';
    ctx.fillRect(0,y,width,rowHeight);
    ctx.fillStyle=p%12===0?'#c7d7ce':'#e4eae4';
    ctx.fillRect(0,y+rowHeight-1,width,1);
  }
  const minor=grid()===1&&stepWidth<7?3:grid();
  for (let t=0;t<192;t+=minor) {
    ctx.fillStyle=t%48===0?'#a5bbb0':t%12===0?'#cbd9d0':'#d4ded668';
    ctx.fillRect(Math.round(t*stepWidth),0,t%48===0?1.5:1,height);
    if (t%12) continue;
    const mark=document.createElement('span');
    mark.style.left=percent(t);
    if (t%48===0) {
      mark.className='measure'; mark.dataset.bar=t;
      mark.title=tr('只听第 '+(t/48+1)+' 小节','Play bar '+(t/48+1)+' only');
      mark.textContent='0'+(t/48+1);
    } else mark.textContent=(1+Math.floor(t/48))+'.'+(1+(t%48)/12);
    $('ruler').append(mark);
  }
  if (fit) { view.scrollLeft=0; centerPitch(); }
  else view.scrollLeft=oldCenter*stepWidth-view.clientWidth/2;
  align(); shade(); renderNotes(); drawWave();
  $('zoomOut').disabled=zoom===1; $('zoomIn').disabled=zoom===4;
}
function shade(active=range) {
  for (const b of all('.before')) { b.style.width=percent(active[0]); b.hidden=!active[0]; }
  for (const b of all('.after')) { b.style.width=percent(192-active[1]); b.hidden=active[1]===192; }
  let standard=false;
  for (const b of all('[data-range]')) {
    const on=b.dataset.range===active.join(',');
    b.classList.toggle('on',on);
    b.setAttribute('aria-pressed',String(on));
    if (on) standard=true;
  }
  const bar=active[1]-active[0]===48 && active[0]%48===0;
  const label=bar ? tr('第 '+(active[0]/48+1)+' 小节','Bar '+(active[0]/48+1)) :
    tr(active.join('–')+' 格','Steps '+active.join('–'));
  $('whichRange').textContent=standard?'':label;
}
function renderNotes() {
  const score=take(), frag=document.createDocumentFragment();
  for (const k of [layer==='top'?'root':'top',layer]) {
    score[k].forEach((note,index)=>{
      const active=k===layer;
      const ghost=active && drag?.display?.get(note);
      const [p,s,e,v]=ghost||note;
      const b=document.createElement('div');
      b.className='note '+k;
      if (!active) b.classList.add('inactive');
      else if (selection.has(note)) b.classList.add('sel');
      b.style.top=(yFor(p)+1)+'px';
      b.style.left=percent(s);
      b.style.width=Math.max(3,(e-s)*stepWidth-1)+'px';
      b.style.height=(rowHeight-2)+'px';
      b.style.paddingLeft=(e-s)*stepWidth<16?'0':'4px';
      b.dataset.index=index; b.dataset.pitch=p; b.dataset.step=s;
      b.dataset.end=e; b.dataset.velocity=v;
      b.textContent=(e-s)*stepWidth>29?pitchName(p):'';
      b.title=title(k)+' · '+pitchName(p)+' · '+tr(
        '起格 '+s+' · 时值 '+(e-s)+' · 力度 '+v,
        'Start '+s+' · Length '+(e-s)+' · Velocity '+v);
      frag.append(b);
    });
  }
  if (drag?.kind==='new') {
    const [p,s,e]=drag.note, n=document.createElement('div');
    n.className='note sel '+layer;
    Object.assign(n.style,{pointerEvents:'none',left:percent(s),top:(yFor(p)+1)+'px',
      height:(rowHeight-2)+'px',width:Math.max(3,(e-s)*stepWidth-1)+'px'});
    frag.append(n);
  }
  $('notes').replaceChildren(frag);
  paintMode();
}
function inspector() {
  const d=take(), h=transaction();
  $('nt').textContent=d.top.length; $('nr').textContent=d.root.length;
  for (const b of all('[data-track]')) {
    b.parentElement.classList.toggle('editing',b.dataset.track===layer);
    b.setAttribute('aria-pressed',String(b.dataset.track===layer));
  }
  const selected=Array.from(selection), note=selected[0];
  $('picked').textContent=!note?tr('未选音符','No selection'):selected.length>1?
    tr(selected.length+' 音',selected.length+' notes'):pitchName(note[0]);
  for (const [id,readValue,fallback] of [
    ['pitch',n=>n[0],''], ['start',n=>n[1],''],
    ['duration',n=>n[2]-n[1],defaultDuration], ['velocity',n=>n[3],defaultStrength]
  ]) {
    const input=$(id);
    const placement=id==='pitch'||id==='start';
    const value=note?readValue(note):fallback;
    const mixed=!placement && selected.some(n=>readValue(n)!==value);
    input.disabled=placement && selected.length!==1;
    input.value=input.disabled||mixed?'':value;
    input.placeholder=mixed?'—':'';
    input.title=placement?tr('选中单个音符后编辑','Select one note to edit'):
      note?tr('修改所选音符','Edit selected notes'):tr('新音符的默认值','Default for new notes');
  }
  $('undo').disabled=!h.past.length;
  $('redo').disabled=!h.future.length;
  $('remove').disabled=!note;
  $('hint').textContent=panMode?
    tr('拖动卷帘平移，再点「平移」或按 H 继续编辑。','Drag to pan. Click Pan or press H to edit again.'):
    tr('点空白或拖画加音 · 拖音符移动 · 拖边缘改时值 · 右键删除 · Shift 框选',
       'Click or drag to draw · Drag notes to move, edges to resize · Right-click to delete · Shift-drag to select');
}
function selectNotes(list) { selection=new Set(list); renderNotes(); inspector(); }
function replaceNotes(removing,adding) {
  const result=draft()[layer].filter(n=>!removing.has(n)).concat(adding);
  return commit({[layer]:result},adding);
}
function removeSelected() {
  if (busy()||!selection.size) return;
  replaceNotes(selection,[]);
}
function revealNote([p,s,e]) {
  if (yFor(p)<view.scrollTop || yFor(p)+rowHeight>view.scrollTop+view.clientHeight)
    view.scrollTop=yFor(p)-view.clientHeight/2;
  if (s*stepWidth<view.scrollLeft || e*stepWidth>view.scrollLeft+view.clientWidth)
    view.scrollLeft=s*stepWidth-view.clientWidth/3;
}
function nudge(dp,dt) {
  if (busy()||!selection.size) return;
  const notes=Array.from(selection);
  const next=notes.map(([p,s,e,v])=>[p+dp,s+dt,e+dt,v]);
  if (!replaceNotes(selection,next)) return;
  revealNote(next[0]);
  if (dp) audition(next[0][0],next[0][3]);
}
function changeField(id) {
  const el=$(id);
  if (!el.value || !el.validity.valid || busy()) { inspector(); return; }
  const value=Number(el.value);
  if (!selection.size) {
    if (id==='duration') defaultDuration=value;
    if (id==='velocity') defaultStrength=value;
    inspector();
    return;
  }
  const notes=Array.from(selection).map(([p,s,e,v])=>{
    if (id==='pitch') p=value;
    if (id==='start') { e+=value-s; s=value; }
    if (id==='duration') e=s+value;
    if (id==='velocity') v=value;
    return [p,s,e,v];
  });
  if (!replaceNotes(selection,notes)) return;
  if (id==='pitch'||id==='start') revealNote(notes[0]);
  if (id==='pitch'||id==='velocity') audition(notes[0][0],notes[0][3]);
}
function point(event) {
  const bounds=plane.getBoundingClientRect();
  const x=clamp(event.clientX-bounds.left,0,bounds.width-.01);
  const y=clamp(event.clientY-bounds.top,0,bounds.height-.01);
  return {t:x/stepWidth, p:127-Math.floor(y/rowHeight), x,y};
}
function edge(el,x) {
  const box=el.getBoundingClientRect();
  const grip=Math.min(6,box.width*.22);
  return x<box.left+grip?'start':x>box.right-grip?'end':'move';
}
function showHover(event) {
  const {p,t}=point(event);
  if (hoverPitch!==p) {
    $('keys').querySelector('.lit')?.classList.remove('lit');
    $('keys').children[127-p]?.classList.add('lit');
    hoverPitch=p;
  }
  $('pointer').textContent=pitchName(p)+' · '+p+' · '+tr(Math.floor(t)+' 格','Step '+Math.floor(t));
  $('rowGlow').hidden=false;
  $('rowGlow').style.top=yFor(p)+'px';
  $('rowGlow').style.height=rowHeight+'px';
  const el=event.target.closest('.note');
  if (el) el.style.cursor=edge(el,event.clientX)==='move'?'grab':'ew-resize';
}
function setPan(value) {
  if (drag) return;
  panMode=value;
  $('pan').classList.toggle('on',value);
  $('pan').setAttribute('aria-pressed',String(value));
  plane.classList.toggle('pan',value);
  inspector();
}
$('pan').onclick=()=>setPan(!panMode);
plane.onpointerleave=()=>{
  $('keys').querySelector('.lit')?.classList.remove('lit');
  hoverPitch=null; $('pointer').textContent=''; $('rowGlow').hidden=true;
};
plane.oncontextmenu=event=>{
  event.preventDefault();
  const node=event.target.closest('.note:not(.inactive)');
  if (!node||panMode||toneView.picking||busy()) return;
  const n=draft()[layer][Number(node.dataset.index)];
  if (n) replaceNotes(new Set([n]),[]);
};
plane.onpointerdown=event=>{
  if (!event.isPrimary || drag) return;
  if (toneView.picking && event.button===0) {
    event.preventDefault();
    editorPanel.pick(point(event).p%12);
    return;
  }
  if ((panMode && event.button===0) || event.button===1) {
    event.preventDefault();
    drag={kind:'pan',pointer:event.pointerId,x:view.scrollLeft+event.clientX,y:view.scrollTop+event.clientY};
    plane.setPointerCapture(event.pointerId);
    plane.classList.add('panning');
    return;
  }
  if (event.button!==0 || busy()) return;
  event.preventDefault(); view.focus({preventScroll:true});
  // Blurring a numeric field can commit an edit and replace the node under the pointer.
  if (!event.target.isConnected) return;
  const a=point(event), unit=event.altKey?1:grid();
  const el=event.target.closest('.note');
  const multi=event.shiftKey||event.metaKey||event.ctrlKey;
  const previous=new Set(selection);
  if (el) {
    if (el.classList.contains('inactive')) return;
    const n=draft()[layer][Number(el.dataset.index)];
    if (multi && selection.has(n)) { selection.delete(n); selectNotes(selection); return; }
    const kind=edge(el,event.clientX);
    if (kind!=='move'||(!multi&&!selection.has(n))) selection.clear();
    selection.add(n); audition(n[0],n[3]);
    drag={kind,a,n,unit,initial:new Set(selection),single:!multi};
  } else if (multi) {
    drag={kind:'box',a,unit};
  } else {
    selection.clear();
    const s=clamp(roundTo(a.t,unit),0,192-unit);
    drag={kind:'new',a,unit,n:[a.p,s,Math.min(192,s+defaultDuration),defaultStrength]};
    drag.note=drag.n;
    audition(a.p,defaultStrength);
  }
  drag.previous=previous;
  drag.source=draft()[layer];
  drag.pointer=event.pointerId;
  plane.setPointerCapture(event.pointerId); renderNotes(); inspector();
};
plane.onpointermove=event=>{
  if (drag?.kind==='pan' && drag.pointer===event.pointerId) {
    view.scrollLeft=drag.x-event.clientX;
    view.scrollTop=drag.y-event.clientY;
    return;
  }
  if (panMode) return;
  showHover(event);
  if (!drag || drag.pointer!==event.pointerId) return;
  const b=point(event), {kind,a,n}=drag, unit=event.altKey?1:drag.unit;
  if (!drag.moved && Math.hypot(b.x-a.x,b.y-a.y)<3) return;
  drag.moved=true;
  if (kind==='box') {
    const left=Math.min(a.t,b.t), right=Math.max(a.t,b.t);
    const low=Math.min(a.p,b.p), high=Math.max(a.p,b.p);
    selection=new Set(drag.previous);
    for (const note of draft()[layer]) {
      if (note[0]>=low && note[0]<=high && note[1]<right && note[2]>left) selection.add(note);
    }
    const box=$('box'); box.hidden=false;
    Object.assign(box.style,{left:percent(left),width:percent(right-left),top:yFor(high)+'px',height:(high-low+1)*rowHeight+'px'});
  } else if (kind==='new') {
    const t=roundTo(b.t,unit);
    const end=t<n[1]?n[1]:Math.min(192,Math.max(n[1]+unit,t));
    drag.note=[n[0],Math.min(n[1],t),end,n[3]];
  } else if (kind==='move') {
    const notes=Array.from(drag.initial);
    const dt=clamp(roundTo(b.t-a.t,unit),-Math.min(...notes.map(m=>m[1])),192-Math.max(...notes.map(m=>m[2])));
    const dp=clamp(b.p-a.p,-Math.min(...notes.map(m=>m[0])),127-Math.max(...notes.map(m=>m[0])));
    drag.display=new Map(notes.map(m=>[m,[m[0]+dp,m[1]+dt,m[2]+dt,m[3]]]));
    if (dp!==drag.dp && (dp || drag.dp)) audition(n[0]+dp,n[3]);
    drag.dp=dp;
  } else {
    const note=n.slice(), dt=roundTo(b.t-a.t,unit);
    if (kind==='start') note[1]=clamp(n[1]+dt,0,n[2]-1);
    else note[2]=clamp(n[2]+dt,n[1]+1,192);
    drag.display=new Map([[n,note]]);
  }
  renderNotes();
};
function endDrag(event,cancel=false) {
  if (!drag || (event && event.pointerId!==drag.pointer)) return;
  const d=drag;
  drag=null;
  $('box').hidden=true;
  if (plane.hasPointerCapture(d.pointer)) plane.releasePointerCapture(d.pointer);
  if (d.kind==='pan') { plane.classList.remove('panning'); return; }
  if (draft()[layer]!==d.source) { renderNotes(); inspector(); return; }
  if (cancel) { selectNotes(d.previous); return; }
  if (d.kind==='new') {
    selection=d.previous;
    replaceNotes(new Set(),[d.note]);
  }
  else if (d.display) replaceNotes(d.initial,Array.from(d.display.values()));
  else if (d.single && !d.moved) selectNotes([d.n]);
  else { renderNotes(); inspector(); }
}
plane.onpointerup=e=>endDrag(e);
plane.onpointercancel=e=>endDrag(e,true);
plane.onlostpointercapture=e=>endDrag(e,true);

function addTimeline(element) {
  const time=e=>{
    const r=element.getBoundingClientRect();
    return clamp((e.clientX-r.left)*192/r.width,0,192);
  };
  let start=null,bar=null,unit;
  element.onpointerdown=e=>{
    if (e.button!==0 || !e.isPrimary) return;
    e.preventDefault(); start=time(e); bar=e.target.dataset.bar; unit=e.altKey?1:grid();
    element.setPointerCapture(e.pointerId);
  };
  function interval(e) {
    const x=time(e),a=roundTo(Math.min(x,start),unit),b=roundTo(Math.max(x,start),unit);
    return a<b && Math.abs(x-start)*element.clientWidth/192>4?[a,b]:null;
  }
  element.onpointermove=e=>{
    if (start!==null) shade(interval(e)||range);
  };
  element.onpointerup=e=>{
    if (start===null) return;
    const pair=interval(e), at=clamp(time(e),0,191.999);
    start=null;
    if (pair) setRange(...pair);
    else if (bar!==undefined) setRange(Number(bar),Number(bar)+48);
    else {
      if (at<range[0]||at>=range[1]) setRange(0,192);
      audio.seek(at); shade();
    }
  };
  element.onpointercancel=element.onlostpointercapture=()=>{
    if (start!==null) { start=null; shade(); }
  };
  element.ondblclick=()=>setRange(0,192);
}
addTimeline($('wave')); addTimeline($('ruler'));
