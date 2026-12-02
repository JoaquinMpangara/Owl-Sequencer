#!/usr/bin/env python3
"""Falcon Plugin server.

Serves one or more Eagle libraries (.library folders) to the local network as a
web view: browse, upload, manage folders, and queue items for the DaVinci
Resolve plugin.

Eagle stays the source of truth. Changes made in Eagle show up in the browser
within a few seconds. Writes go through Eagle's own local API while Eagle has
the library open, and straight into the library folder otherwise.

Run:  python3 server.py
Env:  PORT=8765            port to listen on
      FALCON_ROOTS=a:b     folders searched for .library folders (default: home folder)
      FALCON_QUEUE=path    folder for DaVinci Resolve jobs (default: ./queue)
"""
import hashlib
import ipaddress
import json
import mimetypes
import os
import random
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import clips
import klang

HERE = Path(__file__).resolve().parent
CONFIG = Path(os.environ.get("FALCON_CONFIG") or HERE / "libraries.json")  # libraries, active one, search roots
QUEUE_DIR = Path(os.environ.get("FALCON_QUEUE") or HERE / "queue")  # jobs for the DaVinci plugin
UPLOAD_DIR = HERE / "uploads"         # incoming files, before they go into a library
EAGLE_API = "http://localhost:41595"  # Eagle's own local API, when Eagle is running
PORT = int(os.environ.get("PORT", "8765"))
RESCAN_SECONDS = 2.0
# The Resolve scripts run from Resolve's own folder and cannot know where this
# server lives, so the server records its queue folder here each time it starts.
SETTINGS_FILE = Path.home() / "Library" / "Application Support" / "Falcon Plugin" / "config.json"
SKIP_DIRS = {"Library", "node_modules", "Applications"}  # never searched for libraries


def default_roots():
    """Folders searched for .library folders until libraries.json says otherwise."""
    env = os.environ.get("FALCON_ROOTS")
    return [r for r in env.split(os.pathsep) if r] if env else [str(Path.home())]


def lib_key(path):
    """Short stable id for a library path, used by the browser instead of the path."""
    return hashlib.sha1(str(path).encode("utf-8")).hexdigest()[:10]


def is_library(path):
    p = Path(path)
    return (p / "metadata.json").is_file() and (p / "images").is_dir()


def _clean_tree(nodes):
    """Eagle's nested folder tree, reduced to id, name and children."""
    return [{"id": n["id"], "name": n.get("name", ""), "children": _clean_tree(n.get("children", []))}
            for n in nodes]


def _item_files(info_dir, meta):
    """Return (main_file, thumbnail_file) for one Eagle item, or (None, None)."""
    stem, ext = meta.get("name", ""), meta.get("ext", "")
    main = info_dir / f"{stem}.{ext}" if ext else None
    if main is None or not main.exists():
        candidates = [p for p in info_dir.iterdir()
                      if p.is_file() and p.suffix.lower() != ".json" and "_thumbnail" not in p.name]
        main = candidates[0] if candidates else None
    if main is None:
        return None, None
    thumb = info_dir / f"{stem}_thumbnail.png"
    return main, (thumb if thumb.exists() else main)


class Library:
    """One Eagle library, read from disk and cached until it changes."""

    def __init__(self, path):
        self.path = Path(path)
        self.lock = threading.Lock()
        self.import_lock = threading.Lock()
        self.checked = 0.0
        self.stamp = None
        self.data = None

    def _stamp(self):
        parts = []
        for info_dir in (self.path / "images").glob("*.info"):
            mp = info_dir / "metadata.json"
            if mp.exists():
                parts.append((info_dir.name, mp.stat().st_mtime_ns))
        lib_meta = self.path / "metadata.json"
        if lib_meta.exists():
            parts.append(("__library__", lib_meta.stat().st_mtime_ns))
        return hash(tuple(sorted(parts)))

    def _load(self):
        lib_meta = json.loads((self.path / "metadata.json").read_text(encoding="utf-8"))
        folders = {}
        def walk(nodes, prefix):
            for n in nodes:
                path = f"{prefix}/{n['name']}" if prefix else n["name"]
                folders[n["id"]] = {"id": n["id"], "name": n["name"], "path": path}
                walk(n.get("children", []), path)
        walk(lib_meta.get("folders", []), "")

        items, tags = {}, set()
        for info_dir in (self.path / "images").glob("*.info"):
            mp = info_dir / "metadata.json"
            if not mp.exists():
                continue
            try:
                meta = json.loads(mp.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError):
                continue
            if meta.get("isDeleted"):
                continue
            main, thumb = _item_files(info_dir, meta)
            if main is None:
                continue
            item_tags = meta.get("tags", [])
            tags.update(item_tags)
            items[meta["id"]] = {
                "id": meta["id"],
                "name": meta.get("name", ""),
                "ext": meta.get("ext", ""),
                "size": meta.get("size", 0),
                "tags": item_tags,
                "folders": meta.get("folders", []),
                "annotation": meta.get("annotation", ""),
                "modified": meta.get("lastModified", meta.get("modificationTime", 0)),
                "created": meta.get("btime", 0),
                "_main": str(main),
                "_thumb": str(thumb),
            }
        return {"items": items, "folders": folders,
                "tree": _clean_tree(lib_meta.get("folders", [])),
                "tags": sorted(tags, key=str.lower)}

    def get(self, force=False):
        """Return the loaded data (or None if the folder is not a valid library)."""
        if not is_library(self.path):
            return None
        now = time.monotonic()
        with self.lock:
            if force or self.data is None or now - self.checked > RESCAN_SECONDS:
                self.checked = now
                stamp = self._stamp()
                if force or stamp != self.stamp or self.data is None:
                    self.data = self._load()
                    self.stamp = stamp
            return self.data


class Registry:
    """The list of libraries, which one is active, and where to search for new ones."""

    def __init__(self):
        self.lock = threading.Lock()
        self.libs = {}
        self.cfg = self._read()

    def _read(self):
        try:
            cfg = json.loads(CONFIG.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            cfg = {}
        cfg.setdefault("libraries", [])
        cfg.setdefault("active", cfg["libraries"][0] if cfg["libraries"] else None)
        cfg.setdefault("roots", default_roots())
        return cfg

    def save(self):
        CONFIG.write_text(json.dumps(self.cfg, indent=2, ensure_ascii=False), encoding="utf-8")

    def lib(self, path):
        with self.lock:
            if path not in self.libs:
                self.libs[path] = Library(path)
            return self.libs[path]

    def active(self):
        return self.lib(self.cfg["active"]) if self.cfg.get("active") else None

    def pick(self, lib_id):
        """The library a request asks for by id, so every browser tab can show its own;
        falls back to the default library."""
        for p in self.cfg["libraries"]:
            if lib_id and lib_key(p) == lib_id:
                return self.lib(p)
        return self.active()

    def listing(self):
        return {
            "libraries": [{"id": lib_key(p), "path": p, "name": Path(p).name.removesuffix(".library"),
                           "valid": is_library(p)} for p in self.cfg["libraries"]],
            "active": self.cfg.get("active"),
            "roots": self.cfg["roots"],
        }

    def add(self, path):
        path = str(Path(path).expanduser())
        if not is_library(path):
            raise ValueError("Das ist keine Eagle-Bibliothek (.library-Ordner mit metadata.json und images).")
        if path not in self.cfg["libraries"]:
            self.cfg["libraries"].append(path)
        self.cfg["active"] = path
        self.save()

    def remove(self, path):
        if path in self.cfg["libraries"]:
            self.cfg["libraries"].remove(path)
        if self.cfg.get("active") == path:
            self.cfg["active"] = self.cfg["libraries"][0] if self.cfg["libraries"] else None
        self.save()

    def set_active(self, path):
        if path not in self.cfg["libraries"]:
            raise ValueError("Diese Bibliothek ist nicht in der Liste.")
        self.cfg["active"] = path
        self.save()


REG = Registry()


def discover(roots, max_depth=4):
    """Find all .library folders below the search roots."""
    found = []
    for root in roots:
        root = Path(root)
        if not root.is_dir():
            continue
        base = len(root.parts)
        for dirpath, dirnames, _ in os.walk(root):
            here = Path(dirpath)
            if len(here.parts) - base >= max_depth:
                dirnames[:] = []
            for d in list(dirnames):
                if d.startswith(".") or d in SKIP_DIRS:
                    dirnames.remove(d)
                elif d.endswith(".library"):
                    found.append(str(here / d))
                    dirnames.remove(d)
    listed = set(REG.cfg["libraries"])
    return [{"path": p, "name": Path(p).name.removesuffix(".library"), "added": p in listed}
            for p in sorted(set(found), key=str.lower)]


def public_view(lib):
    data = lib.get() if lib else None
    if data is None:
        return {"items": [], "folders": [], "tree": [], "tags": [], "library": "", "empty": True}
    items = [dict({k: v for k, v in it.items() if not k.startswith("_")},
                  audioConvertible=it["ext"].lower() in AUDIO_INPUTS) for it in data["items"].values()]
    items.sort(key=lambda it: it["name"].lower())
    return {"items": items, "folders": list(data["folders"].values()), "tree": data["tree"],
            "tags": data["tags"], "library": lib.path.name, "libId": lib_key(lib.path), "empty": False}


RESOLVE_SCRIPT = HERE / "resolve" / "Falcon Import.py"
RESOLVE_ENV = {
    "RESOLVE_SCRIPT_API": "/Library/Application Support/Blackmagic Design/DaVinci Resolve/Developer/Scripting",
    "RESOLVE_SCRIPT_LIB": "/Applications/DaVinci Resolve/DaVinci Resolve.app/Contents/Libraries/Fusion/fusionscript.so",
}


def _file_entry(item):
    return {"id": item["id"],
            "name": item["name"] + ("." + item["ext"] if item["ext"] else ""),
            "path": item["_main"]}


def run_resolve():
    """Run the Resolve plugin now. Needs Resolve Studio with external scripting set to Local."""
    try:
        out = subprocess.run([sys.executable, str(RESOLVE_SCRIPT)], capture_output=True, text=True,
                             timeout=300, env={**os.environ, **RESOLVE_ENV, "FALCON_QUEUE": str(QUEUE_DIR)})
    except subprocess.TimeoutExpired:
        return {"ok": False, "log": "DaVinci Resolve hat nicht rechtzeitig geantwortet."}
    lines = [l for l in (out.stdout + out.stderr).splitlines() if l.strip()]
    ok = out.returncode == 0 and any(l.startswith("Falcon: Fertig") for l in lines)
    return {"ok": ok, "log": "\n".join(lines[-12:])}


def queue_job(body):
    """Write a job for the DaVinci plugin.

    Plain form (ids + bin): the selected items go into one bin of the open project.
    Project form (folder and/or timeline): the Eagle folder is mirrored as a bin
    tree inside the library's own Resolve project, and the clips are appended
    to that project's one timeline, from original files with in and out points.
    """
    lib = REG.pick(body.get("lib"))
    data = lib.get() if lib else None
    if data is None:
        raise ValueError("Keine aktive Bibliothek.")
    items = data["items"]
    QUEUE_DIR.mkdir(exist_ok=True)

    def write(job):
        (QUEUE_DIR / f"{int(time.time() * 1000)}.json").write_text(
            json.dumps(job, ensure_ascii=False), encoding="utf-8")
        return run_resolve() if body.get("run") else None

    folder_id, timeline = body.get("folder"), body.get("timeline")
    # A clip added a moment ago: Eagle writes it to disk in the background, so wait for it briefly.
    for _ in range(15):
        if not timeline or all(c.get("id") in items for c in timeline.get("clips", [])):
            break
        time.sleep(1)
        data = lib.get(force=True)
        items = data["items"]
    if not folder_id and not timeline:
        ids = [i for i in body.get("ids", []) if i in items]
        if not ids:
            raise ValueError("Keine gültigen Elemente.")
        job = {"bin": str(body.get("bin") or "Falcon Import")[:80], "created": time.time(),
               "library": lib.path.name, "files": [_file_entry(items[i]) for i in ids]}
        result = {"queued": len(ids), "bin": job["bin"]}
        ran = write(job)
        return {**result, **({"resolve": ran} if ran else {})}

    name = lib.path.name.removesuffix(".library")
    home = lib.path.parent                      # the folder the library lives in
    folder = data["folders"].get(folder_id) if folder_id else None
    if folder_id and folder is None:
        raise ValueError("Der Eagle-Ordner existiert nicht (mehr).")
    base = [name] + (folder["path"].split("/") if folder else [])

    bins, count = [], 0
    if folder:
        prefix = folder["path"] + "/"
        for f in data["folders"].values():
            if f["id"] != folder_id and not f["path"].startswith(prefix):
                continue
            files = [_file_entry(it) for it in items.values() if f["id"] in it["folders"]]
            files.sort(key=lambda e: e["name"].lower())
            count += len(files)
            bins.append({"path": [name] + f["path"].split("/"), "files": files})
        bins.sort(key=lambda b: b["path"])

    job = {"version": 2, "project": str(body.get("project") or name)[:80], "created": time.time(),
           "library": lib.path.name, "bins": bins, "open": True,
           "save": {"drp": str(home / "Projekt")}}
    if timeline:
        clips = []
        for c in timeline.get("clips", []):
            item = items.get(c.get("id"))
            start, end = c.get("start"), c.get("end")
            if item is None or not isinstance(start, (int, float)) or not isinstance(end, (int, float)) or end <= start:
                raise ValueError("Die Timeline enthält einen Clip ohne gültiges Eagle-Element oder Schnittgrenzen.")
            clips.append({**_file_entry(item), "start": start, "end": end,
                          "title": str(c.get("name") or item["name"])[:160],
                          "note": str(c.get("note") or "")[:2000]})
        if not clips:
            raise ValueError("Die Timeline ist leer.")
        # One timeline for the whole project; every short is appended to it.
        job["timeline"] = {"bin": [name], "clip_bin": base, "name": job["project"],
                           "label": folder["name"] if folder else name,
                           "fps": timeline.get("fps") or 24,
                           "width": int(timeline.get("width") or 1080),
                           "height": int(timeline.get("height") or 1920),
                           "clips": clips}
        job["save"]["fcpxml"] = str(home / "Projekt")
    result = {"queued": count + len(job.get("timeline", {}).get("clips", [])),
              "bin": "/".join(base), "project": job["project"]}
    ran = write(job)
    return {**result, **({"resolve": ran} if ran else {})}


def eagle_open_library():
    """Path of the library Eagle has open on this Mac, or None if Eagle is not reachable."""
    try:
        with urllib.request.urlopen(EAGLE_API + "/api/library/info", timeout=1.5) as res:
            return json.load(res)["data"]["library"]["path"]
    except Exception:
        return None


def _same_path(a, b):
    try:
        return os.path.samefile(a, b)
    except OSError:
        return False


def _new_id():
    """An item id in Eagle's style: base36 timestamp plus five random characters."""
    digits = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    n, out = int(time.time() * 1000), ""
    while n:
        n, r = divmod(n, 36)
        out = digits[r] + out
    return out + "".join(random.choice(digits) for _ in range(5))


def _image_size(path):
    try:
        out = subprocess.run(["sips", "-g", "pixelWidth", "-g", "pixelHeight", str(path)],
                             capture_output=True, text=True, timeout=20).stdout
        vals = dict(line.strip().split(": ") for line in out.splitlines() if ": " in line)
        return int(vals["pixelWidth"]), int(vals["pixelHeight"])
    except Exception:
        return None


def _make_thumbnail(main, thumb):
    """Render a preview image with macOS Quick Look (works for images and videos)."""
    with tempfile.TemporaryDirectory() as tmp:
        try:
            subprocess.run(["qlmanage", "-t", "-s", "640", "-o", tmp, str(main)],
                           capture_output=True, timeout=60)
        except Exception:
            return
        made = list(Path(tmp).glob("*.png"))
        if made:
            shutil.move(str(made[0]), str(thumb))


def _write_into_library(lib, src, stem, ext, folder):
    """Add a file to a library that Eagle does not have open, in Eagle's on-disk format."""
    item_id = _new_id()
    info = lib.path / "images" / f"{item_id}.info"
    info.mkdir()
    main = info / (f"{stem}.{ext}" if ext else stem)
    shutil.move(str(src), str(main))
    now = int(time.time() * 1000)
    meta = {"id": item_id, "name": stem, "size": main.stat().st_size, "btime": now, "mtime": now,
            "ext": ext, "tags": [], "folders": [folder] if folder else [], "isDeleted": False,
            "url": "", "annotation": "", "modificationTime": now, "lastModified": now}
    size = _image_size(main)
    if size:
        meta["width"], meta["height"] = size
    _make_thumbnail(main, info / f"{stem}_thumbnail.png")
    (info / "metadata.json").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
    # mtime.json is Eagle's change index: id -> last change, plus the item count
    mtime_path = lib.path / "mtime.json"
    try:
        mtimes = json.loads(mtime_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        mtimes = {}
    mtimes[item_id] = now
    mtimes["all"] = len([k for k in mtimes if k != "all"])
    mtime_path.write_text(json.dumps(mtimes), encoding="utf-8")
    return item_id


def add_file(lib, src, filename, folder):
    """Add an uploaded file to a library. Goes through Eagle when Eagle has that
    library open (so Eagle never sees files change behind its back), else writes directly."""
    data = lib.get()
    if data is None:
        raise ValueError("Keine aktive Bibliothek.")
    if folder not in data["folders"]:
        folder = None
    stem, ext = os.path.splitext(filename)
    ext = ext.lstrip(".").lower()
    eagle_lib = eagle_open_library()
    if eagle_lib and _same_path(eagle_lib, lib.path):
        payload = {"path": str(src), "name": stem}
        if folder:
            payload["folderId"] = folder
        req = urllib.request.Request(EAGLE_API + "/api/item/addFromPath",
                                     data=json.dumps(payload).encode("utf-8"),
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=30) as res:
            answer = json.load(res)
            if answer.get("status") != "success":
                raise ValueError("Eagle hat die Datei abgelehnt.")
        item_id = answer.get("data")  # newer Eagle versions answer with the new item's id
        return "eagle", item_id if isinstance(item_id, str) else None
    with lib.import_lock:
        item_id = _write_into_library(lib, src, stem, ext, folder)
    lib.get(force=True)
    return "direct", item_id


AUDIO_INPUTS = {"aif": "aiff", "aiff": "aiff", "aifc": "aiff", "mp4": "mov",
                "m4a": "mov", "wav": "wav", "flac": "flac", "mp3": "mp3",
                "aac": "aac", "ogg": "ogg", "opus": "ogg"}


def convert_audio(body):
    if not isinstance(body, dict) or not isinstance(body.get("id"), str):
        raise ValueError("Ein Audioelement auswählen.")
    lib = REG.pick(body.get("lib"))
    if not lib or lib_key(lib.path) != body.get("lib"):
        raise ValueError("Bibliothek nicht gefunden.")
    data = lib.get()
    item = data["items"].get(body.get("id")) if data else None
    if not item:
        raise ValueError("Element nicht gefunden.")
    source = Path(item["_main"]).resolve()
    if not source.is_relative_to((lib.path / "images").resolve()) or not source.is_file():
        raise ValueError("Die Quelldatei fehlt in der Bibliothek.")
    demuxer = AUDIO_INPUTS.get(item["ext"].lower())
    target = body.get("format")
    if not demuxer or target not in ("wav", "m4a"):
        raise ValueError("Dieses Audioformat wird nicht unterstützt.")
    encoder = shutil.which("ffmpeg")
    if not encoder:
        raise ValueError("Für die Audiokonvertierung muss FFmpeg auf dem Falcon-Server im PATH liegen.")
    folders = item["folders"]
    folder = body.get("folder")
    if folder not in folders:
        folder = next((f for f in folders if f in data["folders"]), None)
    wav = target == "wav"
    name = Path(item["name"]).name + (" - 48kHz 16bit.wav" if wav else " - 48kHz AAC.m4a")
    options = ["-c:a", "pcm_s16le", "-rf64", "auto"] if wav else [
        "-c:a", "aac", "-profile:a", "aac_low", "-b:a", "256k", "-movflags", "+faststart"]
    _clean_uploads()
    UPLOAD_DIR.mkdir(exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix="audio-", dir=UPLOAD_DIR))
    keep_for_eagle = False
    try:
        output = staging / name
        command = [encoder, "-nostdin", "-v", "error", "-xerror", "-protocol_whitelist", "file",
                   "-f", demuxer, "-i", str(source), "-map", "0:a:0", "-map_metadata", "-1",
                   "-map_chapters", "-1", "-ar", "48000", *options, str(output)]
        result = subprocess.run(command, stderr=subprocess.PIPE, timeout=3600)
        if result.returncode or not output.is_file() or not output.stat().st_size:
            raise ValueError("Keine lesbare Tonspur oder die Konvertierung ist fehlgeschlagen.")
        via, item_id = add_file(lib, output, name, folder)
        keep_for_eagle = via == "eagle"
        return {"ok": True, "name": name, "id": item_id, "via": via}
    except subprocess.TimeoutExpired:
        raise ValueError("Zeitlimit für die Audiokonvertierung erreicht.") from None
    finally:
        if not keep_for_eagle:
            shutil.rmtree(staging, ignore_errors=True)


def _eagle_post(path, payload):
    req = urllib.request.Request(EAGLE_API + path, data=json.dumps(payload).encode("utf-8"),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=15) as res:
        out = json.load(res)
    if out.get("status") != "success":
        raise ValueError("Eagle hat die Änderung abgelehnt.")
    return out


def _find_folder(nodes, folder_id):
    """Return (list containing the node, node) for a folder id in Eagle's tree."""
    for n in nodes:
        if n["id"] == folder_id:
            return nodes, n
        hit = _find_folder(n.get("children", []), folder_id)
        if hit:
            return hit
    return None


def _subtree_ids(node):
    ids = {node["id"]}
    for c in node.get("children", []):
        ids |= _subtree_ids(c)
    return ids


def _write_json(path, obj):
    """Replace a JSON file in one step, so a reader never sees half a file."""
    tmp = Path(str(path) + ".falcon-tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def folder_op(lib, body):
    """Create, rename or remove a folder. Goes through Eagle when Eagle has the
    library open, else edits the library's metadata.json directly."""
    data = lib.get() if lib else None
    if data is None:
        raise ValueError("Keine aktive Bibliothek.")
    action = body.get("action")
    folder_id = body.get("id") or None
    name = str(body.get("name") or "").strip()[:120]
    if action in ("create", "rename") and (not name or "/" in name):
        raise ValueError("Bitte einen Namen ohne Schrägstrich eingeben.")
    if action in ("rename", "delete") and folder_id not in data["folders"]:
        raise ValueError("Ordner nicht gefunden.")
    parent = body.get("parent") or None
    if action == "create" and parent and parent not in data["folders"]:
        raise ValueError("Übergeordneter Ordner nicht gefunden.")

    eagle_lib = eagle_open_library()
    if eagle_lib and _same_path(eagle_lib, lib.path):
        if action == "create":
            payload = {"folderName": name}
            if parent:
                payload["parent"] = parent
            _eagle_post("/api/folder/create", payload)
        elif action == "rename":
            _eagle_post("/api/folder/rename", {"folderId": folder_id, "newName": name})
        else:
            raise ValueError("Diese Bibliothek ist gerade in Eagle geöffnet. Ordner bitte dort entfernen.")
        time.sleep(0.4)  # Eagle writes its metadata shortly after answering
        lib.get(force=True)
        return "eagle"

    meta_path = lib.path / "metadata.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    now = int(time.time() * 1000)
    tree = meta.setdefault("folders", [])
    if action == "create":
        node = {"id": _new_id(), "name": name, "description": "", "children": [],
                "modificationTime": now, "tags": [], "password": "", "passwordTips": ""}
        target = _find_folder(tree, parent)[1].setdefault("children", []) if parent else tree
        target.append(node)
    elif action == "rename":
        node = _find_folder(tree, folder_id)[1]
        node["name"], node["modificationTime"] = name, now
    elif action == "delete":
        siblings, node = _find_folder(tree, folder_id)
        gone = _subtree_ids(node)
        siblings.remove(node)
        # the files stay in the library; they only lose the removed folders
        for item in data["items"].values():
            if gone & set(item["folders"]):
                mp = Path(item["_main"]).parent / "metadata.json"
                im = json.loads(mp.read_text(encoding="utf-8"))
                im["folders"] = [f for f in im.get("folders", []) if f not in gone]
                im["lastModified"] = now
                _write_json(mp, im)
    else:
        raise ValueError("Unbekannte Aktion.")
    meta["modificationTime"] = now
    _write_json(meta_path, meta)
    lib.get(force=True)
    return "direct"


CLIPMARKER_DIR = HERE / "clipmarker" / "eagle-plugin" / "core"
CLIPMARKER_FILES = {"clipmarker.js", "clipmarker.css"}


def clip_item_path(item_id, lib_id):
    """File of a library item, or of a buffer source (by id) when the item is not in that library."""
    lib = REG.pick(lib_id)
    data = lib.get() if lib else None
    item = data["items"].get(item_id) if data else None
    return item["_main"] if item else clips.source_path(item_id)


def clip_source_path(q):
    """Fill in the file path of a source the browser marked (it only knows the Eagle id)."""
    lib = REG.pick(q.get("bibliothek"))
    data = lib.get() if lib else None
    item = data["items"].get(q.get("id")) if data else None
    return item["_main"] if item else None


def _clean_uploads():
    """Remove upload leftovers older than an hour (Eagle copies them asynchronously)."""
    if not UPLOAD_DIR.is_dir():
        return
    for d in UPLOAD_DIR.iterdir():
        if d.is_dir() and time.time() - d.stat().st_mtime > 3600:
            shutil.rmtree(d, ignore_errors=True)


def local_origin(origin):
    """True for a page that comes from this Mac or from a private network address."""
    host = (urllib.parse.urlparse(origin).hostname or "").lower()
    if host in ("localhost", "::1") or host.endswith((".local", ".localhost")):
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    return ip.is_private or ip.is_loopback


def klang_search(query):
    """Sound search for Motion Studio: the recordings that sound most like the text."""
    lib = REG.pick((query.get("lib") or [None])[0])
    if lib is None:
        raise klang.NichtBereit("Keine aktive Bibliothek.")
    key = lib_key(lib.path)
    hits = klang.suche(lib.path, (query.get("q") or [""])[0], (query.get("n") or [10])[0],
                       (query.get("ordner") or [""])[0])
    for h in hits:
        h["media"] = f"/media/{urllib.parse.quote(h['id'])}?lib={key}"
    return {"frage": " ".join((query.get("q") or [""])[0].split()), "bibliothek": key, "treffer": hits}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):  # keep the terminal quiet
        pass

    def _send(self, status, body, ctype):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-cache")
        self._cors()
        self.end_headers()
        self.wfile.write(body)

    def _cors(self):
        """Let pages served from this Mac or the local network read the answer (Motion Studio)."""
        origin = self.headers.get("Origin", "")
        if local_origin(origin):
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")

    def _send_json(self, obj, status=200):
        self._send(status, json.dumps(obj, ensure_ascii=False).encode("utf-8"),
                   "application/json; charset=utf-8")

    def _send_file(self, path):
        """Stream a file, honouring Range requests (browsers need them to play and seek video)."""
        ctype = mimetypes.guess_type(str(path))[0] or "application/octet-stream"
        size = os.path.getsize(path)
        start, end, status = 0, size - 1, 200
        rng = self.headers.get("Range", "")
        if rng.startswith("bytes=") and size:
            a, _, b = rng[6:].split(",")[0].partition("-")
            try:
                if a:
                    start, end = int(a), min(int(b), size - 1) if b else size - 1
                else:
                    start = max(0, size - int(b))
                status = 206
            except ValueError:
                pass
            if start > end:
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{size}")
                self.end_headers()
                return
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(end - start + 1))
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Cache-Control", "no-cache")
        self._cors()
        if status == 206:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.end_headers()
        try:
            with open(path, "rb") as f:
                f.seek(start)
                left = end - start + 1
                while left > 0:
                    chunk = f.read(min(left, 1 << 20))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    left -= len(chunk)
        except (BrokenPipeError, ConnectionResetError):
            pass  # the browser stopped loading, e.g. when seeking in a video

    def _body(self):
        length = int(self.headers.get("Content-Length", "0"))
        return json.loads(self.rfile.read(length) or b"{}")

    def do_GET(self):
        url = urllib.parse.urlparse(self.path)
        parts = [urllib.parse.unquote(p) for p in url.path.split("/") if p]
        query = urllib.parse.parse_qs(url.query)

        if not parts or parts == ["index.html"]:
            return self._send_file(HERE / "index.html")

        if parts == ["api", "libraries"]:
            return self._send_json(REG.listing())

        if len(parts) == 2 and parts[0] == "clipmarker" and parts[1] in CLIPMARKER_FILES:
            return self._send_file(CLIPMARKER_DIR / parts[1])
        if parts == ["api", "clips"]:
            return self._send_json(clips.load())
        if len(parts) == 4 and parts[:3] == ["api", "clips", "media"]:
            src = clips.source_path(parts[3])
            return self._send_file(src) if src else self._send_json({"error": "not found"}, 404)
        if len(parts) == 4 and parts[:3] == ["api", "clips", "peaks"] or len(parts) == 4 and parts[:3] in (["api", "clips", "proxy"], ["api", "clips", "info"]):
            src = clip_item_path(parts[3], (query.get("lib") or [None])[0])
            if not src:
                return self._send_json({"error": "not found"}, 404)
            try:
                if parts[2] == "peaks":
                    return self._send_json(clips.peaks(src))
                if parts[2] == "info":
                    return self._send_json(clips.info(src))
                return self._send_file(clips.proxy(src))
            except (ValueError, OSError, subprocess.TimeoutExpired) as e:
                return self._send_json({"error": str(e)}, 400)
        if len(parts) == 4 and parts[:3] == ["api", "clips", "file"]:
            try:
                f = clips.clip_file(parts[3])
            except ValueError as e:
                return self._send_json({"error": str(e)}, 400)
            return self._send_file(f) if f else self._send_json({"error": "not found"}, 404)

        if parts in (["api", "klang"], ["api", "klang", "vokabeln"]):
            try:
                if len(parts) == 3:  # the sound knowledge as glossary rows for Motion Studio
                    lib = REG.pick((query.get("lib") or [None])[0])
                    if lib is None:
                        raise klang.NichtBereit("Keine aktive Bibliothek.")
                    return self._send_json(klang.vokabeln(lib.path))
                return self._send_json(klang_search(query))
            except klang.NichtBereit as e:
                return self._send_json({"error": str(e)}, 503)
            except ValueError as e:
                return self._send_json({"error": str(e)}, 400)

        if parts == ["api", "library"]:
            force = query.get("refresh") == ["1"]
            lib = REG.pick((query.get("lib") or [None])[0])
            if force and lib:
                lib.get(force=True)
            return self._send_json(public_view(lib))

        if parts == ["api", "discover"]:
            return self._send_json({"found": discover(REG.cfg["roots"])})

        if len(parts) == 2 and parts[0] in ("media", "thumb"):
            lib = REG.pick((query.get("lib") or [None])[0])
            data = lib.get() if lib else None
            item = data["items"].get(parts[1]) if data else None
            if item is None:
                return self._send_json({"error": "not found"}, 404)
            return self._send_file(item["_main" if parts[0] == "media" else "_thumb"])

        self._send_json({"error": "not found"}, 404)

    def _upload(self, query):
        """Receive one file (raw request body) and add it to the active library."""
        name = os.path.basename((query.get("name") or [""])[0]).strip()
        length = int(self.headers.get("Content-Length") or 0)
        if not name or name.startswith(".") or length <= 0:
            return self._send_json({"error": "Dateiname oder Inhalt fehlt."}, 400)
        lib = REG.pick((query.get("lib") or [None])[0])
        if lib is None or lib.get() is None:
            return self._send_json({"error": "Keine aktive Bibliothek."}, 400)
        _clean_uploads()
        tmp_dir = UPLOAD_DIR / f"{int(time.time() * 1000)}-{random.randrange(10**6)}"
        tmp_dir.mkdir(parents=True)
        tmp = tmp_dir / name
        left = length
        with open(tmp, "wb") as f:
            while left > 0:
                chunk = self.rfile.read(min(left, 1 << 20))
                if not chunk:
                    break
                f.write(chunk)
                left -= len(chunk)
        if left:
            shutil.rmtree(tmp_dir, ignore_errors=True)
            return self._send_json({"error": "Upload abgebrochen."}, 400)
        try:
            via, item_id = add_file(lib, tmp, name, (query.get("folder") or [None])[0])
        except Exception as e:
            shutil.rmtree(tmp_dir, ignore_errors=True)
            return self._send_json({"error": str(e)}, 500)
        if via == "direct":
            shutil.rmtree(tmp_dir, ignore_errors=True)
        return self._send_json({"ok": True, "via": via, "name": name, "id": item_id})

    def do_POST(self):
        url = urllib.parse.urlparse(self.path)
        parts = [urllib.parse.unquote(p) for p in url.path.split("/") if p]
        if parts == ["api", "upload"]:
            return self._upload(urllib.parse.parse_qs(url.query))
        try:
            body = self._body()
        except (ValueError, json.JSONDecodeError):
            return self._send_json({"error": "ungültige Anfrage"}, 400)
        try:
            if parts == ["api", "libraries"]:
                REG.add(body.get("path", ""))
            elif parts == ["api", "libraries", "remove"]:
                REG.remove(body.get("path", ""))
            elif parts == ["api", "libraries", "active"]:
                REG.set_active(body.get("path", ""))
            elif parts == ["api", "folder"]:
                return self._send_json({"ok": True, "via": folder_op(REG.pick(body.get("lib")), body)})
            elif parts == ["api", "audio", "convert"]:
                return self._send_json(convert_audio(body))
            elif parts == ["api", "resolve"]:
                return self._send_json(queue_job(body))
            elif parts == ["api", "resolve", "run"]:
                return self._send_json(run_resolve())
            elif parts == ["api", "clips"]:
                saved, current = clips.save(body, clip_source_path)
                return self._send_json(saved) if saved else self._send_json(current, 409)
            elif parts == ["api", "clips", "export"]:
                return self._send_json(clips.export(body.get("ids") or [], body.get("folder"), bool(body.get("reveal"))))
            elif parts == ["api", "clips", "copy"]:
                return self._send_json(clips.copy_to_clipboard(body.get("ids") or []))
            elif parts == ["api", "clips", "reveal"]:
                folder = clips.export_folder()
                os.makedirs(folder, exist_ok=True)
                subprocess.run(["/usr/bin/open", folder], timeout=10)
                return self._send_json({"ok": True, "folder": folder})
            elif parts == ["api", "clips", "resolve"]:
                n = clips.resolve_job(body.get("ids") or [], QUEUE_DIR)
                return self._send_json({"queued": n, "bin": "Falcon Clips", "resolve": run_resolve() if body.get("run") else None})
            else:
                return self._send_json({"error": "not found"}, 404)
        except ValueError as e:
            return self._send_json({"error": str(e)}, 400)
        except OSError as e:  # disk trouble, or Eagle did not answer
            return self._send_json({"error": f"Fehlgeschlagen: {e}"}, 500)
        return self._send_json(REG.listing())


def record_settings():
    """Tell the Resolve scripts where the job queue is."""
    try:
        SETTINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
        SETTINGS_FILE.write_text(json.dumps({"queue": str(QUEUE_DIR)}, ensure_ascii=False), encoding="utf-8")
    except OSError as e:
        print(f"Could not write {SETTINGS_FILE}: {e}")


def main():
    lib = REG.active()
    if lib:
        lib.get()
    record_settings()
    print(f"Libraries: {REG.cfg['libraries'] or 'none yet, add one in the browser'}")
    server = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    print(f"Open on this Mac:   http://localhost:{PORT}")
    print(f"Open on other devices in the same WLAN: http://{socket.gethostname()}:{PORT}")
    server.serve_forever()


if __name__ == "__main__":
    main()
