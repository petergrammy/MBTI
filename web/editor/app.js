$('play').onclick=audio.toggle;
$('reset').onclick=audio.stop;
$('context').onclick=audio.context;
$('loop').onclick=()=>audio.setLoop(!state.loop);
$('speed').onchange=()=>audio.setSpeed(Number($('speed').value));
$('hearRoot').onclick=()=>soloToggle('root');
$('hearTop').onclick=()=>soloToggle('top');
$('prev').onclick=()=>moveSong(-1);
$('next').onclick=()=>moveSong(1);
$('search').oninput=search;
$('filter').onchange=search;
$('ratingFilter').onchange=search;
$('rating90').onclick=()=>{
  const filter=$('ratingFilter');
  filter.value=filter.value==='90'?'all':'90';
  search();
};
$('phoneList').onchange=()=>choose(rows.find(r=>r.id===Number($('phoneList').value)));
$('menu').onclick=()=>document.querySelector('aside').toggleAttribute('hidden');
$('snap').onchange=()=>layout();
$('fit').onclick=()=>{zoom=1; layout(true);};
$('zoomIn').onclick=()=>{zoom=Math.min(4,zoom*2);layout();};
$('zoomOut').onclick=()=>{zoom=Math.max(1,zoom/2);layout();};
$('undo').onclick=()=>historyStep(true);
$('redo').onclick=()=>historyStep(false);
$('remove').onclick=removeSelected;
$('done').onclick=()=>{
  if (busy()) return;
  commit({done:!draft().done},Array.from(selection),false);
  if (draft().done) toast(tr('已标记完成。再次改谱会回到未完成。','Done. Further note edits will reopen this track.'));
};
for (const id of ['pitch','start','duration','velocity']) {
  $(id).onchange=()=>changeField(id);
  $(id).onkeydown=e=>{ if (e.key==='Enter') e.target.blur(); };
}
for (const b of all('[data-mode]')) b.onclick=()=>audio.listen(b.dataset.mode);
for (const b of all('[data-track]')) b.onclick=()=>activate(b.dataset.track);
for (const b of all('[data-range]')) b.onclick=()=>setRange(...b.dataset.range.split(',').map(Number));
$('clear').onclick=()=>{
  if (busy()) return;
  const notes=draft()[layer];
  const removeFrom=(s,e)=>commit({[layer]:notes.filter(n=>n[1]<s||n[1]>=e)});
  const choices=[[tr('清空整轨','Entire part'),()=>removeFrom(0,192)]];
  if (!equal(range,[0,192])) choices.push([tr('清空播放范围','Playback range')+' ('+range.join('–')+')',()=>removeFrom(...range)]);
  modal(title(layer)+tr(' · 清空音符？',' · Clear notes?'),
    [tr('仅删除起点在范围内的音符。另一轨保持不变，可撤销。','Removes notes starting in the range. You can undo this.')],choices,true);
};
$('restore').onclick=()=>{
  if (!busy()) confirmEdit(title(layer)+tr(' · 还原？',' · Revert?'),
    tr('仅还原当前轨，可撤销。','Revert only this part to the imported notes. You can undo this.'),()=>{
      commit({[layer]:current[layer]}); layout(true);
    },tr('还原当前轨','Revert part'));
};

window.addEventListener('keydown',e=>{
  if (!current || $('recordingPanel')?.open || $('dialog').open || e.isComposing) return;
  if ((e.ctrlKey||e.metaKey) && e.key.toLowerCase()==='s') {
    e.preventDefault();
    e.target.blur();
    saveBackup();
    return;
  }
  if (['TEXTAREA','INPUT','SELECT'].includes(e.target.tagName)) return;
  const command=e.ctrlKey||e.metaKey, key=e.key.toLowerCase();
  if (key==='escape') {
    if (toneView.picking) editorPanel.cancelPick();
    else if (drag) endDrag(null,true);
    else if (panMode) setPan(false);
    else selectNotes([]);
    return;
  }
  if (drag) return;
  if (command) {
    if (key==='z'||key==='y') {e.preventDefault();historyStep(key==='z'&&!e.shiftKey);}
    if (key==='a') {e.preventDefault();if (!busy()) selectNotes(draft()[layer]);}
    return;
  }
  if (e.code==='Space') { e.preventDefault(); if (!e.repeat) audio.toggle(); }
  else if (key==='home') { e.preventDefault();audio.stop(); }
  else if (['1','2','3'].includes(key)) audio.listen(['source','top','both'][Number(key)-1]);
  else if (key==='l') audio.setLoop(!state.loop);
  else if (key==='h') setPan(!panMode);
  else if (key==='t') activate('top');
  else if (key==='r') activate('root');
  else if (key==='['||key===']') moveSong(key==='['?-1:1);
  else if (key==='delete'||key==='backspace') { e.preventDefault(); removeSelected(); }
  else if (key==='?') $('help').click();
  else if (key.startsWith('arrow') && selection.size) {
    e.preventDefault();
    const dt=e.altKey?1:grid(), dp=e.shiftKey?12:1;
    nudge(key==='arrowup'?dp:key==='arrowdown'?-dp:0,key==='arrowleft'?-dt:key==='arrowright'?dt:0);
  }
});
for (const el of all('select')) el.addEventListener('change',()=>el.blur());
new ResizeObserver(()=>{ if (current && !drag) layout(); }).observe(view);
window.addEventListener('beforeunload',e=>{
  if (failedSaves.size && projects.size) { e.preventDefault(); e.returnValue=''; }
});
