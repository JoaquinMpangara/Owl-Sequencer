const el = id => document.getElementById(id);
const jobs = [];
let directory, choosingDirectory = false, active, downloadURL, acknowledge;
const supported = /\.(aif|aiff|aifc|wav|flac|mp3|aac|ogg|opus|m4a|mp4)$/i;
const units = new Intl.NumberFormat('de-DE',{maximumFractionDigits:2});
function size(n) {
  const scale = n >= 1e9 ? [1e9,'GB'] : n >= 1e6 ? [1e6,'MB'] : [1e3,'kB'];
  return units.format(n / scale[0]) + ' ' + scale[1];
}
function mark(job, state, message) {
  job.state = state; job.row.dataset.state = state; job.row.lastChild.textContent = message;
}
function update() {
  const count = jobs.length, done = jobs.filter(j=>j.state==='ok').length;
  el('queue').hidden = !count;
  el('totals').textContent = count + (count===1?' Datei':' Dateien') + ' · ' + size(jobs.reduce((sum,j)=>sum+j.file.size,0)) + ' · ' + done + ' fertig';
  el('name').textContent = count ? 'Weitere Dateien hinzufügen' : 'Dateien auswählen';
  el('start').disabled = !!active || choosingDirectory || (folderMode() && !directory) || !jobs.some(j=>['queued','error','stopped'].includes(j.state));
  el('file').disabled = el('clear').disabled = !!active;
  document.querySelectorAll('[name=format], [name=saving]').forEach(r=>r.disabled=!!active || choosingDirectory);
  el('folder').disabled = !!active || choosingDirectory;
  el('cancel').hidden = !active;
}
function add(files) {
  if (active) return;
  let rejected = 0;
  for (const file of files) {
    if (!supported.test(file.name)) { rejected++; continue; }
    const row = document.createElement('li'), info = document.createElement('div'), label = document.createElement('strong'), detail = document.createElement('small');
    label.textContent = file.name; detail.textContent = size(file.size);
    info.append(label,detail); row.append(info,document.createElement('em')); el('rows').append(row);
    const job = {file,row}; jobs.push(job); mark(job,'queued','Wartet');
  }
  el('status').textContent = rejected ? 'Übersprungene Dateien mit unbekanntem Format: ' + rejected : '';
  update();
}
el('file').onchange = e=>{add(e.target.files);e.target.value='';};
const drop = el('drop');
for (const event of ['dragenter','dragover']) drop.addEventListener(event,e=>{ e.preventDefault();drop.classList.add('over'); });
drop.ondragleave = ()=>drop.classList.remove('over');
drop.ondrop = e=>{e.preventDefault();drop.classList.remove('over');add(e.dataTransfer.files);};
el('clear').onclick = ()=>{jobs.length=0;el('rows').replaceChildren();el('status').textContent='';update();};
const canChooseDirectory = typeof window.showDirectoryPicker === 'function';
function folderMode() {
  return el('form').elements.saving.value === 'folder';
}
function renderSaving(errorMessage = '') {
  const folder = folderMode();
  el('folder').hidden = !folder || !canChooseDirectory;
  el('folder').textContent = directory ? 'Ordner ändern' : 'Ordner auswählen';
  el('own-tab').hidden = !folder || window.top === window.self || (canChooseDirectory && !errorMessage);
  let hint = 'Es gilt dein eingestellter Downloadordner, meist „Downloads“.';
  if (folder) {
    hint = directory ? 'Gewählter Zielordner: ' + directory.name : 'Wähle „Downloads“ oder einen anderen Ordner auf deinem Rechner.';
    if (!canChooseDirectory) hint = 'Für die Ordnerwahl Owl in einem eigenen Chrome- oder Edge-Fenster öffnen. Hier kannst du Einzeldownload wählen.';
  }
  el('where').textContent = errorMessage || hint;
  update();
}
el('saving').onchange = () => renderSaving();
el('folder').onclick = async () => {
  choosingDirectory = true;
  update();
  let message = '';
  try {
    directory = await window.showDirectoryPicker({id:'owl-output', mode:'readwrite', startIn:directory || 'downloads'});
  } catch (error) {
    if (error.name !== 'AbortError') {
      message = 'Ordnerzugriff fehlgeschlagen. Öffne Owl in einem eigenen Chrome- oder Edge-Fenster oder wähle Einzeldownload.';
      if (directory) message += ' Weiterhin gewählt: ' + directory.name;
    }
  } finally {
    choosingDirectory = false;
    renderSaving(message);
  }
};
renderSaving();

async function uniqueTarget(dir, base, ext) {
  for (let i=0;;i++) {
    const name = base + (i ? ' (' + (i+1) + ')' : '') + '.' + ext;
    try { await dir.getFileHandle(name); }
    catch (e) {
      if(e.name==='TypeMismatchError') continue;
      if(e.name!=='NotFoundError') throw e;
      return {name, handle:await dir.getFileHandle(name,{create:true})};
    }
  }
}

async function saveToFolder(destination,file,base,format,signal) {
  const save = async ()=>{
    signal.throwIfAborted();
    const out = await uniqueTarget(destination,base,format);
    try {
      const writable = await out.handle.createWritable();
      await file.stream().pipeTo(writable,{signal});
    } catch(e) { await destination.removeEntry(out.name).catch(()=>{});throw e; }
    return out.name;
  };
  return navigator.locks ? navigator.locks.request('owl-save-'+base+'.'+format,{signal},save) : save();
}
function manualSave(file,name,signal) {
  signal.throwIfAborted();
  const link=el('download');
  downloadURL=URL.createObjectURL(file);link.href=downloadURL;link.download=name;
  link.onclick=()=>{el('next').disabled=false;};
  el('outputName').textContent=name;
  el('next').disabled=true;el('result').hidden=false;
  el('status').textContent='Datei herunterladen. Nach Abschluss „Gespeichert · weiter“ wählen.';
  return new Promise((resolve,reject)=>{
    const abort=()=>reject(signal.reason);
    signal.addEventListener('abort',abort,{once:true});
    acknowledge=()=>{signal.removeEventListener('abort',abort);resolve();};
  }).finally(()=>{
    acknowledge=null;el('result').hidden=true;link.removeAttribute('href');
    URL.revokeObjectURL(downloadURL);downloadURL=null;
  });
}
el('next').onclick=()=>acknowledge?.();
function transcode(run, job, format, tmp) {
  const signal=run.controller.signal; signal.throwIfAborted();
  if (!run.worker) run.worker=new Worker('convert-worker.js');
  const w=run.worker;
  return new Promise((resolve,reject)=>{
    function detach(){signal.removeEventListener('abort',abort);w.onmessage=null;w.onerror=null;}
    function fail(e){detach();w.terminate();run.worker=null;reject(e);}
    function abort(){fail(signal.reason);}
    signal.addEventListener('abort',abort,{once:true});
    w.onerror=()=>fail(new Error('Der Audiocodec konnte nicht gestartet werden.'));
    w.onmessage=({data})=>{
      if(data.type==='ready'){detach();resolve(data.file);}
      else if(data.type==='error')fail(new Error(data.message));
      else if(data.type==='progress'){el('progress').value=data.value;}
      else if(data.type==='phase')mark(job,'active',data.text);
    };
    w.postMessage({file:job.file,format,tmp});
  });
}
async function removeScratch(dir,name) {
  for(let i=0;i<5;i++){
    try { await dir.removeEntry(name);return; }
    catch(e){if(e.name==='NotFoundError')return;if(i===4)throw e;await new Promise(r=>setTimeout(r,150));}
  }
}
async function scratchDirectory() {
  const root=await navigator.storage.getDirectory();
  return root.getDirectoryHandle('owl-batches',{create:true});
}
// A closed tab may leave one working file behind. A live tab owns its file lock.
async function pruneAbandoned(dir) {
  if(!navigator.locks)return;
  for await (const name of dir.keys()) {
    if(!/^job-[a-f0-9-]+$/.test(name))continue;
    await navigator.locks.request(name,{ifAvailable:true},async lock=>{
      if(lock)await removeScratch(dir,name);
    });
  }
}
async function processJob(run,job,format,dir) {
  const tmp='job-'+crypto.randomUUID(), signal=run.controller.signal;
  const work=async ()=>{
    let completed=false;
    try {
      const output=await transcode(run,job,format,tmp);
      signal.throwIfAborted();mark(job,'active','Wird gespeichert …');
      const base=job.file.name.replace(/\.[^.]+$/,'')+(format==='wav'?' - 48kHz 16bit':' - 48kHz AAC');
      let name=base+'.'+format;
      if(run.destination) name=await saveToFolder(run.destination,output,base,format,signal);
      else await manualSave(output,name,signal);
      completed=true;mark(job,'ok','Gespeichert · '+name);
    } finally {
      try { await removeScratch(dir,tmp); } catch(e) {
        if(completed) mark(job,'ok','Gespeichert · Arbeitsdatei wird beim nächsten Start bereinigt');
        else throw e;
      }
    }
  };
  return navigator.locks?navigator.locks.request(tmp,{signal},work):work();
}
el('cancel').onclick=()=>active?.controller.abort(new DOMException('Abgebrochen','AbortError'));
el('form').onsubmit=async e=>{
  e.preventDefault();if(active || choosingDirectory || (folderMode() && !directory))return;
  if(!navigator.storage?.getDirectory||!globalThis.DecompressionStream){
    el('status').textContent='Dieser Browser unterstützt den benötigten Dateispeicher nicht. Bitte Owl in einem aktuellen Browserfenster öffnen.';return;
  }
  const format=new FormData(el('form')).get('format');
  const run={controller:new AbortController(),worker:null,destination:folderMode() ? directory : null};active=run;update();
  const pending=jobs.filter(j=>j.state!=='ok');
  el('progress').hidden=false;
  try {
    const dir=await scratchDirectory();await pruneAbandoned(dir);
    for(const [i,job] of pending.entries()){
      if(run.controller.signal.aborted)break;
      el('progress').removeAttribute('value');
      el('status').textContent='Datei '+(i+1)+' von '+pending.length+' · '+job.file.name;
      mark(job,'active','Wird vorbereitet …');
      try { await processJob(run,job,format,dir); }
      catch(error){
        if(run.controller.signal.aborted)mark(job,'stopped','Angehalten');
        else mark(job,'error',error.name==='QuotaExceededError'?'Nicht genügend Speicherplatz.':error.message);
      }
      update();
    }
    const errors=pending.filter(j=>j.state==='error').length;
    el('status').textContent=run.controller.signal.aborted?'Stapel angehalten. Offene Dateien können erneut gestartet werden.':errors?'Stapel beendet. Fehlgeschlagene Dateien: '+errors+'.':'Stapel abgeschlossen.';
  } catch(error){el('status').textContent='Der lokale Arbeitsspeicher auf dem Datenträger ist nicht verfügbar: '+error.message;}
  finally {run.worker?.terminate();active=null;el('progress').hidden=true;update();}
};
