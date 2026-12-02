"""Falcon Clips, server side: the clip buffer (Zwischenspeicher) shared with the Eagle plugin.

The buffer lives in ~/Library/Application Support/Falcon Plugin/clips.json. The Eagle
plugin (clipmarker/eagle-plugin) reads and writes the same file, so clips marked in
Eagle show up in Falcon and the other way round. Rendered clips are cached in
.../Falcon Plugin/clip-cache/<clip id>/<export name>.<ext>, with the same naming and
signature as the plugin, so either side can reuse the other's files.
"""
import json
import os
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path

DIR = Path.home() / "Library" / "Application Support" / "Falcon Plugin"
FILE = DIR / "clips.json"
CACHE = DIR / "clip-cache"
DEFAULT_EXPORT = Path.home() / "Music" / "Falcon Clips"
CI = ["#F5C518", "#E5484D"]
VIDEO = {"mp4", "mov", "m4v", "webm", "mkv"}
_lock = threading.Lock()


def empty():
    return {"version": 1, "rev": 0, "farben": list(CI), "exportOrdner": "", "quellen": {}, "clips": []}


def normalize(s):
    e = empty()
    if not isinstance(s, dict):
        return e
    clips = [c for c in s.get("clips") or [] if isinstance(c, dict) and c.get("id") and c.get("quelle")
             and isinstance(c.get("in"), (int, float)) and isinstance(c.get("out"), (int, float)) and c["out"] > c["in"]]
    farben = s.get("farben") if isinstance(s.get("farben"), list) and s.get("farben") else e["farben"]
    return {"version": 1, "rev": int(s.get("rev") or 0), "farben": farben[:8],
            "exportOrdner": s.get("exportOrdner") if isinstance(s.get("exportOrdner"), str) else "",
            "quellen": s.get("quellen") if isinstance(s.get("quellen"), dict) else {}, "clips": clips}


def load():
    try:
        return normalize(json.loads(FILE.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return empty()


def save(state, fill_path=None):
    """Save a whole state from the browser. Rejects stale writes (another side saved in between)."""
    with _lock:
        cur = load()
        new = normalize(state)
        if new["rev"] != cur["rev"]:
            return None, cur
        if fill_path:
            for q in new["quellen"].values():
                if not q.get("pfad"):
                    q["pfad"] = fill_path(q) or ""
        new["rev"] = cur["rev"] + 1
        DIR.mkdir(parents=True, exist_ok=True)
        tmp = FILE.with_suffix(f".{os.getpid()}.tmp")
        tmp.write_text(json.dumps(new, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(FILE)
        return new, None


def export_name(state, clip):
    q = state["quellen"].get(clip["quelle"]) or {}
    name = f"{clip['name']} - {q.get('titel') or 'Quelle'}"
    name = re.sub(r"[/:\\\x00-\x1f]", "-", name)
    return re.sub(r"\s+", " ", name).strip()[:150]


def out_ext(q):
    e = str(q.get("ext") or "").lower()
    if e in VIDEO:
        return "mov" if e == "mov" else "mp4"
    return "mp3" if e == "mp3" else "wav"


def probe_codecs(path):
    """(video codec, audio codec) of the first streams, '' when missing."""
    try:
        r = subprocess.run([_ffprobe(), "-v", "error", "-show_entries", "stream=codec_type,codec_name",
                            "-of", "json", path], capture_output=True, text=True, timeout=60)
        streams = json.loads(r.stdout or "{}").get("streams", [])
    except (OSError, ValueError, subprocess.TimeoutExpired):
        streams = []
    first = lambda t: next((s.get("codec_name", "") for s in streams if s.get("codec_type") == t), "")
    return first("video"), first("audio")


def codec_args(q, codecs=("", "")):
    """Keep the source's quality: same PCM depth for WAV/MOV sound, ProRes stays ProRes."""
    vcodec, acodec = codecs
    pcm = acodec if acodec.startswith("pcm_") else "pcm_s24le"
    x = out_ext(q)
    if x == "mp3":
        return ["-map", "0:a:0", "-c:a", "libmp3lame", "-b:a", "320k"]
    if x == "wav":
        return ["-map", "0:a:0", "-c:a", pcm]
    if vcodec == "prores":
        video = ["-c:v", "prores_ks", "-profile:v", "3"]
    else:
        video = ["-c:v", "libx264", "-crf", "16", "-preset", "veryfast", "-pix_fmt", "yuv420p"]
    audio = ["-c:a", pcm] if x == "mov" else ["-c:a", "aac", "-b:a", "320k", "-movflags", "+faststart"]
    return ["-map", "0:v:0", "-map", "0:a:0?", *video, *audio]


def _sig(state, clip):
    q = state["quellen"].get(clip["quelle"]) or {}
    return json.dumps([q.get("pfad"), f"{clip['in']:.4f}", f"{clip['out']:.4f}", export_name(state, clip)],
                      ensure_ascii=False, separators=(",", ":"))


def _ffmpeg():
    for p in (shutil.which("ffmpeg"), "/opt/homebrew/bin/ffmpeg", "/usr/local/bin/ffmpeg"):
        if p and os.path.exists(p):
            return p
    raise ValueError("ffmpeg fehlt auf dem Falcon-Server.")


def render(state, clip):
    """Cut one clip into the cache (or reuse it) and return its path."""
    q = state["quellen"].get(clip["quelle"]) or {}
    out = CACHE / clip["id"] / f"{export_name(state, clip)}.{out_ext(q)}"
    sig_file = CACHE / clip["id"] / ".sig"
    sig = _sig(state, clip)
    try:
        if out.exists() and sig_file.read_text(encoding="utf-8") == sig:
            return out
    except OSError:
        pass
    src = q.get("pfad")
    if not src or not os.path.exists(src):
        raise ValueError(f"Quelldatei von „{clip['name']}“ nicht gefunden.")
    shutil.rmtree(out.parent, ignore_errors=True)
    out.parent.mkdir(parents=True)
    cmd = [_ffmpeg(), "-v", "error", "-y", "-ss", f"{clip['in']:.4f}", "-i", src,
           "-t", f"{clip['out'] - clip['in']:.4f}", "-map_metadata", "-1", *codec_args(q, probe_codecs(src)), str(out)]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    if r.returncode != 0:
        raise ValueError("ffmpeg: " + ((r.stderr or "").strip().splitlines() or ["Fehler"])[-1])
    sig_file.write_text(sig, encoding="utf-8")
    return out


def _clips(state, ids):
    by_id = {c["id"]: c for c in state["clips"]}
    return [by_id[i] for i in ids if i in by_id] if ids else list(state["clips"])


def render_all(ids):
    state = load()
    return [(c, render(state, c)) for c in _clips(state, ids)]


def _unique(folder, name):
    p = folder / name
    n = 2
    while p.exists():
        p = folder / f"{Path(name).stem} ({n}){Path(name).suffix}"
        n += 1
    return p


def export(ids, folder=None, reveal=False):
    state = load()
    target = Path(folder or state["exportOrdner"] or DEFAULT_EXPORT).expanduser()
    target.mkdir(parents=True, exist_ok=True)
    done = render_all(ids)
    names = []
    for _, f in done:
        t = _unique(target, f.name)
        shutil.copy2(f, t)
        names.append(t.name)
    if reveal:
        subprocess.run(["/usr/bin/open", str(target)], timeout=10)
    return {"ok": True, "count": len(done), "folder": str(target), "files": names,
            "message": f"{len(done)} Einzelclips exportiert nach {target}"}


def resolve_job(ids, queue_dir):
    """A plain Falcon Import job: the rendered clips go into the bin "Falcon Clips"."""
    done = render_all(ids)
    if not done:
        raise ValueError("Keine Clips im Zwischenspeicher.")
    Path(queue_dir).mkdir(parents=True, exist_ok=True)
    job = {"bin": "Falcon Clips", "created": time.time(), "library": "Falcon Clips",
           "files": [{"id": c["id"], "name": f.name, "path": str(f)} for c, f in done]}
    (Path(queue_dir) / f"{int(time.time() * 1000)}.json").write_text(json.dumps(job, ensure_ascii=False), encoding="utf-8")
    return len(done)


def source_path(qid):
    q = load()["quellen"].get(qid)
    p = q and q.get("pfad")
    return p if p and os.path.exists(p) else None


def clip_file(clip_id):
    state = load()
    c = next((c for c in state["clips"] if c["id"] == clip_id), None)
    return render(state, c) if c else None


# ---------- waveform peaks and playable audio, made by ffmpeg ----------
# The browser never has to load a whole (possibly huge) video: ffmpeg reads only the
# sound track. Results are cached by path, size and modification time.
BUCKETS = 1600


def _key(path):
    st = os.stat(path)
    import hashlib
    return hashlib.sha1(f"{path}|{st.st_size}|{st.st_mtime_ns}".encode("utf-8")).hexdigest()[:16]


def _ffprobe():
    p = _ffmpeg()
    q = os.path.join(os.path.dirname(p), "ffprobe")
    return q if os.path.exists(q) else (shutil.which("ffprobe") or "ffprobe")


def duration(path):
    r = subprocess.run([_ffprobe(), "-v", "error", "-select_streams", "a:0", "-show_entries",
                        "stream=duration:format=duration", "-of", "json", path],
                       capture_output=True, text=True, timeout=60)
    try:
        d = json.loads(r.stdout or "{}")
    except ValueError:
        d = {}
    vals = [s.get("duration") for s in d.get("streams", [])] + [d.get("format", {}).get("duration")]
    for v in vals:
        try:
            if v and float(v) > 0:
                return float(v)
        except ValueError:
            pass
    return 0.0


def peaks(path):
    """Min/max pairs over the first sound track, plus its length in seconds."""
    from array import array
    cache = CACHE / "_peaks" / (_key(path) + ".json")
    if cache.exists():
        return json.loads(cache.read_text(encoding="utf-8"))
    dur = duration(path)
    # enough samples for ~8 per bucket, but at most 8 kHz (long files stay light)
    rate = int(min(8000, max(200, (BUCKETS * 8) / dur))) if dur else 4000
    r = subprocess.run([_ffmpeg(), "-v", "error", "-i", path, "-map", "0:a:0", "-vn", "-ac", "1", "-ar", str(rate),
                        "-f", "f32le", "-"], capture_output=True, timeout=900)
    if r.returncode != 0:
        raise ValueError("Keine lesbare Tonspur: " + (r.stderr.decode("utf-8", "replace").strip().splitlines() or ["?"])[-1])
    a = array("f")
    a.frombytes(r.stdout[: len(r.stdout) // 4 * 4])
    n = len(a)
    if not n:
        raise ValueError("Die Datei hat keine Tonspur.")
    b = min(BUCKETS, n)
    out = []
    for i in range(b):
        seg = a[i * n // b:(i + 1) * n // b] or a[i * n // b:i * n // b + 1]
        out.append(round(min(seg), 3))
        out.append(round(max(seg), 3))
    res = {"duration": dur or n / rate, "peaks": out}
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps(res), encoding="utf-8")
    return res


def proxy(path):
    """An AAC copy of the sound track for files the browser cannot play (ProRes, PCM in MOV …)."""
    out = CACHE / "_proxy" / (_key(path) + ".m4a")
    if out.exists():
        return out
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".tmp.m4a")
    r = subprocess.run([_ffmpeg(), "-v", "error", "-y", "-i", path, "-map", "0:a:0", "-vn", "-c:a", "aac", "-b:a", "192k",
                        str(tmp)], capture_output=True, text=True, timeout=900)
    if r.returncode != 0:
        raise ValueError("Tonspur nicht lesbar: " + ((r.stderr or "").strip().splitlines() or ["?"])[-1])
    tmp.replace(out)
    return out


def info(path):
    """ffprobe facts for the format line (codec, rate, bits, channels, length)."""
    cache = CACHE / "_info" / (_key(path) + ".json")
    if cache.exists():
        return json.loads(cache.read_text(encoding="utf-8"))
    r = subprocess.run([_ffprobe(), "-v", "error", "-show_entries",
                        "stream=codec_type,codec_name,sample_rate,channels,bits_per_sample,bits_per_raw_sample,sample_fmt,width,height,bit_rate:format=duration,bit_rate",
                        "-of", "json", path], capture_output=True, text=True, timeout=60)
    res = json.loads(r.stdout or "{}")
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps(res), encoding="utf-8")
    return res


_COPY_JXA = """ObjC.import('AppKit');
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
}"""


def copy_to_clipboard(ids):
    """All rendered clips onto the macOS pasteboard as file URLs (paste in Finder or Resolve)."""
    files = [str(f) for _, f in render_all(ids)]
    r = subprocess.run(["/usr/bin/osascript", "-l", "JavaScript", "-e", _COPY_JXA, *files],
                       capture_output=True, text=True, timeout=30)
    if r.returncode != 0:
        raise ValueError("Zwischenablage: " + r.stderr.strip())
    n = int((r.stdout or "0").strip() or 0)
    return {"ok": True, "count": n,
            "message": f"{n} Dateien in der Zwischenablage. Im Finder oder im Resolve Media Pool mit ⌘V einfügen."}


def export_folder():
    return str(Path(load()["exportOrdner"] or DEFAULT_EXPORT).expanduser())
