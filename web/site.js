// Standalone converter. All analysis events are in the original MIDI timebase and key.
window.modeSite = (() => {
  const zh = document.documentElement.lang === 'zh-CN';
  const text = (cn,en) => zh ? cn : en;
  document.querySelector('header p').textContent=text(
    '导入 MIDI 匹配主音与调式，试听并确认后，可将主音移到 C 并导出钢琴卷帘数组。',
    'Load a MIDI to identify its tonic and mode. Audition your choice, then transpose the tonic to C and export the piano roll.'
  );
  const host = $('tonalPanel'), jump = $('findMode'), canvas = $('roll');
  const notice = document.createElement('p');
  notice.id = 'keyLegend';
  notice.setAttribute('role','status');
  canvas.closest('.roll-view').after(notice);
  let file = null, choice = null, tracks = [], barStart;
  let start = 0, end = 0, shift = 0, highlight = {}, annotation = null;
  const decisions=new Map();
  let history=[];
  const pcOf = pitch => (pitch - shift + 12) % 12;
  const sitePanel = TonalityPanel.create(host, {
    lang:zh?'zh':'en',
    onSave(entry) { change(entry); },
    canUndo:()=>history.length>0,
    onUndo:()=>change(history.pop(),false),
    onApply(tonic) {
      if (!midi) return;
      $('root').value=String(tonic);
      update();
      $('root').focus({preventScroll:true});
    },
    onHighlight(state) {
      highlight = state;
      canvas.classList.toggle('pick-tonic',state.picking);
      legend();
      draw();
    },
    onPreview:preview,
    onLocate:locate
  });

  function getConfirmed() {
    const entry=file && sitePanel.confirmed();
    return entry?structuredClone(entry):null;
  }
  function change(entry,record=true) {
    if (record) {
      history.push(annotation);
      if (history.length>50) history.shift();
    }
    annotation=entry;
    decisions.set(file.catalogKey ?? file.sourceHash,{annotation,history});
    analyze();
  }
  function setConfirmed(label) {
    if (!file) return false;
    if (label===null) {
      if (annotation) change(null);
      return true;
    }
    const entry=TonalityPanel.normalize(structuredClone(label));
    const current=sitePanel.scope();
    if (entry.status!=='confirmed' || (entry.midiHash!=null && entry.midiHash!==file.sourceHash) ||
        (entry.scope!=null && !TonalityPanel.sameScope(current,entry.scope)))
      throw Error(text('标签与当前 MIDI 或范围不符。','Label does not match this MIDI or scope.'));
    // Reloading a library item must not replace a more recent manual review.
    if (annotation) return false;
    change({...entry,schema:TonalityPanel.schema,source:$('filename').textContent,
      midiHash:file.sourceHash,scope:current,stale:!!entry.stale});
    return true;
  }

  const scope = document.createElement('div');
  scope.className='keyScope';
  scope.innerHTML='<span></span><label><input type="number" min="1" step="1"></label>'+
    '<span>–</span><label><input type="number" min="1" step="1"></label>'+
    '<button type="button"></button><small></small>';
  const [from,to] = scope.querySelectorAll('input');
  const reset = scope.querySelector('button');
  scope.firstChild.textContent=text('分析小节','Bars');
  from.setAttribute('aria-label',text('起始小节','First bar'));
  to.setAttribute('aria-label',text('结束小节','Last bar'));
  reset.textContent=text('整段','All bars');
  (host.querySelector('.tm-extra') || host).append(scope);
  jump.onclick=()=>{
    sitePanel.open();
    host.scrollIntoView({block:'center'});
  };

  // Count bars by regions to support meter changes without allocating a row per bar.
  function meterMap(song) {
    const regions=[];
    let count=0;
    song.meters.forEach(({tick,numerator,denominator},i)=>{
      const limit=Math.min(song.endTick,song.meters[i+1]?.tick ?? song.endTick);
      const length=song.ppq*4*numerator/denominator;
      if (limit<=tick || !Number.isFinite(length) || length<=0) return;
      regions.push({first:count+1,tick,length});
      count+=Math.ceil((limit-tick)/length);
    });
    from.max=to.max=String(Math.max(1,count));
    from.value='1';
    to.value=to.max;
    return bar=>{
      if (bar>count) return song.endTick;
      const region=regions.findLast(r=>r.first<=bar);
      return region.tick+(bar-region.first)*region.length;
    };
  }
  function analyze() {
    start=barStart(Number(from.value));
    end=barStart(Number(to.value)+1);
    scope.querySelector('small').textContent=$('track').selectedOptions[0].textContent+
      text(' · 移调前的音高',' · Original pitches');
    // On simultaneous attacks, use the same pitch anchor as the editor and Python.
    // Keep the original track order in JSON so earlier saved scopes still match.
    const top=tracks.findIndex(t=>t.role==='top');
    const root=tracks.findIndex(t=>t.role==='root');
    const ordered=tracks.slice();
    if (root>=0 && top>root) [ordered[top],ordered[root]]=[ordered[root],ordered[top]];
    sitePanel.update({
      key:file, midiHash:file.sourceHash, tracks:ordered, scopeTracks:tracks.map(t=>t.name),
      ppq:file.ppq, start, end, source:$('filename').textContent
    },annotation);
    window.dispatchEvent(new CustomEvent('mbti-tonality',{detail:getConfirmed()}));
  }
  for (const input of [from,to]) input.onchange=()=>{
    input.value=String(Math.min(+input.max,Math.max(1,Math.round(+input.value))));
    if (+from.value>+to.value) (input===from?to:from).value=input.value;
    analyze();
  };
  reset.onclick=()=>{from.value='1';to.value=to.max;analyze();};

  function refresh() {
    host.hidden=jump.hidden=!midi;
    shift=shiftToC(Number($('root').value));
    if (!midi) {
      file=choice=null;
      annotation=null;
      tracks=[];
      highlight={};
      canvas.classList.remove('pick-tonic');
      notice.textContent='';
      return;
    }
    if (file!==midi) {
      file=midi;
      const previous=file.sourceHash && decisions.get(file.catalogKey ?? file.sourceHash);
      annotation=previous?.annotation??null;
      history=previous?.history??[];
      choice=null;
      barStart=meterMap(file);
    }
    if (choice!==$('track').value) {
      choice=$('track').value;
      const groups=choice==='all'?file.groups:[file.groups[Number(choice)]];
      tracks=groups.map(g=>({
        name:g.name+' · '+g.track+'/'+g.channel, role:g.name.trim().toLowerCase(),
        notes:g.notes.map(n=>[n.pitch,n.start,n.end,n.velocity]).sort((a,b)=>a[1]-b[1] || a[0]-b[0])
      }));
      analyze();
    }
    legend();
  }

  function legend() {
    const {tonic,picking}=highlight;
    if (picking) {
      notice.textContent=text('点卷帘中的音符选择原调主音。','Pick a note on the roll to set its original tonic.');
    } else if (tonic!=null) {
      const label=rootNames[tonic]+(shift?' → '+rootNames[(tonic+shift+12)%12]:'');
      notice.textContent=text('蓝色主音 · ','Tonic in blue · ')+label+
        (highlight.scale?text('　橙色为音阶外音',' · Outside scale in orange'):'');
    } else notice.textContent='';
  }
  function color(p,s,e) {
    if (!file || highlight.tonic==null) return;
    const unit=file.ppq/currentRoll.grid;
    if (s*unit>=end || e*unit<=start) return '#879889';
    const pc=pcOf(p);
    if (pc===highlight.tonic) return '#76ddff';
    if (highlight.scale && !highlight.scale.includes(pc)) return '#ffaf79';
  }
  canvas.addEventListener('click',event=>{
    if (!highlight.picking || !currentRoll) return;
    const {hi,left,first,length,gh,gw,rh}=canvas.rollBounds;
    const x=event.offsetX-left, y=event.offsetY;
    if (x<0 || x>=gw || y<0 || y>=gh) return;
    const pitch=hi-Math.floor(y/rh), at=first+x*length/gw;
    if (currentRoll.rows[pitch].some(([s,e])=>s<=at && at<e)) sitePanel.pick(pcOf(pitch));
  });

  function matching(pc) {
    const items=[];
    for (const track of tracks) for (const note of track.notes) {
      if (note[0]%12===pc && note[1]<end && note[2]>start) items.push(note);
    }
    return items;
  }
  function locate(pc) {
    if (!performanceData) return;
    const list=matching(pc).sort((a,b)=>a[1]-b[1]);
    if (!list.length) return;
    const hit=list.find(n=>n[1]>previewBeat*file.ppq+1) || list[0];
    const seek=$('seek');
    seek.value=String(performanceData.timeAt(Math.max(start,hit[1])));
    seek.dispatchEvent(new Event('input'));
    seek.dispatchEvent(new Event('change'));
    canvas.scrollIntoView({block:'nearest'});
  }
  async function preview(pc) {
    if (!file || !performanceData) return;
    const hit=matching(pc).sort((a,b)=>Math.abs(a[0]-64)-Math.abs(b[0]-64))[0];
    if (!hit) {
      notice.textContent=text('选段内没有这个音，可直接指定主音。','This pitch class is absent. You can still set it as tonic.');
      return;
    }
    const [pitch,on,off,velocity]=hit;
    const {timeAt}=performanceData;
    const duration=timeAt(Math.min(end,off))-timeAt(Math.max(start,on));
    try {
      // Audition at the piano roll's pitch, even though the analysis stays in the source key.
      await piano.preview(pitch+shift,velocity,Math.min(1.5,Math.max(.025,duration)));
    } catch {
      notice.textContent=text('无法试听，请检查音频权限。','Check your audio permissions to preview notes.');
    }
  }
  return {refresh,color,getConfirmed,setConfirmed};
})();
