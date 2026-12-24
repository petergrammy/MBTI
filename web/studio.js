// Keep the editor's keyboard handling and styles isolated until it is opened.
(() => {
  const dialog=$('studio'), frame=$('studioFrame');
  let previous=null, mounted=false, building=false;
  function dismiss() {
    frame.contentWindow.studio?.stop();
    dialog.close();
    document.documentElement.classList.remove('editing');
  }
  dialog.addEventListener('cancel',event=>{event.preventDefault(); dismiss();});
  const sessionKey=()=>[midi,$('mfTop').value,$('mfRoot').value,$('mfBar').value,JSON.stringify(modeSite.getConfirmed())];
  async function launch(recordingInput=null) {
    if (building) return;
    building=true;
    try {
      const input=recordingInput || motifSite.editorInput();
      const key=sessionKey();
      $('stop').click();
      document.documentElement.classList.add('editing');
      dialog.showModal();
      if (recordingInput || !mounted || key.some((item,i)=>item!==previous[i])) {
        if (mounted && !frame.contentWindow.studio.canReplace()) {
          frame.focus();
          frame.contentWindow.document.getElementById('backup').click();
          return;
        }
        mounted=false;
        const ready=new Promise(resolve=>{frame.onload=resolve;});
        frame.srcdoc=JSON.parse($('studioSource').textContent).replace('@@bank.json@@',()=>$('pianoBank').textContent);
        await ready;
        if (!dialog.open) return;
        await frame.contentWindow.studio.mount(structuredClone(input),async(row,originalGroup)=>{
          let id;
          if (row) {
            id=await motifSite.applyEditor(structuredClone(row),originalGroup);
            previous=sessionKey();
          }
          dismiss();
          return id;
        });
        mounted=true;
        previous=key;
      }
      frame.focus();
    } catch(e) {
      mounted=false;
      dismiss();
      message(e.message,true);
    } finally { building=false; }
  }
  $('openStudio').onclick=$('mfEdit').onclick=()=>launch();
  createAudioTool({
    onShow:()=>$('stop').click(),
    onEdit:(row,recording)=>launch({catalog:[row],id:row.id,recording})
  });
})();
