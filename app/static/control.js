// app/static/control.js
(function(){
  const $ = (sel, root=document) => root.querySelector(sel);

  const statusEl = $('#status');
  const startBtn = $('#btnStart');
  const stopBtn  = $('#btnStop');
  const afterBtn = $('#btnAfter');
  const summBtn  = $('#btnSumm');
  const liveEl   = $('#liveText');
  const chromaEl = $('#chromaText');
  const deviceSelect = $('#deviceSelect');
  const sessionSelect = $('#sessionSelect');
  const reloadSessionsBtn = $('#btnReloadSessions');
  const dropzone = $('#dropzone');
  const pickBtn  = $('#btnPickFile');
  const fileInput = $('#fileInput');
  const uploadStatusEl = $('#uploadStatus');

  function setStatus(msg){ if(statusEl) statusEl.textContent = msg; }
  function setUploadStatus(msg){
    if(!uploadStatusEl) return;
    if(msg){ uploadStatusEl.hidden = false; uploadStatusEl.textContent = msg; }
    else { uploadStatusEl.hidden = true; uploadStatusEl.textContent = ''; }
  }
  function toggle(run){ if(startBtn && stopBtn){ startBtn.disabled = run; stopBtn.disabled = !run; } }

  // Last inn lydenheter
  async function loadAudioDevices(){
    if(!deviceSelect) return;
    try{
      const res = await fetch('/api/devices');
      if(!res.ok){
        throw new Error(`HTTP error! status: ${res.status}`);
      }
      const data = await res.json();
      if(data.status === 'ok' && data.devices && data.devices.length > 0){
        deviceSelect.innerHTML = '<option value="">Standard enhet (systemvalg)</option>';
        data.devices.forEach(device => {
          const option = document.createElement('option');
          option.value = device.id;
          option.textContent = device.name + (device.default ? ' (standard)' : '');
          if(device.default){
            option.selected = true;
          }
          deviceSelect.appendChild(option);
        });
      }else if(data.status === 'error'){
        deviceSelect.innerHTML = '<option value="">Feil: ' + (data.message || 'Ukjent feil') + '</option>';
      }else{
        deviceSelect.innerHTML = '<option value="">Ingen enheter funnet (status: ' + (data.status || 'ukjent') + ')</option>';
      }
    }catch(err){
      console.error('Feil ved lasting av enheter:', err);
      deviceSelect.innerHTML = '<option value="">Feil ved lasting: ' + err.message + '</option>';
    }
  }

  // Øktvalg
  async function loadSessions(){
    if(!sessionSelect) return;
    try{
      const res = await fetch('/api/sessions');
      const data = await res.json();
      sessionSelect.innerHTML = '';
      const sessions = (data && data.sessions) || [];
      if(!sessions.length){
        sessionSelect.innerHTML = '<option value="">Ingen økter ennå</option>';
        return;
      }
      sessions.forEach(s => {
        const option = document.createElement('option');
        option.value = s.id;
        const deler = [];
        if(s.audio_files && s.audio_files.length) deler.push('lyd');
        if(s.has_live) deler.push('live');
        if(s.has_final) deler.push('final');
        if(s.has_md) deler.push('referat');
        option.textContent = s.id + (deler.length ? ' – ' + deler.join(', ') : '');
        sessionSelect.appendChild(option);
      });
    }catch(err){
      console.error('Feil ved lasting av økter:', err);
      sessionSelect.innerHTML = '<option value="">Feil ved lasting: ' + err.message + '</option>';
    }
  }

  function selectedSession(){ return sessionSelect && sessionSelect.value ? sessionSelect.value : ''; }

  function updateDownloadLinks(){
    const sid = selectedSession();
    const qs = sid ? '?session=' + encodeURIComponent(sid) : '';
    const map = { dlLive: '/download/live', dlFinal: '/download/final', dlMd: '/download/md' };
    Object.entries(map).forEach(([id, url]) => {
      const el = document.getElementById(id);
      if(el) el.href = url + qs;
    });
  }

  if(deviceSelect) loadAudioDevices();
  if(sessionSelect){
    loadSessions();
    sessionSelect.addEventListener('change', updateDownloadLinks);
  }
  if(reloadSessionsBtn){
    reloadSessionsBtn.addEventListener('click', async () => {
      await loadSessions();
      updateDownloadLinks();
      setStatus('Øktlisten oppdatert');
    });
  }

  if(startBtn){
    startBtn.addEventListener('click', async () => {
      try{
        setStatus('Starter…');
        const deviceId = deviceSelect && deviceSelect.value ? parseInt(deviceSelect.value) : null;
        const formData = new FormData();
        if(deviceId !== null && !isNaN(deviceId)){
          formData.append('device', deviceId.toString());
        }
        const res = await fetch('/start', {
          method: 'POST',
          body: formData
        });
        const js = await res.json();
        if(js.status === 'started' || js.status === 'already_running'){
          toggle(true); setStatus('I gang');
        }else{ setStatus('Kunne ikke starte (' + (js.status||'ukjent') + ')'); }
      }catch(err){ setStatus('Feil ved start'); console.error(err); }
    });
  }

  if(stopBtn){
    stopBtn.addEventListener('click', async () => {
      try{
        setStatus('Stopper…');
        const res = await fetch('/stop', {method:'POST'});
        const js = await res.json();
        if(js.status === 'stopped'){
          toggle(false); setStatus('Stoppet');
          await loadSessions();
          updateDownloadLinks();
        }else{ setStatus('Ikke i gang (' + (js.status||'ukjent') + ')'); }
      }catch(err){ setStatus('Feil ved stopp'); console.error(err); }
    });
  }

  if(afterBtn){
    afterBtn.addEventListener('click', async () => {
      try{
        const sid = selectedSession();
        setStatus(sid ? `Starter transkribering av økt ${sid}…` : 'Starter transkribering av nyeste økt…');
        // Status kommer via WebSocket; vi venter ikke på svaret her
        const res = fetch(sid ? `/api/transcribe/${encodeURIComponent(sid)}` : '/after', {method:'POST'});
        res.then(r => r.json()).then(js => {
          if(js && js.status === 'busy'){ setStatus(js.message || 'Opptak kjører – stopp live-teksting først.'); }
          if(js && js.status === 'no_audio'){ setStatus(js.message || 'Ingen lydfiler i valgt økt.'); }
        }).catch(() => {});
      }catch(err){ setStatus('Feil ved transkribering'); console.error(err); }
    });
  }

  if(summBtn){
    summBtn.addEventListener('click', async () => {
      try{
        setStatus('Lager møtereferat …');
        const formData = new FormData();
        const sid = selectedSession();
        if(sid) formData.append('session', sid);
        const res = await fetch('/summarize', {method:'POST', body: formData});
        const js = await res.json();
        if(js.status === 'ok'){
          setStatus('Referat klart. Starter nedlasting...');
          window.location.href = '/download/md' + (sid ? '?session=' + encodeURIComponent(sid) : '');
        }else{
          setStatus('Kunne ikke lage referat: ' + (js.message || js.status || 'Ukjent feil'));
        }
      }catch(err){ setStatus('Feil ved referat'); console.error(err); }
    });
  }

  // Opplastning av lydfil
  async function uploadFile(file){
    if(!file) return;
    setUploadStatus(`Laster opp ${file.name} …`);
    try{
      const formData = new FormData();
      formData.append('file', file);
      const res = await fetch('/api/upload', {method:'POST', body: formData});
      const js = await res.json().catch(() => ({}));
      if(!res.ok || js.status !== 'ok'){
        throw new Error(js.detail || js.message || `HTTP ${res.status}`);
      }
      setUploadStatus(`Opplastet: ${js.filename} (${Math.round(js.duration_seconds)} s). Økt: ${js.session}`);
      setStatus('Opplastning fullført');
      await loadSessions();
      updateDownloadLinks();
    }catch(err){
      console.error('Feil ved opplastning:', err);
      setUploadStatus('Feil ved opplastning: ' + err.message);
    }
  }

  if(dropzone && fileInput){
    pickBtn && pickBtn.addEventListener('click', () => fileInput.click());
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

  // WebSocket for live segmenter og status
  if(liveEl || chromaEl || statusEl){
    connectWS();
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
          setStatus(msg.text); // Oppdaterer status-vinduet
          // Oppdater øktlisten når en økt blir ferdig transkribert
          if(/Ferdig|referat/i.test(msg.text)){
            loadSessions();
          }
        }
      }catch(e){ /* ignore */ }
    };
    ws.onclose = () => setTimeout(connectWS, 1500);
  }
})();
