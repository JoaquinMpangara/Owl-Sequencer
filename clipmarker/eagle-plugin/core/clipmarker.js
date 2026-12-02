/* Falcon Clips: shared core for the Eagle plugin and the Falcon web UI.
 *
 * Plain browser script, no Node and no build step. It defines window.ClipMarker with
 *   - the state model of the clip buffer (sources, clips, CI colours)
 *   - mountMarker(): waveform with in/out marking for one audio file
 *   - mountBuffer(): the clip buffer (Zwischenspeicher) with export and DaVinci handoff
 *   - httpStore(): store backed by the Falcon server (/api/clips)
 * The Eagle side brings its own store and actions (eagle-backend.js).
 *
 * A store is { load(): Promise<state>, update(fn): Promise<state>, subscribe(cb): unsubscribe }.
 * update(fn) reads the newest state, lets fn change it in place and saves it.
 */
(function (root) {
  "use strict";
  const CM = {};
  CM.AUDIO = ["wav", "mp3", "aif", "aiff", "flac", "m4a", "ogg", "aac"];
  CM.CI = ["#F5C518", "#E5484D"]; // Falcon CI: gelb, rot

  /* ---------- state ---------- */
  CM.empty = () => ({ version: 1, rev: 0, farben: CM.CI.slice(), exportOrdner: "", quellen: {}, clips: [] });
  CM.normalize = (s) => {
    const e = CM.empty();
    s = s && typeof s === "object" ? s : {};
    return {
      version: 1,
      rev: Number(s.rev) || 0,
      farben: Array.isArray(s.farben) && s.farben.length ? s.farben.slice(0, 8) : e.farben,
      exportOrdner: typeof s.exportOrdner === "string" ? s.exportOrdner : "",
      quellen: s.quellen && typeof s.quellen === "object" ? s.quellen : {},
      clips: Array.isArray(s.clips) ? s.clips.filter((c) => c && c.id && c.quelle && c.out > c.in) : [],
    };
  };
  CM.uid = () => Date.now().toString(36) + Math.random().toString(36).slice(2, 8);
  CM.VIDEO = ["mp4", "mov", "m4v", "webm", "mkv"];
  CM.isAudio = (ext) => CM.AUDIO.includes(String(ext || "").toLowerCase());
  CM.isVideo = (ext) => CM.VIDEO.includes(String(ext || "").toLowerCase());
  CM.canClip = (ext) => CM.isAudio(ext) || CM.isVideo(ext);

  /* Register a source file. Colours alternate gelb, rot, gelb … in the order sources arrive. */
  CM.addSource = (state, q) => {
    const old = state.quellen[q.id];
    if (old) {
      Object.assign(old, { titel: q.titel || old.titel, ext: q.ext || old.ext,
        pfad: q.pfad || old.pfad, bibliothek: q.bibliothek || old.bibliothek });
      return old;
    }
    const used = Object.values(state.quellen).map((x) => x.farbe);
    const last = used.length ? used[used.length - 1] : -1;
    const src = { id: q.id, titel: q.titel || "Ohne Titel", ext: q.ext || "", pfad: q.pfad || "",
      bibliothek: q.bibliothek || "", farbe: (last + 1) % state.farben.length, seit: Date.now() };
    state.quellen[q.id] = src;
    return src;
  };
  CM.nextNumber = (state, qid) =>
    state.clips.filter((c) => c.quelle === qid).reduce((m, c) => Math.max(m, c.nr || 0), 0) + 1;
  CM.addClip = (state, qid, a, b) => {
    const nr = CM.nextNumber(state, qid);
    const clip = { id: CM.uid(), quelle: qid, nr, name: "Clip " + nr,
      in: Math.max(0, Math.min(a, b)), out: Math.max(a, b), seit: Date.now() };
    state.clips.push(clip);
    return clip;
  };
  CM.clipsOf = (state, qid) => state.clips.filter((c) => c.quelle === qid).sort((x, y) => x.in - y.in);
  CM.color = (state, qid) => {
    const q = state.quellen[qid];
    const f = state.farben;
    return f[((q ? q.farbe : 0) % f.length + f.length) % f.length] || CM.CI[0];
  };
  /* Export name: "Clip 1 - <Titel der Quelle>", safe for file names. */
  CM.exportName = (state, clip) => {
    const q = state.quellen[clip.quelle] || {};
    return (clip.name + " - " + (q.titel || "Quelle"))
      .replace(/[\/:\\\u0000-\u001f]/g, "-").replace(/\s+/g, " ").trim().slice(0, 150);
  };
  /* readable text on a colour: dark ink on light colours, white on dark ones */
  CM.ink = (hex) => {
    const m = /^#?([0-9a-f]{6})$/i.exec(String(hex || "")); if (!m) return "#111";
    const v = parseInt(m[1], 16), r = v >> 16 & 255, g = v >> 8 & 255, b = v & 255;
    return (0.299 * r + 0.587 * g + 0.114 * b) > 150 ? "#111" : "#fff";
  };
  CM.fmt = (t) => {
    t = Math.max(0, t || 0);
    const m = Math.floor(t / 60), s = t - m * 60;
    return m + ":" + (s < 10 ? "0" : "") + s.toFixed(2);
  };
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  CM.esc = esc;

  /* ---------- waveform peaks ---------- */
  const peakCache = new Map();
  CM.loadPeaks = (url, buckets) => {
    buckets = buckets || 1600;
    const key = url + "#" + buckets;
    if (!peakCache.has(key)) {
      peakCache.set(key, (async () => {
        const res = await fetch(url);
        if (!res.ok) throw new Error("Audio nicht lesbar (" + res.status + ")");
        const buf = await res.arrayBuffer();
        const Ctx = root.AudioContext || root.webkitAudioContext;
        const ctx = new Ctx();
        try {
          const audio = await ctx.decodeAudioData(buf);
          const n = audio.length, step = Math.max(1, Math.floor(n / buckets));
          const chans = [];
          for (let c = 0; c < audio.numberOfChannels; c++) chans.push(audio.getChannelData(c));
          const peaks = new Float32Array(buckets * 2);
          for (let i = 0; i < buckets; i++) {
            let lo = 0, hi = 0;
            const from = i * step, to = Math.min(n, from + step);
            for (const d of chans) for (let j = from; j < to; j += 4) {
              const v = d[j];
              if (v < lo) lo = v; else if (v > hi) hi = v;
            }
            peaks[i * 2] = lo; peaks[i * 2 + 1] = hi;
          }
          return { peaks, duration: audio.duration };
        } finally {
          if (ctx.close) ctx.close();
        }
      })());
      peakCache.get(key).catch(() => peakCache.delete(key));
    }
    return peakCache.get(key);
  };

  /* ---------- marker: waveform with in/out ---------- */
  /* opts: { store, source: {id, titel, ext, pfad, bibliothek}, url, compact } */
  CM.mountMarker = (el, opts) => {
    const { store, source, url } = opts;
    el.innerHTML = `
      <div class="cm cm-marker">
        <div class="cm-bar">
          <button class="cm-btn cm-play" title="Abspielen (Leertaste)">▶</button>
          <span class="cm-time">0:00.00</span>
          <span class="cm-tools">
            <button class="cm-tool" data-t="in" title="In an der Abspielposition (Taste I)">In</button>
            <button class="cm-tool" data-t="out" title="Out an der Abspielposition (Taste O)">Out</button>
            <button class="cm-tool strong" data-t="add" title="Markierung als Clip in den Zwischenspeicher">＋ Clip</button>
          </span>
        </div>
        <div class="cm-hint">Auf der Wellenform ziehen = Clip. Ränder ziehen = In/Out ändern.</div>
        <div class="cm-wave" tabindex="0">
          <canvas></canvas>
          <div class="cm-regions"></div>
          <div class="cm-sel" hidden></div>
          <div class="cm-pend in" hidden></div>
          <div class="cm-pend out" hidden></div>
          <div class="cm-head"></div>
          <div class="cm-load">Wellenform wird geladen …</div>
        </div>
        <div class="cm-list"></div>
      </div>`;
    const $ = (s) => el.querySelector(s);
    const wave = $(".cm-wave"), canvas = $("canvas"), regionsEl = $(".cm-regions"), selEl = $(".cm-sel");
    const headEl = $(".cm-head"), listEl = $(".cm-list"), timeEl = $(".cm-time"), playBtn = $(".cm-play");
    /* opts.media: an existing <video>/<audio> to drive (so picture and marks stay in sync) */
    const audio = opts.media || new Audio();
    if (!opts.media) { audio.preload = "auto"; audio.src = url; }
    /* The file itself cannot be played here (ProRes, PCM in MOV …): switch to a sound-only copy. */
    let fellBack = false;
    const fallBack = async () => {
      /* ignore the error a player raises when it is torn down or emptied */
      if (dead || fellBack || !opts.fallbackUrl || opts.media || !audio.getAttribute("src")) return;
      if (audio.error && audio.error.code === 1) return;   // MEDIA_ERR_ABORTED
      fellBack = true;
      timeEl.textContent = "Tonspur wird vorbereitet …";
      try {
        const u = typeof opts.fallbackUrl === "function" ? await opts.fallbackUrl() : opts.fallbackUrl;
        if (!dead) { const t = audio.currentTime; audio.src = u; audio.currentTime = t; }
      } catch (err) { timeEl.textContent = "Nicht abspielbar: " + err.message; }
    };
    audio.addEventListener("error", fallBack);
    let state = CM.empty(), duration = 0, peaks = null, selected = null, pendingIn = null;
    let drag = null, stopAt = null, dead = false, editing = false, pendingOut = null;

    const W = () => wave.clientWidth || 1;
    const t2x = (t) => (duration ? (t / duration) * W() : 0);
    const x2t = (x) => Math.max(0, Math.min(duration, (x / W()) * duration));
    const color = () => CM.color(state, source.id);
    const mine = () => CM.clipsOf(state, source.id);

    function draw() {
      const dpr = root.devicePixelRatio || 1, w = W(), h = wave.clientHeight || 80;
      canvas.width = w * dpr; canvas.height = h * dpr;
      canvas.style.width = w + "px"; canvas.style.height = h + "px";
      const g = canvas.getContext("2d");
      g.scale(dpr, dpr);
      g.clearRect(0, 0, w, h);
      if (!peaks) return;
      const n = peaks.length / 2, mid = h / 2;
      g.fillStyle = getComputedStyle(el).getPropertyValue("--cm-wave").trim() || "#8e8e96";
      for (let x = 0; x < w; x++) {
        const i = Math.floor((x / w) * n);
        const lo = peaks[i * 2], hi = peaks[i * 2 + 1];
        const y1 = mid - hi * mid * 0.95, y2 = mid - lo * mid * 0.95;
        g.fillRect(x, y1, 1, Math.max(1, y2 - y1));
      }
    }
    function renderRegions() {
      const c = color();
      regionsEl.innerHTML = mine().map((cl) => {
        const l = t2x(cl.in), w = Math.max(2, t2x(cl.out) - l);
        return `<div class="cm-region ${cl.id === selected ? "on" : ""}" data-id="${cl.id}"
          style="left:${l}px;width:${w}px;--c:${c};--ink:${CM.ink(c)}">
          <span class="cm-h cm-hin" data-edge="in"></span>
          <span class="cm-rname">${esc(cl.name)}</span>
          <span class="cm-h cm-hout" data-edge="out"></span></div>`;
      }).join("");
    }
    function renderList() {
      if (editing) return;
      const c = color(), list = mine();
      listEl.innerHTML = list.length ? list.map((cl) => `
        <div class="cm-row ${cl.id === selected ? "on" : ""}" data-id="${cl.id}" style="--c:${c}">
          <span class="cm-dot"></span>
          <span class="cm-name" title="Tippen zum Umbenennen">${esc(cl.name)}</span>
          <span class="cm-tc">${CM.fmt(cl.in)} – ${CM.fmt(cl.out)}</span>
          <span class="cm-dur">${(cl.out - cl.in).toFixed(1)} s</span>
          <button class="cm-btn cm-pl" title="Clip abspielen">▶</button>
          <button class="cm-btn cm-del" title="Clip entfernen">✕</button>
        </div>`).join("")
        : `<div class="cm-empty">Noch keine Clips. Auf der Wellenform ziehen, um In und Out zu setzen.</div>`;
    }
    function renderTime() {
      timeEl.textContent = CM.fmt(audio.currentTime) + " / " + CM.fmt(duration);
      headEl.style.transform = `translateX(${t2x(audio.currentTime)}px)`;
      playBtn.textContent = audio.paused ? "▶" : "❚❚";
      const pin = el.querySelector(".cm-pend.in"), pout = el.querySelector(".cm-pend.out");
      pin.hidden = pendingIn == null; if (pendingIn != null) pin.style.left = t2x(pendingIn) + "px";
      pout.hidden = pendingOut == null; if (pendingOut != null) pout.style.left = t2x(pendingOut) + "px";
      const add = el.querySelector('[data-t="add"]'); if (add) add.disabled = pendingIn == null;
    }
    function render() { renderRegions(); renderList(); renderTime(); }

    function play(from, to) {
      if (from != null) audio.currentTime = from;
      stopAt = to == null ? null : to;
      audio.play().catch((err) => { if (err && err.name === "NotSupportedError") fallBack().then(() => audio.play().catch(() => {})); });
    }
    const tick = () => {
      if (dead) return;
      if (stopAt != null && audio.currentTime >= stopAt) { audio.pause(); stopAt = null; }
      renderTime();
      requestAnimationFrame(tick);
    };
    requestAnimationFrame(tick);

    const commit = (fn) => store.update((s) => { CM.addSource(s, source); fn(s); }).then((s) => { state = s; render(); });
    const findClip = (s, id) => s.clips.find((c) => c.id === id);

    /* pointer: drag on empty wave = new clip, drag a handle = move in/out, click = seek / select */
    wave.addEventListener("pointerdown", (e) => {
      if (!duration || e.button !== 0) return;
      wave.focus();
      const r = wave.getBoundingClientRect(), x = e.clientX - r.left;
      const handle = e.target.closest(".cm-h"), region = e.target.closest(".cm-region");
      if (handle) {
        const id = region.dataset.id, cl = findClip(state, id);
        drag = { kind: "edge", id, edge: handle.dataset.edge, a: cl.in, b: cl.out };
        selected = id;
      } else {
        drag = { kind: "new", x0: x, t0: x2t(x), t1: x2t(x), region: region && region.dataset.id };
      }
      wave.setPointerCapture(e.pointerId);
      e.preventDefault();
    });
    wave.addEventListener("pointermove", (e) => {
      if (!drag) return;
      const r = wave.getBoundingClientRect(), x = e.clientX - r.left, t = x2t(x);
      if (drag.kind === "edge") {
        if (drag.edge === "in") drag.a = Math.min(t, drag.b - 0.01); else drag.b = Math.max(t, drag.a + 0.01);
        const div = regionsEl.querySelector(`[data-id="${drag.id}"]`);
        if (div) { div.style.left = t2x(drag.a) + "px"; div.style.width = Math.max(2, t2x(drag.b) - t2x(drag.a)) + "px"; }
        audio.currentTime = drag.edge === "in" ? drag.a : drag.b;
      } else {
        drag.t1 = t;
        if (Math.abs(x - drag.x0) > 4) {
          drag.moved = true;
          selEl.hidden = false;
          selEl.style.left = Math.min(t2x(drag.t0), x) + "px";
          selEl.style.width = Math.abs(x - t2x(drag.t0)) + "px";
          selEl.style.setProperty("--c", color());
        }
      }
    });
    wave.addEventListener("pointerup", () => {
      const d = drag; drag = null;
      if (!d) return;
      selEl.hidden = true;
      if (d.kind === "edge") {
        commit((s) => { const c = findClip(s, d.id); if (c) { c.in = d.a; c.out = d.b; } });
      } else if (d.moved && Math.abs(d.t1 - d.t0) > 0.02) {
        selected = null;
        addClip(d.t0, d.t1);
      } else if (d.region) {
        selected = d.region;
        const c = findClip(state, d.region);
        audio.currentTime = d.t0;
        render();
        if (c && opts.onSelect) opts.onSelect(c);
      } else {
        selected = null;
        audio.currentTime = d.t0;
        render();
      }
    });

    wave.addEventListener("keydown", (e) => {
      if (e.target !== wave) return;
      const k = e.key.toLowerCase();
      if (k === " ") { e.preventDefault(); audio.paused ? play() : audio.pause(); }
      else if (k === "i") {
        e.preventDefault();
        const t = audio.currentTime;
        if (selected) commit((s) => { const c = findClip(s, selected); if (c && t < c.out) c.in = t; });
        else { pendingIn = t; renderTime(); }
      } else if (k === "o") {
        e.preventDefault();
        const t = audio.currentTime;
        if (selected) commit((s) => { const c = findClip(s, selected); if (c && t > c.in) c.out = t; });
        else if (pendingIn != null && t > pendingIn) {
          const a = pendingIn; pendingIn = null;
          selected = null;
          addClip(a, t);
        }
      } else if (k === "escape") { pendingIn = null; pendingOut = null; selected = null; render(); }
      else if ((k === "backspace" || k === "delete") && selected) {
        const id = selected; selected = null;
        commit((s) => { s.clips = s.clips.filter((c) => c.id !== id); });
      }
    });
    playBtn.addEventListener("click", () => (audio.paused ? play() : audio.pause()));

    /* buttons for people who do not drag: In / Out at the playhead, then "+ Clip" */
    const hintEl = $(".cm-hint");
    const say = (msg) => { hintEl.textContent = msg; hintEl.classList.add("on"); clearTimeout(say.t);
      say.t = setTimeout(() => { hintEl.classList.remove("on"); hintEl.textContent = "Auf der Wellenform ziehen = Clip. Ränder ziehen = In/Out ändern."; }, 2600); };
    const addClip = (a, b) => {
      let made = null;
      return commit((s) => { made = CM.addClip(s, source.id, a, b); })
        .then(() => { selected = made.id; render(); say(`${made.name} im Zwischenspeicher (${CM.fmt(made.in)} – ${CM.fmt(made.out)})`); });
    };
    el.querySelector(".cm-tools").addEventListener("click", (e) => {
      const b = e.target.closest("[data-t]");
      if (!b || !duration) return;
      const t = audio.currentTime;
      if (b.dataset.t === "in") {
        if (selected) commit((s) => { const c = findClip(s, selected); if (c && t < c.out) c.in = t; });
        else { pendingIn = t; say("In gesetzt bei " + CM.fmt(t)); renderTime(); }
      } else if (b.dataset.t === "out") {
        if (selected) commit((s) => { const c = findClip(s, selected); if (c && t > c.in) c.out = t; });
        else { pendingOut = t; say("Out gesetzt bei " + CM.fmt(t)); }
      } else {
        if (pendingIn == null) return say("Erst In setzen (Knopf In oder Taste I).");
        const a = pendingIn;
        const z = pendingOut != null ? pendingOut : audio.currentTime;
        if (z - a < 0.02) return say("Out muss hinter In liegen: Abspielposition weiter nach rechts oder Out setzen.");
        pendingIn = null; pendingOut = null; selected = null;
        addClip(a, z);
      }
    });

    listEl.addEventListener("click", (e) => {
      const row = e.target.closest(".cm-row");
      if (!row) return;
      const id = row.dataset.id, cl = findClip(state, id);
      if (!cl) return;
      if (e.target.closest(".cm-del")) { if (selected === id) selected = null; commit((s) => { s.clips = s.clips.filter((c) => c.id !== id); }); return; }
      if (e.target.closest(".cm-pl")) { selected = id; render(); play(cl.in, cl.out); return; }
      if (e.target.closest(".cm-name")) { CM.editName(e.target.closest(".cm-name"), cl.name, (v) => commit((s) => { const c = findClip(s, id); if (c) c.name = v; }), (on) => { editing = on; }); return; }
      selected = id; render(); audio.currentTime = cl.in;
    });

    if (audio.readyState >= 1 && isFinite(audio.duration)) duration = audio.duration;
    audio.addEventListener("loadedmetadata", () => { if (!duration && isFinite(audio.duration)) { duration = audio.duration; render(); } });
    const ro = new ResizeObserver(() => { draw(); renderRegions(); renderTime(); });
    ro.observe(wave);

    (opts.loadPeaks ? opts.loadPeaks() : CM.loadPeaks(url)).then((p) => {
      if (dead) return;
      peaks = p.peaks instanceof Float32Array ? p.peaks : Float32Array.from(p.peaks);
      duration = p.duration || duration;
      $(".cm-load").remove();
      draw(); render();
    }).catch((err) => { const l = $(".cm-load"); if (l) l.textContent = "Wellenform nicht verfügbar: " + err.message; });

    const unsub = store.subscribe((s) => { if (!drag) { state = s; render(); } });
    store.load().then((s) => { state = s; render(); });

    return {
      source,
      element: el,
      destroy() { dead = true; audio.removeEventListener("error", fallBack); audio.pause(); if (!opts.media) { audio.removeAttribute("src"); audio.load(); } ro.disconnect(); unsub && unsub(); },
    };
  };

  /* Tap on a name to rename it in place. */
  CM.editName = (span, value, save, busy) => {
    if (span.querySelector("input")) return;
    const input = document.createElement("input");
    input.className = "cm-input";
    input.value = value;
    span.textContent = "";
    span.appendChild(input);
    busy && busy(true);
    input.focus(); input.select();
    let done = false;
    const end = (ok) => {
      if (done) return; done = true;
      busy && busy(false);
      const v = input.value.trim();
      span.textContent = ok && v ? v : value;
      if (ok && v && v !== value) save(v.slice(0, 120));
    };
    input.addEventListener("keydown", (e) => {
      e.stopPropagation();
      if (e.key === "Enter") end(true);
      if (e.key === "Escape") end(false);
    });
    input.addEventListener("blur", () => end(true));
    input.addEventListener("click", (e) => e.stopPropagation());
  };

  /* ---------- format label from ffprobe JSON ---------- */
  CM.formatLabel = (j, ext) => {
    if (!j) return (ext || "").toUpperCase();
    const st = j.streams || [];
    const a = st.find((s) => s.codec_type === "audio"), v = st.find((s) => s.codec_type === "video" && s.width);
    const parts = [(ext || "").toUpperCase()];
    const codecName = { h264: "H.264", hevc: "HEVC", prores: "ProRes", mpeg4: "MPEG-4", vp9: "VP9", av1: "AV1", dnxhd: "DNxHD" };
    if (v) parts.push(`${codecName[v.codec_name] || v.codec_name} ${v.width}×${v.height}`);
    if (a) {
      if (a.sample_rate) parts.push(`${+(a.sample_rate / 1000).toFixed(1)} kHz`);
      const fmtBits = { s16: 16, s16p: 16, s32: 32, s32p: 32, flt: "32 float", fltp: "32 float", dbl: "64 float", u8: 8 };
      let bits = +a.bits_per_sample || +a.bits_per_raw_sample || fmtBits[a.sample_fmt];
      if (/^pcm_f/.test(a.codec_name)) bits = (a.codec_name.match(/\d+/) || [32])[0] + " float";
      if (/^pcm_/.test(a.codec_name) && bits) parts.push(`${bits} Bit`);
      else if (a.codec_name) {
        const br = +a.bit_rate || +(j.format || {}).bit_rate;
        parts.push((a.codec_name === "mp3" ? "MP3" : a.codec_name.toUpperCase()) + (br ? ` ${Math.round(br / 1000)} kbit/s` : ""));
      }
      parts.push(a.channels === 1 ? "Mono" : a.channels === 2 ? "Stereo" : `${a.channels} Kanäle`);
    } else parts.push("kein Ton");
    const d = +(j.format || {}).duration;
    if (d) parts.push(CM.fmt(d).replace(/\.\d+$/, ""));
    return parts.join(" · ");
  };

  /* ---------- buffer (Zwischenspeicher) ---------- */
  /* actions: {
   *   mediaUrl(source), fallbackUrl?(source)   playback
   *   info?(source) -> ffprobe JSON, peaks?(source) -> {peaks, duration}
   *   openSource(source)
   *   exportClips(ids, state) -> string | {message, folder}
   *   toResolve(ids, state) -> string
   *   copyClips?(ids, state) -> string, dragClips?(ids, state, event)
   *   pickFolder?() -> path, revealExport?(state), exportFolder?(state) -> path
   *   prepare?(state)
   * } */
  CM.mountBuffer = (el, opts) => {
    const { store, actions } = opts;
    el.innerHTML = `
      <div class="cm cm-buffer">
        <div class="cm-btop">
          <div class="cm-title">Zwischenspeicher <span class="cm-count"></span></div>
          <div class="cm-actions">
            <button class="cm-pill" data-a="all">Alle wählen</button>
            <button class="cm-pill strong" data-a="export">⤓ Exportieren</button>
            <button class="cm-pill strong" data-a="resolve">In DaVinci</button>
            ${actions.copyClips ? `<button class="cm-pill" data-a="copy" title="Alle gewählten Dateien in die Zwischenablage, dann mit ⌘V einfügen">Kopieren</button>` : ""}
            <button class="cm-pill danger" data-a="clear">Leeren</button>
          </div>
        </div>
        <div class="cm-settings">
          <span class="cm-lbl">Export nach</span>
          <input class="cm-folder" spellcheck="false">
          ${actions.pickFolder ? `<button class="cm-pill" data-a="pick">Ändern</button>` : ""}
          ${actions.revealExport ? `<button class="cm-pill" data-a="reveal">Im Finder</button>` : ""}
          <span class="cm-lbl">Farben</span>
          <span class="cm-colors"></span>
        </div>
        <div class="cm-groups"></div>
        <div class="cm-status"></div>
      </div>`;
    const $ = (s) => el.querySelector(s);
    const groupsEl = $(".cm-groups"), statusEl = $(".cm-status"), folderEl = $(".cm-folder");
    const audio = new Audio();
    const infos = new Map(), peaksOf = new Map();
    let state = CM.empty(), picked = new Set(), editing = false, stopAt = null, playing = null, dead = false;

    const status = (msg, bad) => { statusEl.textContent = msg || ""; statusEl.classList.toggle("bad", !!bad); };
    const allIds = () => state.clips.map((c) => c.id);
    const ids = () => (picked.size ? [...picked] : allIds()).filter((id) => state.clips.some((c) => c.id === id));
    const sources = () => Object.keys(state.quellen).filter((q) => state.clips.some((c) => c.quelle === q))
      .sort((a, b) => (state.quellen[a].seit || 0) - (state.quellen[b].seit || 0));

    /* load format and waveform once per source, then draw */
    function want(q) {
      if (actions.info && !infos.has(q.id)) {
        infos.set(q.id, null);
        actions.info(q).then((j) => { infos.set(q.id, j); const e = groupsEl.querySelector(`[data-q="${CSS.escape(q.id)}"] .cm-fmt`); if (e) e.textContent = CM.formatLabel(j, q.ext); })
          .catch(() => infos.set(q.id, false));
      }
      if (actions.peaks && !peaksOf.has(q.id)) {
        peaksOf.set(q.id, null);
        actions.peaks(q).then((p) => { peaksOf.set(q.id, p); drawStrips(); }).catch(() => peaksOf.set(q.id, false));
      }
    }
    function drawStrips() {
      groupsEl.querySelectorAll(".cm-strip").forEach((strip) => {
        const qid = strip.closest(".cm-group").dataset.q, p = peaksOf.get(qid);
        const cv = strip.querySelector("canvas");
        const dpr = window.devicePixelRatio || 1, w = strip.clientWidth || 1, h = strip.clientHeight || 36;
        cv.width = w * dpr; cv.height = h * dpr; cv.style.width = w + "px"; cv.style.height = h + "px";
        const g = cv.getContext("2d"); g.scale(dpr, dpr); g.clearRect(0, 0, w, h);
        if (!p || !p.peaks) return;
        const pk = p.peaks, n = pk.length / 2, mid = h / 2;
        g.fillStyle = getComputedStyle(el.querySelector(".cm")).getPropertyValue("--cm-wave").trim() || "#8e8e96";
        for (let x = 0; x < w; x++) {
          const i = Math.floor((x / w) * n), lo = pk[i * 2], hi = pk[i * 2 + 1];
          g.fillRect(x, mid - hi * mid * 0.95, 1, Math.max(1, (hi - lo) * mid * 0.95));
        }
        const dur = p.duration || 1;
        strip.querySelectorAll(".cm-sreg").forEach((r) => {
          const c = state.clips.find((x) => x.id === r.dataset.id);
          if (!c) return;
          r.style.left = (c.in / dur) * 100 + "%";
          r.style.width = Math.max(0.4, ((c.out - c.in) / dur) * 100) + "%";
          r.hidden = false;
        });
      });
    }

    function render() {
      if (editing) return;
      const qids = sources();
      $(".cm-count").textContent = state.clips.length
        ? `${state.clips.length} Clips aus ${qids.length} ${qids.length === 1 ? "Datei" : "Dateien"}${picked.size ? ` · ${picked.size} gewählt` : ""}` : "";
      const n = ids().length;
      $('[data-a="export"]').textContent = `⤓ Exportieren (${n})`;
      $('[data-a="resolve"]').textContent = `In DaVinci (${n})`;
      if ($('[data-a="copy"]')) $('[data-a="copy"]').textContent = `Kopieren (${n})`;
      $('[data-a="all"]').textContent = picked.size && picked.size === state.clips.length ? "Keine wählen" : "Alle wählen";
      if (document.activeElement !== folderEl) folderEl.value = actions.exportFolder ? actions.exportFolder(state) : (state.exportOrdner || "~/Music/Falcon Clips");
      $(".cm-colors").innerHTML = state.farben.map((f, i) =>
        `<input type="color" class="cm-ci" data-i="${i}" value="${esc(f)}" title="Farbe ${i + 1}">`).join("") +
        `<button class="cm-pill" data-a="addcolor" title="Farbe hinzufügen">＋</button>`;
      if (!qids.length) {
        groupsEl.innerHTML = `<div class="cm-empty big">Noch keine Clips.<br>Datei in der Vorschau öffnen, In und Out setzen (oder über die Wellenform ziehen) und „＋ Clip“.<br>Die Clips erscheinen hier, sortiert nach Quelldatei.</div>`;
        return;
      }
      groupsEl.innerHTML = qids.map((qid, gi) => {
        const q = state.quellen[qid], c = CM.color(state, qid), list = CM.clipsOf(state, qid);
        const all = list.every((cl) => picked.has(cl.id));
        const inf = infos.get(qid);
        return `<section class="cm-group" style="--c:${c};--ink:${CM.ink(c)}" data-q="${esc(qid)}">
          <header>
            <button class="cm-swatch" title="Farbe dieser Quelle wechseln">${gi + 1}</button>
            <div class="cm-qmeta">
              <div class="cm-qtitle" title="${esc(q.pfad || q.titel)}">${esc(q.titel)}</div>
              <div class="cm-fmt">${esc(inf ? CM.formatLabel(inf, q.ext) : (q.ext || "").toUpperCase())}</div>
            </div>
            <div class="cm-qside">
              <span class="cm-qcount">${list.length} ${list.length === 1 ? "Clip" : "Clips"}</span>
              <label class="cm-gall"><input type="checkbox" class="cm-gpick" ${all ? "checked" : ""}> alle</label>
              <button class="cm-link" data-a="open" title="Quelldatei zeigen">Quelle ↗</button>
            </div>
          </header>
          <div class="cm-strip" title="Wo die Clips in der Quelldatei liegen">
            <canvas></canvas>
            ${list.map((cl) => `<div class="cm-sreg" data-id="${cl.id}" hidden title="${esc(cl.name)}"><span>${cl.nr}</span></div>`).join("")}
          </div>
          <div class="cm-table">
            <div class="cm-th"><span></span><span>Nr</span><span>Name</span><span>In</span><span>Out</span><span>Dauer</span><span>Datei beim Export</span><span></span></div>
            ${list.map((cl, i) => `
            <div class="cm-tr ${picked.has(cl.id) ? "on" : ""} ${playing === cl.id ? "playing" : ""}" data-id="${cl.id}" ${actions.dragClips ? 'draggable="true" title="In den Finder oder nach Resolve ziehen"' : ""}>
              <span><input type="checkbox" class="cm-pick" ${picked.has(cl.id) ? "checked" : ""}></span>
              <span><b class="cm-nr">${cl.nr}</b></span>
              <span class="cm-name" title="Antippen zum Umbenennen">${esc(cl.name)}</span>
              <span class="cm-tc">${CM.fmt(cl.in)}</span>
              <span class="cm-tc">${CM.fmt(cl.out)}</span>
              <span class="cm-tc">${(cl.out - cl.in).toFixed(2)} s</span>
              <span class="cm-file" title="${esc(CM.exportName(state, cl))}">${esc(CM.exportName(state, cl))}</span>
              <span class="cm-rowbtns">
                <button class="cm-btn cm-pl" title="Anhören">${playing === cl.id ? "■" : "▶"}</button>
                <button class="cm-btn cm-del" title="Aus dem Zwischenspeicher entfernen">✕</button>
              </span>
            </div>`).join("")}
          </div>
        </section>`;
      }).join("");
      qids.forEach((qid) => want(state.quellen[qid]));
      requestAnimationFrame(drawStrips);
    }

    async function run(label, fn) {
      status(label + " …");
      try {
        const r = await fn();
        status(typeof r === "string" ? r : (r && r.message) || "Fertig.");
      } catch (e) { status(String(e && e.message || e), true); }
    }

    function playClip(cl) {
      if (playing === cl.id) { audio.pause(); playing = null; render(); return; }
      const q = state.quellen[cl.quelle];
      playing = cl.id; stopAt = cl.out;
      const go = () => { audio.currentTime = cl.in; audio.play().catch(() => {}); };
      const load = (u) => {
        if (audio.src === u && audio.readyState >= 1) return go();
        audio.src = u;
        audio.addEventListener("loadedmetadata", go, { once: true });
      };
      audio.onerror = async () => {
        if (dead || !audio.getAttribute("src") || (audio.error && audio.error.code === 1)) return;
        if (!actions.fallbackUrl || audio.dataset.fb === q.id) return status("Abspielen nicht möglich.", true);
        audio.dataset.fb = q.id;
        status("Tonspur wird vorbereitet …");
        try { load(await actions.fallbackUrl(q)); status(""); } catch (err) { status(err.message, true); }
      };
      if (audio.dataset.fb !== q.id) load(actions.mediaUrl(q)); else go();
      render();
    }

    el.addEventListener("click", async (e) => {
      const a = e.target.closest("[data-a]");
      const row = e.target.closest(".cm-tr");
      const group = e.target.closest(".cm-group");
      if (a) {
        const act = a.dataset.a;
        if (act === "all") { picked = picked.size === state.clips.length ? new Set() : new Set(allIds()); render(); }
        else if (act === "export") { if (!state.clips.length) return status("Nichts zum Exportieren.", true); run(`Exportiere ${ids().length} Clips`, () => actions.exportClips(ids(), state)); }
        else if (act === "resolve") { if (!state.clips.length) return status("Nichts zu übergeben.", true); run("Übergebe an DaVinci", () => actions.toResolve(ids(), state)); }
        else if (act === "copy") run("Kopiere", () => actions.copyClips(ids(), state));
        else if (act === "clear") {
          const gone = new Set(ids());
          if (!gone.size || !confirm(`${gone.size} Clips aus dem Zwischenspeicher entfernen?`)) return;
          await store.update((s) => { s.clips = s.clips.filter((c) => !gone.has(c.id)); });
          picked.clear();
        }
        else if (act === "pick") { const p = await actions.pickFolder(); if (p) store.update((s) => { s.exportOrdner = p; }); }
        else if (act === "reveal") actions.revealExport(state);
        else if (act === "addcolor") store.update((s) => { s.farben.push("#4C9AFF"); });
        else if (act === "open" && group) actions.openSource(state.quellen[group.dataset.q]);
        return;
      }
      if (e.target.closest(".cm-swatch") && group) {
        const qid = group.dataset.q;
        store.update((s) => { const q = s.quellen[qid]; if (q) q.farbe = ((q.farbe || 0) + 1) % s.farben.length; });
        return;
      }
      if (e.target.closest(".cm-gall") && group) {
        const list = CM.clipsOf(state, group.dataset.q), all = list.every((cl) => picked.has(cl.id));
        list.forEach((cl) => (all ? picked.delete(cl.id) : picked.add(cl.id)));
        e.preventDefault(); render();
        return;
      }
      const sreg = e.target.closest(".cm-sreg");
      if (sreg) { const cl = state.clips.find((c) => c.id === sreg.dataset.id); if (cl) playClip(cl); return; }
      if (!row) return;
      const id = row.dataset.id, cl = state.clips.find((c) => c.id === id);
      if (!cl) return;
      if (e.target.closest(".cm-del")) { picked.delete(id); store.update((s) => { s.clips = s.clips.filter((c) => c.id !== id); }); return; }
      if (e.target.closest(".cm-pl")) return playClip(cl);
      if (e.target.closest(".cm-name")) {
        CM.editName(e.target.closest(".cm-name"), cl.name, (v) => store.update((s) => { const c = s.clips.find((x) => x.id === id); if (c) c.name = v; }), (on) => { editing = on; if (!on) render(); });
        return;
      }
      picked.has(id) ? picked.delete(id) : picked.add(id);
      render();
    });
    el.addEventListener("change", (e) => {
      if (e.target.classList.contains("cm-ci")) {
        const i = +e.target.dataset.i, v = e.target.value;
        store.update((s) => { s.farben[i] = v; });
      }
    });
    folderEl.addEventListener("change", () => store.update((s) => { s.exportOrdner = folderEl.value.trim(); }));
    el.addEventListener("dragstart", (e) => {
      const row = e.target.closest(".cm-tr");
      if (!row || !actions.dragClips) return;
      const id = row.dataset.id;
      actions.dragClips(picked.has(id) ? ids() : [id], state, e);
    });
    new ResizeObserver(() => drawStrips()).observe(groupsEl);
    const tick = () => {
      if (dead) return;
      if (playing && stopAt != null && audio.currentTime >= stopAt) { audio.pause(); playing = null; stopAt = null; render(); }
      requestAnimationFrame(tick);
    };
    requestAnimationFrame(tick);
    audio.addEventListener("ended", () => { playing = null; render(); });

    const apply = (s) => {
      state = s;
      for (const id of [...picked]) if (!s.clips.some((c) => c.id === id)) picked.delete(id);
      render();
      if (actions.prepare) actions.prepare(s);
    };
    const unsub = store.subscribe(apply);
    store.load().then(apply);
    return { destroy() { dead = true; audio.onerror = null; audio.pause(); unsub && unsub(); }, status };
  };

  /* Peaks from the server (ffmpeg reads only the sound track, so big videos work). */
  CM.fetchPeaks = async (url) => {
    const r = await fetch(url);
    const j = await r.json();
    if (!r.ok || j.error) throw new Error(j.error || "Wellenform fehlgeschlagen");
    return j;
  };

  /* ---------- store backed by the Falcon server ---------- */
  CM.httpStore = (base) => {
    base = base || "";
    let last = null;
    const subs = new Set();
    const get = async () => {
      const r = await fetch(base + "/api/clips", { cache: "no-store" });
      const s = CM.normalize(await r.json());
      return s;
    };
    const notify = (s) => { last = s; subs.forEach((cb) => cb(s)); };
    let timer = null;
    const poll = async () => {
      try { const s = await get(); if (!last || s.rev !== last.rev) notify(s); } catch (e) { /* server away */ }
    };
    return {
      async load() { if (!last) last = await get(); return last; },
      async update(fn) {
        for (let tries = 0; tries < 5; tries++) {
          const s = await get();
          fn(s);
          const r = await fetch(base + "/api/clips", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(s) });
          if (r.status === 409) continue;
          const saved = CM.normalize(await r.json());
          if (!r.ok) throw new Error(saved.error || "Speichern fehlgeschlagen");
          notify(saved);
          return saved;
        }
        throw new Error("Zwischenspeicher wurde gleichzeitig geändert, bitte nochmal.");
      },
      subscribe(cb) {
        subs.add(cb);
        if (!timer) timer = setInterval(poll, 1500);
        return () => { subs.delete(cb); if (!subs.size) { clearInterval(timer); timer = null; } };
      },
    };
  };

  root.ClipMarker = CM;
})(typeof window !== "undefined" ? window : globalThis);
