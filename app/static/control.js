// app/static/control.js
(function(){
  const $ = (sel, root=document) => root.querySelector(sel);

  const statusEl = $('#status');
  const historyEl = $('#statusHistory');
  const startBtn = $('#btnStart');
  const stopBtn  = $('#btnStop');
  const afterBtn = $('#btnAfter');
  const summBtn  = $('#btnSumm');
  const liveEl   = $('#liveText');
  const chromaEl = $('#chromaText');
  const deviceSelect = $('#deviceSelect');
  const sessionList = $('#sessionList');
  const reloadSessionsBtn = $('#btnReloadSessions');
  const recState = $('#recState');
  const dropzone = $('#dropzone');
  const pickBtn  = $('#btnPickFile');
  const fileInput = $('#fileInput');
  const uploadStatusEl = $('#uploadStatus');
  const selectedInfo = $('#selectedInfo');
  const estimateEl = $('#estimate');
  const progressWrap = $('#progressWrap');
  const progressBar = $('#progressBar');
  const progressText = $('#progressText');

  // ---- Tilstand ----
  let sessions = [];          // cache fra /api/sessions
  let selectedSessionId = null;
  let busy = false;           // transkribering/oppsummering pågår
  let recording = false;
  const statusLog = [];

  function setStatus(msg){
    if(!msg) return;
    if(statusEl) statusEl.textContent = msg;
    statusLog.unshift(msg);
    if(statusLog.length > 5) statusLog.pop();
    if(historyEl){
      historyEl.innerHTML = '';
      statusLog.slice(1).forEach(m => {
        const li = document.createElement('li');
        li.textContent = m;
        historyEl.appendChild(li);
      });
    }
  }

  function setUploadStatus(msg){
    if(!uploadStatusEl) return;
    if(msg){ uploadStatusEl.hidden = false; uploadStatusEl.textContent = msg; }
    else { uploadStatusEl.hidden = true; uploadStatusEl.textContent = ''; }
  }

  function setRecording(run){
    recording = run;
    if(startBtn && stopBtn){ startBtn.disabled = run; stopBtn.disabled = !run; }
    if(recState){
      recState.className = 'state ' + (run ? 'state-live' : 'state-idle');
      recState.innerHTML = '<span class="dot" aria-hidden="true"></span>' + (run ? 'Opptak pågår' : 'Ikke opptak');
    }
    updateProcessingUI();
  }

  function setBusy(run){
    busy = run;
    updateProcessingUI();
  }

  function showProgress(percent, text){
    if(!progressWrap) return;
    progressWrap.hidden = false;
    if(percent === null){
      progressBar.className = 'progress-bar indeterminate';
      progressBar.style.width = '30%';
    }else{
      progressBar.className = 'progress-bar';
      progressBar.style.width = Math.max(2, Math.min(100, percent)) + '%';
    }
    if(progressText) progressText.textContent = text || '';
  }

  function hideProgress(){
    if(progressWrap) progressWrap.hidden = true;
  }

  function fmtDuration(sec){
    if(sec == null) return '';
    const m = Math.floor(sec / 60), s = Math.round(sec % 60);
    return m ? `${m} min ${s} s` : `${s} s`;
  }

  function fmtDate(iso){
    if(!iso) return '';
    try{
      const d = new Date(iso);
      return d.toLocaleString('nb-NO', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });
    }catch(e){ return iso; }
  }

  function selectedSession(){
    return sessions.find(s => s.id === selectedSessionId) || null;
  }

  function updateProcessingUI(){
    const s = selectedSession();
    const disabled = busy || !s;
    if(afterBtn) afterBtn.disabled = disabled;
    if(summBtn) summBtn.disabled = disabled || !s || !s.audio_files || !s.audio_files.length;

    if(selectedInfo){
      selectedInfo.textContent = s
        ? `Valgt økt: ${s.id}`
        : 'Ingen økt valgt. Velg en økt over, eller last opp en lydfil.';
    }
    if(estimateEl){
      if(s && s.duration_seconds){
        const dur = s.duration_seconds;
        const estMin = Math.max(1, Math.ceil(dur / 60 * 3));
        estimateEl.textContent = `Lyden er ca. ${fmtDuration(dur)}. Transkribering kan ta omtrent ${estMin} minutter.`;
      }else{
        estimateEl.textContent = '';
      }
    }
    const qs = selectedSessionId ? '?session=' + encodeURIComponent(selectedSessionId) : '';
    const map = { dlLive: '/download/live', dlFinal: '/download/final', dlMd: '/download/md' };
    Object.entries(map).forEach(([id, url]) => {
      const el = document.getElementById(id);
      if(el) el.href = url + qs;
    });
  }

  // ---- Lydenheter ----
  async function loadAudioDevices(){
    if(!deviceSelect) return;
    try{
      const res = await fetch('/api/devices');
      if(!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();
      if(data.status === 'ok' && data.devices && data.devices.length){
        deviceSelect.innerHTML = '<option value="">Standard enhet (systemvalg)</option>';
        data.devices.forEach(device => {
          const option = document.createElement('option');
          option.value = device.id;
          option.textContent = device.name + (device.default ? ' (systemstandard)' : '');
          deviceSelect.appendChild(option);
        });
        // Systemvalget forblir alltid forhåndsvalgt med mindre brukeren velger annet
        deviceSelect.value = '';
      }else if(data.status === 'error'){
        deviceSelect.innerHTML = '<option value="">Feil: ' + (data.message || 'Ukjent feil') + '</option>';
      }else{
        deviceSelect.innerHTML = '<option value="">Ingen enheter funnet</option>';
      }
    }catch(err){
      console.error('Feil ved lasting av enheter:', err);
      deviceSelect.innerHTML = '<option value="">Feil ved lasting: ' + err.message + '</option>';
    }
  }

  // ---- Økter ----
  function badge(label, cls){
    const span = document.createElement('span');
    span.className = 'badge ' + cls;
    span.textContent = label;
    return span;
  }

  async function loadSessions(){
    if(!sessionList) return;
    try{
      const res = await fetch('/api/sessions');
      const data = await res.json();
      sessions = (data && data.sessions) || [];
      renderSessions();
    }catch(err){
      console.error('Feil ved lasting av økter:', err);
      sessionList.innerHTML = '<p class="hint">Feil ved lasting: ' + err.message + '</p>';
    }
  }

  function renderSessions(){
    sessionList.innerHTML = '';
    if(!sessions.length){
      const p = document.createElement('p');
      p.className = 'hint';
      p.textContent = 'Ingen økter ennå. Start et opptak, eller last opp en lydfil – den blir lagret som en ny økt her.';
      sessionList.appendChild(p);
      updateProcessingUI();
      return;
    }
    sessions.forEach(s => {
      const card = document.createElement('div');
      card.className = 'session-card' + (s.id === selectedSessionId ? ' selected' : '');
      card.setAttribute('role', 'option');
      card.setAttribute('aria-selected', s.id === selectedSessionId ? 'true' : 'false');
      card.tabIndex = 0;

      const title = document.createElement('div');
      title.className = 'session-title';
      title.textContent = fmtDate(s.created) + (s.duration_seconds ? ' · ' + fmtDuration(s.duration_seconds) : '');
      card.appendChild(title);

      const idLine = document.createElement('div');
      idLine.className = 'session-id';
      idLine.textContent = s.id;
      card.appendChild(idLine);

      const badges = document.createElement('div');
      badges.className = 'badges';
      if(s.audio_files && s.audio_files.length) badges.appendChild(badge('lyd', 'b-lyd'));
      if(s.has_live) badges.appendChild(badge('live', 'b-live'));
      if(s.has_final) badges.appendChild(badge('final', 'b-final'));
      if(s.has_md) badges.appendChild(badge('referat', 'b-md'));
      card.appendChild(badges);

      // Sletteknapp nederst til høyre
      const delBtn = document.createElement('button');
      delBtn.type = 'button';
      delBtn.className = 'btn-delete';
      delBtn.title = 'Slett denne økten (opptak og transkripsjon)';
      delBtn.setAttribute('aria-label', 'Slett økt ' + s.id);
      delBtn.textContent = '🗑';
      delBtn.addEventListener('click', async (e) => {
        e.stopPropagation();
        if(!confirm(`Slette økt ${s.id}? Både opptak og transkripsjon fjernes permanent.`)) return;
        try{
          const res = await fetch(`/api/session/${encodeURIComponent(s.id)}/delete`, { method: 'POST' });
          const js = await res.json().catch(() => ({}));
          if(!res.ok || js.status !== 'ok'){
            throw new Error(js.detail || `HTTP ${res.status}`);
          }
          if(selectedSessionId === s.id) selectedSessionId = null;
          setStatus('Økt ' + s.id + ' slettet.');
          await loadSessions();
        }catch(err){
          console.error('Feil ved sletting:', err);
          setStatus('Kunne ikke slette økt: ' + err.message);
        }
      });
      card.appendChild(delBtn);

      const choose = () => {
        selectedSessionId = (selectedSessionId === s.id) ? null : s.id;
        renderSessions();
        updateProcessingUI();
      };
      card.addEventListener('click', choose);
      card.addEventListener('keydown', (e) => {
        if(e.key === 'Enter' || e.key === ' '){ e.preventDefault(); choose(); }
      });
      sessionList.appendChild(card);
    });
    updateProcessingUI();
  }

  if(deviceSelect) loadAudioDevices();
  loadSessions();
  if(reloadSessionsBtn){
    reloadSessionsBtn.addEventListener('click', async () => {
      await loadSessions();
      setStatus('Øktlisten oppdatert');
    });
  }

  // ---- Språk via AJAX ----
  document.querySelectorAll('input[name="lang"]').forEach(radio => {
    radio.addEventListener('change', async () => {
      try{
        const params = new URLSearchParams();
        params.append('lang', radio.value);
        const res = await fetch('/api/language', { method: 'POST', body: params });
        const js = await res.json();
        if(js.status === 'ok'){
          const label = document.querySelector(`label[for="${radio.id}"]`);
          setStatus('Språk lagret: ' + (label ? label.textContent : radio.value));
        }else{
          setStatus('Kunne ikke lagre språk.');
        }
      }catch(err){
        console.error('Feil ved lagring av språk:', err);
        setStatus('Feil ved lagring av språk');
      }
    });
  });

  // ---- Start/stopp ----
  if(startBtn){
    startBtn.addEventListener('click', async () => {
      try{
        setStatus('Starter …');
        const params = new URLSearchParams();
        const deviceId = deviceSelect && deviceSelect.value ? parseInt(deviceSelect.value) : null;
        if(deviceId !== null && !isNaN(deviceId)) params.append('device', deviceId.toString());
        const res = await fetch('/start', { method: 'POST', body: params });
        const js = await res.json();
        if(js.status === 'started' || js.status === 'already_running'){
          setRecording(true); setStatus('Opptak i gang');
        }else{
          setStatus('Kunne ikke starte (' + (js.status || js.detail || 'ukjent') + ')');
        }
      }catch(err){ setStatus('Feil ved start'); console.error(err); }
    });
  }

  if(stopBtn){
    stopBtn.addEventListener('click', async () => {
      try{
        setStatus('Stopper …');
        const res = await fetch('/stop', { method: 'POST' });
        const js = await res.json();
        if(js.status === 'stopped'){
          setRecording(false); setStatus('Opptak stoppet');
          await loadSessions();
        }else{
          setStatus('Ikke i gang (' + (js.status || 'ukjent') + ')');
        }
      }catch(err){ setStatus('Feil ved stopp'); console.error(err); }
    });
  }

  // ---- Transkribering ----
  if(afterBtn){
    afterBtn.addEventListener('click', async () => {
      const sid = selectedSessionId;
      if(!sid) return;
      setBusy(true);
      showProgress(null, 'Starter transkribering …');
      setStatus(`Transkriberer økt ${sid} …`);
      try{
        const res = await fetch(`/api/transcribe/${encodeURIComponent(sid)}`, { method: 'POST' });
        const js = await res.json();
        if(js.status === 'ok'){
          showProgress(100, 'Ferdig');
          setStatus('Transkribering fullført.');
          await loadSessions();
        }else if(js.status === 'busy'){
          setStatus(js.message || 'Opptak kjører – stopp live-teksting først.');
        }else{
          setStatus(js.message || 'Transkribering feilet (' + (js.status || 'ukjent') + ').');
        }
      }catch(err){
        console.error(err);
        setStatus('Feil ved transkribering');
      }finally{
        setBusy(false);
        setTimeout(hideProgress, 1500);
      }
    });
  }

  // ---- Møtereferat ----
  if(summBtn){
    summBtn.addEventListener('click', async () => {
      const sid = selectedSessionId;
      if(!sid) return;
      setBusy(true);
      showProgress(null, 'Lager møtereferat med Ollama …');
      setStatus('Lager møtereferat …');
      try{
        const formData = new FormData();
        formData.append('session', sid);
        const res = await fetch('/summarize', { method: 'POST', body: formData });
        const js = await res.json();
        if(js.status === 'ok'){
          showProgress(100, 'Referat klart');
          setStatus('Referat klart.');
          await loadSessions();
        }else{
          setStatus('Kunne ikke lage referat: ' + (js.message || js.status || 'Ukjent feil'));
        }
      }catch(err){
        console.error(err);
        setStatus('Feil ved referat');
      }finally{
        setBusy(false);
        setTimeout(hideProgress, 1500);
      }
    });
  }

  // ---- Opplastning ----
  async function uploadFile(file){
    if(!file) return;
    setUploadStatus(`Laster opp ${file.name} …`);
    try{
      const formData = new FormData();
      formData.append('file', file);
      const res = await fetch('/api/upload', { method: 'POST', body: formData });
      const js = await res.json().catch(() => ({}));
      if(!res.ok || js.status !== 'ok'){
        throw new Error(js.detail || js.message || `HTTP ${res.status}`);
      }
      setUploadStatus(`Opplastet: ${js.filename} (${Math.round(js.duration_seconds)} s).`);
      setStatus('Opplastning fullført – velger økt …');
      await loadSessions();
      selectedSessionId = js.session;
      renderSessions();
      updateProcessingUI();
    }catch(err){
      console.error('Feil ved opplastning:', err);
      setUploadStatus('Feil ved opplastning: ' + err.message);
    }
  }

  if(dropzone && fileInput){
    if(pickBtn) pickBtn.addEventListener('click', () => fileInput.click());
    fileInput.addEventListener('change', () => {
      if(fileInput.files && fileInput.files[0]) uploadFile(fileInput.files[0]);
      fileInput.value = '';
    });
    ['dragenter','dragover'].forEach(ev => dropzone.addEventListener(ev, (e) => {
      e.preventDefault();
      dropzone.classList.add('dragover');
    }));
    ['dragleave','drop'].forEach(ev => dropzone.addEventListener(ev, (e) => {
      e.preventDefault();
      dropzone.classList.remove('dragover');
    }));
    dropzone.addEventListener('drop', (e) => {
      const file = e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files[0];
      if(file) uploadFile(file);
    });
  }

  // ---- WebSocket ----
  if(liveEl || chromaEl || statusEl){
    connectWS();
  }

  function parseProgress(msg){
    // «Behandler bit 3 av 12 …»
    const m = msg.match(/bit\s+(\d+)\s+av\s+(\d+)/i);
    if(m){
      const cur = parseInt(m[1], 10), tot = parseInt(m[2], 10);
      showProgress(Math.round(cur / tot * 100), `Bit ${cur} av ${tot}`);
      return true;
    }
    if(/starter transkribering|behandler/i.test(msg)){
      showProgress(null, msg);
      return true;
    }
    if(/^ferdig/i.test(msg)){
      showProgress(100, 'Ferdig');
      return true;
    }
    return false;
  }

  function connectWS(){
    const proto = location.protocol === 'https:' ? 'wss' : 'ws';
    const ws = new WebSocket(`${proto}://${location.host}/ws`);
    ws.onmessage = (ev) => {
      try{
        const msg = JSON.parse(ev.data);

        if(msg.type === 'segments'){
          const text = msg.items.map(it => it.text).filter(Boolean).join(' ').trim();
          if(!text) return;
          if(liveEl){
            const div = document.createElement('div');
            div.textContent = text;
            liveEl.appendChild(div);
            const box = liveEl.parentElement; if(box) box.scrollTop = box.scrollHeight;
          }
          if(chromaEl){ chromaEl.textContent = text; }
        }

        if(msg.type === 'status'){
          setStatus(msg.text);
          if(!busy) parseProgress(msg.text);
          if(/ferdig|referat/i.test(msg.text)) loadSessions();
        }
      }catch(e){ /* ignore */ }
    };
    ws.onclose = () => setTimeout(connectWS, 1500);
  }

  updateProcessingUI();
})();
