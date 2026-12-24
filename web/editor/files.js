function download(filename,bytes,type) {
  const url=URL.createObjectURL(new Blob([bytes],{type}));
  const a=document.createElement('a');
  a.href=url; a.download=filename;
  document.body.append(a); a.click(); a.remove();
  setTimeout(()=>URL.revokeObjectURL(url),60000);
}
const songName=r=>Archive.safePath(pad(r.id)+' - '+r.title.replace(/[\\/\x00-\x1f]/g,' ').slice(0,120));
function backupText(group) {
  return JSON.stringify({
    schema, savedAt:new Date().toISOString(), grid:12, steps:192,
    editing:{id:current.id,track:layer,range},
    songs:group.map(r=>({...payload(r),original:r}))
  },null,2);
}
function saveBackup(single=false) {
  if (busy()) return;
  const file=single?songName(current):'Motif';
  download(file+'.backup.json',backupText(single?[current]:rows),'application/json');
}
function midiFile(topOnly) {
  const name=songName(current)+(topOnly?' - Top':' - Root + Top')+'.mid';
  download(name,MotifMidi.encode(exportScore(current),topOnly),'audio/midi');
}
function zipGroup(group) {
  const files=[];
  for (const r of group) {
    for (const part of ['parts','top']) {
      files.push({name:part+'/'+songName(r)+'.mid',bytes:MotifMidi.encode(exportScore(r),part==='top')});
    }
  }
  files.push({name:'progress.json',bytes:new TextEncoder().encode(backupText(group))});
  download('Motif-'+group.length+'.zip',Archive.zip(files),'application/zip');
}
async function exportRow() {
  const {id,title,bpm,top,root,score,tonality,start,end}=exportScore(current);
  check(top.length,'请先为 Top 选轨或添加音符。','Top is empty. Assign or edit this part first.');
  const row={schema:'mbti-motif/1',id,title,score,bpm,top,root,start,end,has_root:!!root.length,grid:12,steps:192};
  if (current.audio) {
    row.audio={...current.audio,edited:!!current.audio.edited || changed(current)};
    row.sha256=current.sha256;
    row.needs_review=!draft().done;
  }
  row.midiHash=await hashBytes(MotifMidi.encode(row));
  // A selection-only review must never turn into a whole-phrase confirmation.
  if (tonality && tonality.scope.start===0 && tonality.scope.end===192 &&
      (tonality.scope.tracks.length===2 || (!root.length && tonality.scope.tracks[0]==='top'))) {
    const {status,tonic,modes,mode,stale}=tonality;
    row.tonality={status,tonic,modes,mode,stale,midiHash:row.midiHash};
  }
  return row;
}
$('export').onclick=()=>{
  if (busy()) return;
  const group=rows.filter(r=>draft(r).done);
  const options=[[tr('分轨 MIDI','Parts MIDI')+' · Root + Top',()=>midiFile(false),'primary']];
  if (draft().top.length) options.push(
    [tr('仅旋律 MIDI','Melody MIDI')+' · Top',()=>midiFile(true)],
    [tr('动机 JSON','Motif JSON'),async()=>{
      try {
        const name=songName(current);
        download(name+'.motif.json',JSON.stringify(await exportRow()),'application/json');
      } catch(e) { toast(e.message); }
    }]);
  if (group.length) options.push([tr('已完成','Done')+' · '+group.length+' · ZIP',()=>zipGroup(group)]);
  options.push([tr('全部','All')+' · '+rows.length+' · ZIP',()=>zipGroup(rows)]);
  modal(tr('导出 MIDI','Export MIDI'),[current.title+'　·　Top '+draft().top.length+' · Root '+draft().root.length,
    tr('ZIP 包含分轨、仅旋律和可恢复的进度。动机 JSON 仅携带整段调式，局部标签请导出备份。',
       'ZIP includes both MIDI versions and a backup. Use the backup for partial key labels. Motif JSON carries full-phrase labels only.')],options,true);
};
$('backup').onclick=()=>{
  if (busy()) return;
  modal(tr('备份与导入','Backups and imports'),[
    tr('草稿保存在当前浏览器。换设备或关闭无痕窗口前请备份。原声音频不写入备份。',
       'Drafts stay in this browser. Back up before changing devices or closing a private window. Audio is excluded.')],
    [[tr('备份全部进度','Back up all')+' · JSON',()=>saveBackup(),'primary'],
     [tr('备份本曲','Back up track')+' · JSON',()=>saveBackup(true)],
     [tr('从 JSON 恢复','Restore JSON'),()=>pickFile()],
     [tr('用 MIDI 替换本曲的轨道','Replace parts from MIDI'),()=>pickFile(true)]],true);
};
$('detail').onclick=()=>{
  const memo=document.createElement('textarea');
  memo.maxLength=4000; memo.value=draft().memo;
  memo.placeholder=tr('记下需要复听的位置…','Leave a review note…');
  modal(tr('选段与笔记','Review notes'),[current.title,stamp(current.start)+' — '+stamp(current.end),memo],
    [[tr('取消','Cancel')],[tr('保存笔记','Save notes'),()=>commit({memo:memo.value},Array.from(selection),false),'primary']]);
};
$('help').onclick=()=>{
  const credit=document.createElement('small');
  credit.innerHTML='<a href="https://github.com/Tonejs/audio/tree/master/salamander" target="_blank" rel="noreferrer">Salamander Grand Piano</a> · Alexander Holm · <a href="https://creativecommons.org/licenses/by/3.0/" target="_blank" rel="noreferrer">CC BY 3.0</a> · '+tr('已剪裁、淡化、转单声道','Trimmed, faded and converted to mono');
  modal(tr('校订指南','Editing guide'),[
    tr('打开 MIDI、曲库或备份。每拍 12 格，整句 192 格。载入原曲后，填写这四小节在录音中的起点秒数。','Open MIDI, a catalog or a backup. Four bars span 192 steps at 12 per beat. Attach a recording and enter its excerpt start in seconds.'),
    tr('空格播放或暂停，1 / 2 / 3 切换原曲、MIDI、叠听。L 循环，拖选范围或点小节编号。H 平移。','Space plays or pauses. 1 / 2 / 3 switch between audio, MIDI and mix. L toggles looping. Drag a range or click a bar. H pans.'),
    tr('T 和 R 切换声部。拖画新音，拖两端改时值，右键删除。Shift 多选或框选，方向键微调，Alt 逐格移动。','T and R switch parts. Drag to draw, resize from either end, right-click to delete. Shift selects multiple notes. Use arrows to move, Alt to move by one step.'),
    tr('吸附控制新编辑的步长。贴网格可预览并批量调整已有音符。同轨同音高不能重叠。','Snap controls your edits. Quantize previews changes to existing notes. The same pitch cannot overlap within a part.'),
    tr('方括号切换筛选结果，⌘ / Ctrl + Z 撤销，另加 Shift 重做，⌘ / Ctrl + S 备份全部进度。','[ and ] navigate filtered tracks. Ctrl / ⌘ + Z undoes, Shift redoes. Ctrl / ⌘ + S backs up all tracks.'),credit]);
};
