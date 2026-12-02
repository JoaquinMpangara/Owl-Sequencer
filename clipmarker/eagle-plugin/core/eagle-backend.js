/* Falcon Clips, Eagle side: file store, clip rendering with ffmpeg, export, DaVinci handoff.
 *
 * Runs inside Eagle plugin pages (Node integration on). The clip buffer lives in
 *   ~/Library/Application Support/Falcon Plugin/clips.json
 * which the Falcon server reads and writes too, so both see the same clips.
 * Rendered clip files are cached in .../Falcon Plugin/clip-cache/<clip id>/<export name>.<ext>.
 */
(function (root) {
  "use strict";
  const fs = require("fs");
  const path = require("path");
  const os = require("os");
  const cp = require("child_process");
  const http = require("http");
  const CM = root.ClipMarker;

  const DIR = path.join(os.homedir(), "Library", "Application Support", "Falcon Plugin");
  const FILE = path.join(DIR, "clips.json");
  const CACHE = path.join(DIR, "clip-cache");
  const CONFIG = path.join(DIR, "config.json");
  const DEFAULT_EXPORT = path.join(os.homedir(), "Music", "Falcon Clips");
  const FALCON = "http://localhost:8765";

  const read = () => {
    try { return CM.normalize(JSON.parse(fs.readFileSync(FILE, "utf8"))); } catch (e) { return CM.empty(); }
  };
  const write = (s) => {
    fs.mkdirSync(DIR, { recursive: true });
    const tmp = FILE + "." + process.pid + ".tmp";
    fs.writeFileSync(tmp, JSON.stringify(s, null, 1));
    fs.renameSync(tmp, FILE);
  };

  /* ---------- store ---------- */
  const subs = new Set();
  let watching = false, lastRev = -1;
  const notify = (s) => { lastRev = s.rev; subs.forEach((cb) => cb(s)); };
  const store = {
    async load() { return read(); },
    async update(fn) {
      const s = read();
      fn(s);
      s.rev = (s.rev || 0) + 1;
      write(s);
      notify(s);
      return s;
    },
    subscribe(cb) {
      subs.add(cb);
      if (!watching) {
        watching = true;
        fs.watchFile(FILE, { interval: 600 }, () => { const s = read(); if (s.rev !== lastRev) notify(s); });
      }
      return () => subs.delete(cb);
    },
  };

  /* ---------- ffmpeg ---------- */
  let ffmpegPath = null;
  async function ffmpeg() {
    if (ffmpegPath) return ffmpegPath;
    try {
      const m = root.eagle && eagle.extraModule && eagle.extraModule.ffmpeg;
      if (m) {
        const ok = typeof m.isInstalled === "function" ? await m.isInstalled() : m.isInstalled;
        if (ok) {
          const p = typeof m.getPaths === "function" ? await m.getPaths() : m.paths;
          if (p && p.ffmpeg && fs.existsSync(p.ffmpeg)) return (ffmpegPath = p.ffmpeg);
        }
      }
    } catch (e) { /* fall back to a system ffmpeg */ }
    for (const p of ["/opt/homebrew/bin/ffmpeg", "/usr/local/bin/ffmpeg", "/usr/bin/ffmpeg"]) {
      if (fs.existsSync(p)) return (ffmpegPath = p);
    }
    throw new Error("ffmpeg fehlt. In Eagle unter Plugins das FFmpeg-Modul installieren.");
  }

  /* Audio stays audio (mp3 stays mp3, everything else becomes 24-bit WAV).
     Video stays video with its sound: mov in, mov out (PCM sound), other video becomes mp4. */
  const outExt = (q) => {
    const e = String(q.ext || "").toLowerCase();
    if (CM.isVideo(e)) return e === "mov" ? "mov" : "mp4";
    return e === "mp3" ? "mp3" : "wav";
  };
  /* Keep the source's quality: same PCM depth for WAV/MOV sound, ProRes stays ProRes. */
  const codecArgs = (q, codecs) => {
    const [vcodec, acodec] = codecs || ["", ""];
    const pcm = /^pcm_/.test(acodec) ? acodec : "pcm_s24le";
    const x = outExt(q);
    if (x === "mp3") return ["-map", "0:a:0", "-c:a", "libmp3lame", "-b:a", "320k"];
    if (x === "wav") return ["-map", "0:a:0", "-c:a", pcm];
    const video = vcodec === "prores" ? ["-c:v", "prores_ks", "-profile:v", "3"]
      : ["-c:v", "libx264", "-crf", "16", "-preset", "veryfast", "-pix_fmt", "yuv420p"];
    return ["-map", "0:v:0", "-map", "0:a:0?", ...video,
      ...(x === "mov" ? ["-c:a", pcm] : ["-c:a", "aac", "-b:a", "320k", "-movflags", "+faststart"])];
  };
  const probeBin = (bin) => { const p = path.join(path.dirname(bin), "ffprobe"); return fs.existsSync(p) ? p : "ffprobe"; };
  function probeCodecs(bin, src) {
    try {
      const r = cp.spawnSync(probeBin(bin), ["-v", "error", "-show_entries", "stream=codec_type,codec_name", "-of", "json", src], { timeout: 30000 });
      const st = JSON.parse(String(r.stdout || "{}")).streams || [];
      const first = (t) => (st.find((s) => s.codec_type === t) || {}).codec_name || "";
      return [first("video"), first("audio")];
    } catch (e) { return ["", ""]; }
  }
  const sig = (state, clip) => {
    const q = state.quellen[clip.quelle] || {};
    return JSON.stringify([q.pfad, clip.in.toFixed(4), clip.out.toFixed(4), CM.exportName(state, clip)]);
  };
  const cachedPath = (state, clip) => path.join(CACHE, clip.id, CM.exportName(state, clip) + "." + outExt(state.quellen[clip.quelle] || {}));

  function renderArgs(state, clip, out, bin) {
    const q = state.quellen[clip.quelle];
    return ["-v", "error", "-y", "-ss", clip.in.toFixed(4), "-i", q.pfad, "-t", (clip.out - clip.in).toFixed(4),
      "-map_metadata", "-1", ...codecArgs(q, probeCodecs(bin, q.pfad)), out];
  }
  function fresh(state, clip) {
    const out = cachedPath(state, clip);
    try { return fs.existsSync(out) && fs.readFileSync(path.join(CACHE, clip.id, ".sig"), "utf8") === sig(state, clip) ? out : null; }
    catch (e) { return null; }
  }
  function prepDir(state, clip) {
    const q = state.quellen[clip.quelle];
    if (!q || !q.pfad || !fs.existsSync(q.pfad)) throw new Error(`Quelldatei von „${clip.name}“ nicht gefunden.`);
    const dir = path.join(CACHE, clip.id);
    fs.rmSync(dir, { recursive: true, force: true });
    fs.mkdirSync(dir, { recursive: true });
    return cachedPath(state, clip);
  }
  /* Render one clip (async). */
  async function render(state, clip) {
    const done = fresh(state, clip);
    if (done) return done;
    const bin = await ffmpeg();
    const out = prepDir(state, clip);
    await new Promise((resolve, reject) => {
      const p = cp.spawn(bin, renderArgs(state, clip, out, bin));
      let err = "";
      p.stderr.on("data", (d) => { err += d; });
      p.on("error", reject);
      p.on("close", (code) => (code === 0 ? resolve() : reject(new Error(`ffmpeg: ${err.trim().split("\n").pop() || code}`))));
    });
    fs.writeFileSync(path.join(CACHE, clip.id, ".sig"), sig(state, clip));
    return out;
  }
  /* Render synchronously; a native drag has to start inside the dragstart event. */
  function renderSync(state, clip) {
    const done = fresh(state, clip);
    if (done) return done;
    if (!ffmpegPath) throw new Error("ffmpeg noch nicht bereit");
    const out = prepDir(state, clip);
    const r = cp.spawnSync(ffmpegPath, renderArgs(state, clip, out, ffmpegPath), { timeout: 60000 });
    if (r.status !== 0) throw new Error("ffmpeg: " + String(r.stderr || "").trim().split("\n").pop());
    fs.writeFileSync(path.join(CACHE, clip.id, ".sig"), sig(state, clip));
    return out;
  }
  const clipsFor = (ids, state) => ids.map((id) => state.clips.find((c) => c.id === id)).filter(Boolean);
  const renderAll = async (ids, state) => {
    const out = [];
    for (const c of clipsFor(ids, state)) out.push(await render(state, c));
    return out;
  };

  /* Keep the cache warm so dragging is instant; drop cache folders of removed clips. */
  let prepTimer = null, prepping = false;
  function prepare(state) {
    clearTimeout(prepTimer);
    prepTimer = setTimeout(async () => {
      if (prepping) return prepare(state);
      prepping = true;
      try {
        const keep = new Set(state.clips.map((c) => c.id));
        if (fs.existsSync(CACHE)) for (const d of fs.readdirSync(CACHE)) if (!keep.has(d) && !d.startsWith(".") && !d.startsWith("_")) fs.rmSync(path.join(CACHE, d), { recursive: true, force: true });
        for (const c of state.clips) { try { await render(state, c); } catch (e) { /* shown when used */ } }
      } finally { prepping = false; }
    }, 400);
  }

  function uniqueTarget(dir, file) {
    const ext = path.extname(file), stem = file.slice(0, -ext.length);
    let p = path.join(dir, file), n = 2;
    while (fs.existsSync(p)) p = path.join(dir, `${stem} (${n++})${ext}`);
    return p;
  }

  async function exportClips(ids, state) {
    const dir = state.exportOrdner || DEFAULT_EXPORT;
    fs.mkdirSync(dir, { recursive: true });
    const files = await renderAll(ids, state);
    const done = [];
    for (const f of files) { const t = uniqueTarget(dir, path.basename(f)); fs.copyFileSync(f, t); done.push(path.basename(t)); }
    log(`Export: ${done.length} Dateien nach ${dir}: ${done.join(" | ")}`);
    try { if (root.eagle && eagle.shell && eagle.shell.openPath) eagle.shell.openPath(dir); } catch (e) { /* optional */ }
    return { message: `${done.length} Einzelclips exportiert nach ${dir}`, folder: dir, files: done };
  }

  /* Put files on the macOS pasteboard as file URLs, all of them (Eagle's own copy keeps only one
     for apps that read the modern format). */
  function copyFilesMac(files) {
    const script = `ObjC.import('AppKit');
function run(argv) {
  const pb = $.NSPasteboard.generalPasteboard; pb.clearContents;
  const items = $.NSMutableArray.array;
  argv.forEach((p) => {
    const it = $.NSPasteboardItem.alloc.init;
    it.setStringForType($.NSURL.fileURLWithPath(p).absoluteString, 'public.file-url');
    items.addObject(it);
  });
  pb.writeObjects(items);
  // macOS fetches item data lazily; read everything back before exiting, or items get lost
  for (let k = 0; k < 30; k++) {
    let ok = 0;
    const got = pb.pasteboardItems;
    for (let i = 0; i < got.count; i++) if (got.objectAtIndex(i).stringForType('public.file-url').js) ok++;
    if (ok === argv.length) return ok;
    delay(0.1);
  }
  return pb.pasteboardItems.count;
}`;
    const r = cp.spawnSync("/usr/bin/osascript", ["-l", "JavaScript", "-e", script, ...files], { timeout: 15000 });
    if (r.status !== 0) throw new Error("Zwischenablage: " + String(r.stderr || "").trim());
    return parseInt(String(r.stdout).trim(), 10) || 0;
  }

  function post(url, body) {
    return new Promise((resolve, reject) => {
      const data = Buffer.from(JSON.stringify(body || {}));
      const req = http.request(url, { method: "POST", headers: { "Content-Type": "application/json", "Content-Length": data.length }, timeout: 310000 }, (res) => {
        let txt = ""; res.on("data", (d) => { txt += d; });
        res.on("end", () => { try { resolve(JSON.parse(txt)); } catch (e) { reject(e); } });
      });
      req.on("error", reject);
      req.on("timeout", () => req.destroy(new Error("timeout")));
      req.end(data);
    });
  }

  /* Write a plain job into Falcon's Resolve queue and, if the Falcon server runs, import right away. */
  async function toResolve(ids, state) {
    const files = await renderAll(ids, state);
    let queue;
    try { queue = JSON.parse(fs.readFileSync(CONFIG, "utf8")).queue; } catch (e) { /* no Falcon yet */ }
    if (!queue) throw new Error("Falcon-Auftragsordner unbekannt. Den Falcon-Server einmal starten, oder die Clips in Resolve ziehen.");
    fs.mkdirSync(queue, { recursive: true });
    const job = { bin: "Falcon Clips", created: Date.now() / 1000, library: "Falcon Clips",
      files: files.map((f, i) => ({ id: ids[i], name: path.basename(f), path: f })) };
    fs.writeFileSync(path.join(queue, Date.now() + ".json"), JSON.stringify(job));
    try {
      const r = await post(FALCON + "/api/resolve/run", {});
      if (r && r.ok) return `${files.length} Clips in DaVinci, Bin „Falcon Clips“.`;
      return `${files.length} Clips warten. Resolve meldet: ${(r && r.log || "").split("\n").pop() || "keine Antwort"}.\nIn Resolve: Workspace › Scripts › Falcon Import.`;
    } catch (e) {
      return `${files.length} Clips warten. In Resolve: Workspace › Scripts › Falcon Import.`;
    }
  }

  function dragClips(ids, state, e) {
    e.preventDefault();
    try {
      const files = clipsFor(ids, state).map((c) => renderSync(state, c));
      if (files.length) eagle.drag.startDrag(files);
    } catch (err) {
      root.dispatchEvent(new CustomEvent("falcon-clips-error", { detail: err.message }));
    }
  }

  async function copyClips(ids, state) {
    const files = await renderAll(ids, state);
    const n = copyFilesMac(files);
    log(`Kopiert: ${n} Dateien`);
    return `${n} Dateien in der Zwischenablage. Im Finder oder im Resolve Media Pool mit ⌘V einfügen.`;
  }

  async function pickFolder() {
    const r = await eagle.dialog.showOpenDialog({ title: "Export-Ordner", properties: ["openDirectory", "createDirectory"] });
    return r && !r.canceled && r.filePaths && r.filePaths[0] ? r.filePaths[0] : null;
  }

  /* ---------- waveform peaks and sound-only copy (same cache layout as the Falcon server) ---------- */
  const BUCKETS = 1600;
  const key = (p) => {
    const st = fs.statSync(p);
    return require("crypto").createHash("sha1").update(`${p}|${st.size}|${BigInt(Math.round(st.mtimeMs * 1e6))}`).digest("hex").slice(0, 16);
  };
  const run = (bin, args, binary) => new Promise((resolve, reject) => {
    const p = cp.spawn(bin, args);
    const out = [], err = [];
    p.stdout.on("data", (d) => out.push(d));
    p.stderr.on("data", (d) => err.push(d));
    p.on("error", reject);
    p.on("close", (code) => code === 0 ? resolve(binary ? Buffer.concat(out) : Buffer.concat(out).toString())
      : reject(new Error(Buffer.concat(err).toString().trim().split("\n").pop() || "ffmpeg " + code)));
  });
  async function duration(p) {
    const bin = await ffmpeg();
    const probe = path.join(path.dirname(bin), "ffprobe");
    try {
      const j = JSON.parse(await run(fs.existsSync(probe) ? probe : "ffprobe", ["-v", "error", "-select_streams", "a:0",
        "-show_entries", "stream=duration:format=duration", "-of", "json", p]));
      for (const v of [...(j.streams || []).map((s) => s.duration), (j.format || {}).duration]) if (+v > 0) return +v;
    } catch (e) { /* fall through */ }
    return 0;
  }
  async function peaks(p) {
    const cache = path.join(CACHE, "_peaks", key(p) + ".json");
    try { return JSON.parse(fs.readFileSync(cache, "utf8")); } catch (e) { /* not cached */ }
    const dur = await duration(p);
    const rate = dur ? Math.floor(Math.min(8000, Math.max(200, (BUCKETS * 8) / dur))) : 4000;
    let buf;
    try {
      buf = await run(await ffmpeg(), ["-v", "error", "-i", p, "-map", "0:a:0", "-vn", "-ac", "1", "-ar", String(rate), "-f", "f32le", "-"], true);
    } catch (e) { throw new Error("Keine lesbare Tonspur: " + e.message); }
    const a = new Float32Array(buf.buffer, buf.byteOffset, Math.floor(buf.length / 4));
    const n = a.length;
    if (!n) throw new Error("Die Datei hat keine Tonspur.");
    const b = Math.min(BUCKETS, n), out = [];
    for (let i = 0; i < b; i++) {
      let lo = Infinity, hi = -Infinity;
      const from = Math.floor(i * n / b), to = Math.max(from + 1, Math.floor((i + 1) * n / b));
      for (let j = from; j < to; j++) { if (a[j] < lo) lo = a[j]; if (a[j] > hi) hi = a[j]; }
      out.push(+lo.toFixed(3), +hi.toFixed(3));
    }
    const res = { duration: dur || n / rate, peaks: out };
    fs.mkdirSync(path.dirname(cache), { recursive: true });
    fs.writeFileSync(cache, JSON.stringify(res));
    return res;
  }
  const infoCache = new Map();
  async function info(p) {
    if (infoCache.has(p)) return infoCache.get(p);
    const bin = await ffmpeg();
    const j = JSON.parse(await run(probeBin(bin), ["-v", "error", "-show_entries",
      "stream=codec_type,codec_name,sample_rate,channels,bits_per_sample,bits_per_raw_sample,sample_fmt,width,height,bit_rate:format=duration,bit_rate",
      "-of", "json", p]));
    infoCache.set(p, j);
    return j;
  }

  async function proxy(p) {
    const out = path.join(CACHE, "_proxy", key(p) + ".m4a");
    if (fs.existsSync(out)) return out;
    fs.mkdirSync(path.dirname(out), { recursive: true });
    const tmp = out.replace(/\.m4a$/, ".tmp.m4a");
    await run(await ffmpeg(), ["-v", "error", "-y", "-i", p, "-map", "0:a:0", "-vn", "-c:a", "aac", "-b:a", "192k", tmp]);
    fs.renameSync(tmp, out);
    return out;
  }

  const fileUrl = (p) => "file://" + p.split("/").map(encodeURIComponent).join("/");

  const actions = {
    mediaUrl: (q) => fileUrl(q.pfad),
    fallbackUrl: async (q) => fileUrl(await proxy(q.pfad)),
    info: (q) => info(q.pfad),
    peaks: (q) => peaks(q.pfad),
    revealExport: (state) => { const d = state.exportOrdner || DEFAULT_EXPORT; fs.mkdirSync(d, { recursive: true }); eagle.shell.openPath(d); },
    exportFolder: (state) => state.exportOrdner || DEFAULT_EXPORT,
    openSource: async (q) => {
      try { await eagle.item.open(q.id); } catch (e) {
        try { await eagle.item.select([q.id]); } catch (e2) { /* item in another library */ }
      }
    },
    exportClips, toResolve, dragClips, copyClips, pickFolder, prepare,
  };

  /* Everything that matters goes into Eagle's own log (~/Library/Logs/Eagle/log.log),
     so a run inside Eagle can be checked from outside. */
  const page = (location.pathname.split("/").pop() || "").replace(".html", "");
  const log = (msg, bad) => {
    try {
      const l = root.eagle && eagle.log;
      if (l) (bad ? l.error : l.info)(`[falcon-clips ${page}] ${msg}`);
    } catch (e) { /* no log */ }
  };
  root.addEventListener("error", (e) => log(`Fehler: ${e.message} @ ${(e.filename || "").split("/").pop()}:${e.lineno}`, true));
  root.addEventListener("unhandledrejection", (e) => log(`Fehler: ${e.reason && (e.reason.stack || e.reason.message) || e.reason}`, true));
  const update0 = store.update;
  store.update = async (fn) => {
    const before = read().clips.length;
    try {
      const s = await update0(fn);
      log(`gespeichert rev ${s.rev}, Clips ${before} -> ${s.clips.length}`);
      return s;
    } catch (e) { log("Speichern fehlgeschlagen: " + e.message, true); throw e; }
  };
  const peaks0 = peaks;
  const peaksLogged = async (p) => {
    try { const r = await peaks0(p); log(`Wellenform ok, ${r.duration.toFixed(2)} s: ${path.basename(p)}`); return r; }
    catch (e) { log(`Wellenform fehlgeschlagen: ${e.message}: ${path.basename(p)}`, true); throw e; }
  };

  ffmpeg().catch(() => {});
  actions.peaks = (q) => peaksLogged(q.pfad);
  root.FalconEagle = { store, actions, fileUrl, peaks: peaksLogged, proxy, info, log, copyFilesMac, FILE, CACHE };
})(window);
