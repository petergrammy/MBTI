// One dialog for the converter and standalone editor. The local application
// serves these same HTML files. Never post a recording to a third-party host.
function createAudioTool({onEdit, onShow}) {
  const zh=document.documentElement.lang==='zh-CN';
  const tr=(cn,en)=>zh?cn:en;
  const base=new URL(document.baseURI);
  const local=base.protocol==='http:' && base.hostname==='127.0.0.1';
  const button=document.getElementById('audioTool');
  const panel=document.createElement('dialog');
  panel.id='recordingPanel';
  panel.setAttribute('aria-labelledby','recordingTitle');
  const studio=!!document.getElementById('viewport');
  const route='midi-'+(studio?'editor':'to-c')+'.'+document.documentElement.lang+'.html';
  const heading=tr('音频转 MIDI','Audio to MIDI');
  const stage={
    scan:tr('检测节拍，比较重复乐句…','Detecting downbeats and comparing phrases…'),
    models:tr('加载本机模型…','Loading local models…'),
    candidate:tr('分离声部，检测低音和起音…','Separating parts and measuring bass and attacks…'),
    alternative:tr('比较第二个候选片段…','Evaluating the second candidate…'),
    lead:tr('用立体声和泛音证据跟踪主旋律…','Tracking the lead using stereo and harmonic evidence…')
  };
  const errors={
    setup:tr('请检查本机音频依赖和模型。','Check the local audio packages and models.'),
    window:tr('请检查起止秒数和速度。网页最多分析 30 秒的四小节。','Check the times and tempo. A four-bar window can span up to 30 seconds here.'),
    duration:tr('选段超出录音末尾，请提前起点。','The excerpt ends past the recording. Choose an earlier start.'),
    decode:tr('音频无法解码。请选择单声道或立体声 MP3、WAV 或 FLAC。','Choose a decodable mono or stereo MP3, WAV or FLAC.'),
    size:tr('文件太大或为空。长录音请使用 Python API。','Empty or oversized file. Use the Python API for long recordings.'),
    busy:tr('本机正在处理另一段录音，请稍后重试。','The local engine is processing a recording. Try again shortly.'),
    no_segment:tr('没有找到完整的四小节。可以指定起点和速度再试。','No full phrase found. Try a fixed start and tempo.'),
    analysis:tr('分析未完成，请检查录音和模型。','Analysis failed. Check the recording and models.'),
    server:tr('未连接本机音频服务。请启动后重试。','Start the local audio service and retry.')
  };
  panel.innerHTML=`
    <div class="au-head">
      <div><div class="au-caption">MBTI　/　${tr('本机转录','LOCAL TRANSCRIPTION')}</div>
        <h2 id="recordingTitle">${heading}</h2></div>
      <button id="auClose" aria-label="${tr('关闭','Close')}">×</button>
    </div>
    <div id="auSetup" hidden>
      <p>${tr('录音由本机 Python 处理。请先启动音频服务，再打开带转录功能的本机网页。','Audio runs in Python on this computer. Start the service, then open the local app.')}</p>
      <code>python -m mbti.audio serve --lang ${zh?'zh-CN':'en'} --open</code>
      <details><summary>${tr('首次安装','First-time setup')}</summary>
        <p>${tr('在 MBTI 仓库根目录安装音频依赖。模型只需下载一次。已有冻结权重可用 --model-dir 指定目录。','Install the optional packages from the repository. Download weights once, or point --model-dir to an existing frozen directory.')}</p>
        <code>python -m pip install ".[audio]"<br>python -m mbti.audio models</code>
      </details>
      <a class="au-primary" id="auLocal" href="http://127.0.0.1:18765/${route}#audio" target="_blank" rel="noopener">
        ${tr('打开本机音频版','Open local audio app')} ↗</a>
    </div>
    <div id="auDesk" hidden>
      <p class="au-muted">${tr('冻结算法 · 每次提取四小节。录音仅在本机处理，结果需复听。','Frozen algorithm · Four bars per pass. Audio stays on this computer. Review the result by ear.')}</p>
      <div class="au-line">
        <button id="auPick">${tr('选择录音','Choose recording')}</button>
        <input id="auFile" type="file" accept=".wav,.mp3,.flac,audio/mpeg,audio/wav,audio/flac" hidden>
        <span id="auName">MP3 / WAV / FLAC</span>
      </div>
      <audio id="auPlayer" controls preload="metadata" hidden></audio>
      <div class="au-switch">
        <button id="auAuto" aria-pressed="true">${tr('自动选段','Automatic')}</button>
        <button id="auFixed" aria-pressed="false">${tr('指定四小节','Fixed window')}</button>
      </div>
      <p id="auExplain" class="au-muted"></p>
      <div id="auFields" hidden>
        <div class="au-grid">
          <label>${tr('起点（秒）','Start (s)')}<input id="auStart" type="number" min="0" value="0" step="any"></label>
          <label>${tr('终点（秒）','End (s)')}<input id="auEnd" type="number" min="0" value="8" step="any"></label>
          <label>BPM<input id="auBpm" type="number" value="120" min="0" step="any"></label>
        </div>
        <div class="au-line"><button id="auHere">${tr('从播放位置开始','Use playhead')}</button>
        <button id="auListen">${tr('试听选段','Preview excerpt')}</button></div>
      </div>
      <div class="au-line">
        <button id="auRun" class="au-primary" disabled>${tr('提取动机','Extract motif')}</button>
        <span id="auStatus" role="status"></span>
      </div>
      <progress id="auProgress" hidden></progress>
      <div id="auResult" hidden>
        <div class="au-line"><strong id="auTime"></strong><button id="auReplay">${tr('试听原段','Play excerpt')}</button></div>
        <div id="auFacts"></div>
        <p class="au-muted" id="auReview"></p>
        <div class="au-line">
          <button id="auEdit" class="au-primary">${tr('同步校订','Review in editor')}</button>
          <button id="auBoth">${tr('分轨 MIDI','Parts MIDI')}</button>
          <button id="auTop">${tr('仅旋律 MIDI','Top MIDI')}</button>
          <button id="auJson">${tr('保存候选 JSON','Candidate JSON')}</button>
        </div>
      </div>
      <div id="auCandidates" hidden>
        <div class="au-caption">${tr('候选片段 · 点击试听和调整','CANDIDATES · SELECT TO PREVIEW OR ADJUST')}</div>
        <div id="auList"></div>
      </div>
    </div>`;
  document.body.append(panel);
  const el=id=>panel.querySelector('#au'+id);
  const player=el('Player');
  let file=null, previewEnd=null, result=null, fixed=false, running=false, online=false;
  let objectURL, lastWindow=null, checking=0;

  function status(text,error=false) {
    el('Status').textContent=text;
    el('Status').classList.toggle('au-error',error);
  }
  function controls() {
    el('Run').disabled=!file || !online || running;
    for (const id of ['Auto','Fixed','Pick','Start','Bpm','End','Here','Listen','File'])
      el(id).disabled=running;
    el('Progress').hidden=!running;
    el('Here').disabled=el('Listen').disabled=running || !file;
    for (const b of el('List').children) b.disabled=running;
  }
  // Do not let downloads for the old analysis follow a changed selection.
  function reflectWindow() {
    const window=fixed ? chosen() : result;
    const matches=(start,end)=>window && Math.abs(start-window.start)<1e-6 && Math.abs(end-window.end)<1e-6;
    for (const b of el('List').children)
      b.setAttribute('aria-pressed',String(!!matches(Number(b.dataset.start),Number(b.dataset.end))));
    if (!result) return;
    const same=fixed ? matches(result.start,result.end) : result.audio.selection==='automatic';
    el('Result').hidden=!same;
    status(same ? tr('已提取 · 待复听','Extracted · Review needed') :
      tr('选段已变更，请重新提取。','Selection changed. Extract again to update the notes.'));
  }
  function mode(isFixed) {
    fixed=isFixed;
    reflectWindow();
    el('Auto').setAttribute('aria-pressed',String(!fixed));
    el('Fixed').setAttribute('aria-pressed',String(fixed));
    el('Fields').hidden=!fixed;
    el('Explain').textContent=fixed?
      tr('填写起点和速度，或直接改终点反算速度。','Set a start and tempo, or edit the end to infer tempo.'):
      tr('先找重复乐句，再分离声部复核前两个候选。','Find repeated phrases, then compare the first two using separated parts.');
  }
  function preview(start,end) {
    if (!Number.isFinite(start) || !Number.isFinite(end) || start<0 || end<=start)
      return status(errors.window,true);
    if (Number.isFinite(player.duration) && end>player.duration+.05) return status(errors.duration,true);
    previewEnd=end;
    player.currentTime=start;
    player.play().catch(()=>status(errors.decode,true));
  }
  player.ontimeupdate=()=>{
    if (previewEnd!==null && player.currentTime>=previewEnd) {
      player.pause();
      previewEnd=null;
    }
  };
  function setWindow(part) {
    lastWindow=part;
    for (const [id,value] of [['Start',part.start],['End',part.end],['Bpm',part.bpm]])
      el(id).value=Number(value.toFixed(6));
    reflectWindow();
  }
  function editWindow(endChanged=false) {
    lastWindow=null;
    const start=el('Start').valueAsNumber, duration=el('End').valueAsNumber-start;
    if (endChanged) {
      const bpm=960/duration;
      el('Bpm').value=duration>0?Number(bpm.toFixed(6)):'';
    } else {
      const end=start+960/el('Bpm').valueAsNumber;
      el('End').value=Number.isFinite(end)?Number(end.toFixed(6)):'';
    }
    reflectWindow();
  }
  function chosen() {
    if (lastWindow) return lastWindow;
    const start=el('Start').valueAsNumber,bpm=el('Bpm').valueAsNumber;
    return {start,bpm,end:start+960/bpm};
  }
  const times=row=>row.start.toFixed(3)+' – '+row.end.toFixed(3)+' s';
  function choices(parts) {
    el('List').replaceChildren();
    el('Candidates').hidden=!parts.length;
    for (const part of parts) {
      const b=document.createElement('button');
      const score=part.rank==null?'':tr(' · 复评 ',' · Rank ')+part.rank.toFixed(3);
      const repeat=part.similarity<0?'':tr(' · 相似度 ',' · Similarity ')+part.similarity.toFixed(2);
      b.textContent=times(part)+' · '+Number(part.bpm.toFixed(2))+' BPM'+score+repeat;
      b.dataset.start=part.start;
      b.dataset.end=part.end;
      b.onclick=()=>{mode(true); setWindow(part); preview(part.start,part.end);};
      el('List').append(b);
    }
  }
  function show(row) {
    const data=row.audio;
    result={...row,title:file.name.replace(/\.[^.]+$/,'') || file.name};
    if (data.selection==='automatic') {
      choices(data.candidates);
      setWindow(row);
    }
    const detector={
      short:tr('短起音','Short attacks'), sustained:tr('延音跟踪','Sustain tracking'),
      silent:tr('无可用谱峰','No usable peaks')
    };
    const root={
      bass:tr('分离贝斯','Isolated bass'), 'lower voice':tr('伴奏低声部','Lower voice'),
      empty:tr('未检测到低音','No bass detected')
    };
    el('Result').hidden=false;
    el('Time').textContent=times(row)+' · '+Number(row.bpm.toFixed(3))+' BPM';
    el('Facts').textContent='Top '+row.top.length+' · Root '+row.root.length+'　/　'+
      detector[data.detector]+' · '+root[data.root_source];
    el('Review').textContent=row.top.length?
      tr('自动初稿，可带原曲进入校订室。','Unreviewed estimate. Open with the recording to check the notes.'):
      tr('没有可靠的 Top 起音。保留空轨，可换段或手动校订。','No reliable Top attacks. Try another window or edit the empty part.');
    el('Top').disabled=el('Both').disabled=!row.top.length;
    reflectWindow();
  }
  function receive(data) {
    if (data.result) return show(data.result);
    if (data.error) {
      status((errors[data.error]||errors.analysis)+(data.detail?' '+data.detail:''),true);
      if (data.error==='no_segment') mode(true);
      if (data.error==='setup') el('Setup').hidden=false;
    } else if (stage[data.stage]) status(stage[data.stage]);
  }
  async function run() {
    if (!online || running || !file) return;
    const endpoint=new URL('/api/audio',base);
    if (fixed) {
      const {start,bpm,end}=chosen();
      if (![start,bpm,end].every(Number.isFinite) || start<0 || bpm<=0 || end<=start || end-start>30)
        return status(errors.window,true);
      if (Number.isFinite(player.duration) && end>player.duration+.05) return status(errors.duration,true);
      endpoint.search=new URLSearchParams({start,end,bpm});
    }
    player.pause();
    result=null;
    el('Result').hidden=true;
    running=true;
    controls();
    status(tr('本机读取录音…','Reading local recording…'));
    try {
      const response=await fetch(endpoint,{method:'POST',mode:'same-origin',redirect:'error',
        headers:{'X-MBTI-Request':'transcribe','Content-Type':'application/octet-stream'},body:file});
      if (!response.ok) return receive(await response.json());
      const stream=response.body.pipeThrough(new TextDecoderStream()).getReader();
      let buffer='';
      for (;;) {
        const {value,done}=await stream.read();
        if (done) break;
        const lines=(buffer+value).split('\n');
        buffer=lines.pop();
        for (const line of lines) if (line) receive(JSON.parse(line));
      }
      if (!result && !el('Status').classList.contains('au-error')) status(errors.server,true);
    } catch { status(errors.server,true); }
    finally { running=false; controls(); }
  }
  function save(suffix,bytes,type) {
    const a=document.createElement('a');
    a.href=URL.createObjectURL(new Blob([bytes],{type}));
    a.download=result.title+suffix;
    a.click();
    setTimeout(()=>URL.revokeObjectURL(a.href),30000);
  }
  el('Top').onclick=()=>save('.top.mid',MotifMidi.encode(result,true),'audio/midi');
  el('Both').onclick=()=>save('.parts.mid',MotifMidi.encode(result),'audio/midi');
  el('Json').onclick=()=>save('.candidate.json',JSON.stringify(result,null,2),'application/json');
  el('Edit').onclick=()=>{panel.close(); onEdit(result,file);};
  el('Run').onclick=run;
  el('Auto').onclick=()=>mode(false);
  el('Fixed').onclick=()=>mode(true);
  el('Start').oninput=el('Bpm').oninput=()=>editWindow();
  el('End').oninput=()=>editWindow(true);
  el('Here').onclick=()=>{el('Start').value=player.currentTime; editWindow();};
  el('Listen').onclick=()=>{const part=chosen(); preview(part.start,part.end);};
  el('Replay').onclick=()=>preview(result.start,result.end);
  el('Pick').onclick=()=>el('File').click();
  el('File').onchange=()=>{
    const next=el('File').files[0];
    el('File').value='';
    if (!next || running) return;
    if (!next.size || next.size>128*1024*1024) return status(errors.size,true);
    file=next;
    player.pause();
    if (objectURL) URL.revokeObjectURL(objectURL);
    objectURL=URL.createObjectURL(file);
    player.src=objectURL;
    player.hidden=false;
    previewEnd=null;
    el('Name').textContent=file.name;
    result=null;
    el('Result').hidden=true;
    choices([]);
    setWindow({start:0,end:8,bpm:120});
    mode(false);
    status('');
    controls();
  };
  el('Close').onclick=()=>panel.close();
  panel.onclose=()=>player.pause();
  panel.onkeydown=e=>e.stopPropagation();
  async function open() {
    onShow();
    el('Setup').hidden=local;
    el('Desk').hidden=!local;
    panel.showModal();
    if (!local || running) return;
    const ticket=++checking;
    online=false;
    controls();
    try {
      const response=await fetch(new URL('/api/audio',base),{mode:'same-origin',redirect:'error'});
      const data=await response.json();
      if (ticket!==checking) return;
      online=!!data.ready;
      if (!online) receive(data);
      else if (!result) status('');
    } catch { status(errors.server,true); el('Setup').hidden=false; }
    controls();
  }
  button.onclick=open;
  mode(false);
  if (local && location.hash==='#audio' && window===window.top) open();
}
