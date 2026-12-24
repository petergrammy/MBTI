// Only the converter that created this srcdoc can supply an in-memory score.
// No window message listener or remote resource is needed in either mode.
window.studio = {
  stop:()=>audio.stop(),
  canReplace() {
    return !projects.size || !failedSaves.size || confirm(tr(
      '上个项目有未保存的草稿。要丢弃并打开新文件吗？取消可返回校订室备份。',
      'Discard unsaved drafts and open the new file? Cancel to back up the previous session.'));
  },
  async mount(input,close) {
    $('back').hidden=$('applyEditor').hidden=false;
    $('back').onclick=()=>close(null);
    const applied=new WeakMap();
    $('applyEditor').onclick=async()=>{
      if (!current || busy()) return;
      const source=current;
      $('applyEditor').disabled=true;
      try {
        const row=await exportRow();
        if (current!==source) return;
        // A partial excerpt receives its own catalog ID on the first return.
        // Further edits to that same excerpt update it in place.
        if (applied.has(source)) row.id=applied.get(source);
        const id=await close(row,rows===initial || applied.has(source));
        applied.set(source,id);
      } catch(e) { toast(e.message); }
      finally { $('applyEditor').disabled=false; }
    };
    let initial=null;
    try {
      const ticket=++reading;
      if (input?.catalog) await openCatalog(input.catalog,ticket,input.id,input.recording);
      else if (input?.midi) await openMidi(input.midi,input.name,ticket);
      if (input?.inPlace) initial=rows;
    } catch(e) { report(e); }
  }
};
$('menu').disabled=true;
$('applyEditor').disabled=true;

createAudioTool({
  onShow:()=>audio.stop(),
  async onEdit(row,recording) {
    try { await openCatalog([row],++reading,row.id,recording); }
    catch (error) { report(error); }
  }
});
