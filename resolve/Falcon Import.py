#!/usr/bin/env python3
"""Falcon Plugin for DaVinci Resolve Studio.

Imports the jobs that the Falcon web app and other tools queued
(server.py -> queue/). Run it from Workspace > Scripts > Falcon Import, or let
the server start it (POST /api/resolve with "run": true).

Two kinds of job:
  plain    {"bin", "files"}: the files go into one bin of the open project.
  project  {"version": 2, "project", "bins", "timeline", "save"}: opens (or
           creates) the named project, mirrors the Eagle folders as a bin tree,
           appends the rough cut to the project's one timeline, from the
           original files, and opens it on the Edit page. Clips already in the
           timeline are never moved or removed.

Install: copy this file to
  ~/Library/Application Support/Blackmagic Design/DaVinci Resolve/Fusion/Scripts/Edit/
"""
import glob
import json
import os
import re
import shutil
import time

SETTINGS_FILE = os.path.expanduser("~/Library/Application Support/Falcon Plugin/config.json")


def queue_dir():
    """Folder the Falcon server writes jobs into. The server records it each time it starts."""
    if os.environ.get("FALCON_QUEUE"):
        return os.environ["FALCON_QUEUE"]
    try:
        with open(SETTINGS_FILE, encoding="utf-8") as f:
            return json.load(f).get("queue") or ""
    except (OSError, ValueError):
        return ""


QUEUE = queue_dir()
DONE = os.path.join(QUEUE, "done")
FAILED = os.path.join(QUEUE, "failed")
KEEP_DRP = 5  # project backups kept per project


def get_resolve():
    # Resolve injects `bmd` into scripts it runs. Fall back for manual runs.
    try:
        return bmd.scriptapp("Resolve")  # noqa: F821
    except NameError:
        import sys
        sys.path.append("/Library/Application Support/Blackmagic Design/DaVinci Resolve/Developer/Scripting/Modules")
        import DaVinciResolveScript as dvr
        return dvr.scriptapp("Resolve")


def ensure_bin(media_pool, path):
    """Return the bin at `path` (a list of names from the root), creating what is missing."""
    folder = media_pool.GetRootFolder()
    for name in path:
        child = next((f for f in folder.GetSubFolderList() if f.GetName() == name), None)
        folder = child or media_pool.AddSubFolder(folder, name)
        if folder is None:
            raise RuntimeError(f"Bin '{name}' konnte nicht angelegt werden.")
    return folder


def clips_by_path(folder, into):
    """Collect {file path: media pool item} for a bin and everything below it."""
    for clip in folder.GetClipList() or []:
        path = clip.GetClipProperty("File Path")
        if path:
            into[path] = clip
    for sub in folder.GetSubFolderList() or []:
        clips_by_path(sub, into)
    return into


def import_files(media_pool, folder, paths, known, move=False):
    """Import the files that are not in the project yet. Returns (imported, missing)."""
    fresh = [p for p in paths if p not in known and os.path.exists(p)]
    missing = sum(1 for p in paths if not os.path.exists(p))
    if move:  # the Eagle folder decides where a clip lives, wherever it was imported first
        here = {clip.GetClipProperty("File Path") for clip in folder.GetClipList() or []}
        stray = [known[p] for p in paths if p in known and p not in here]
        if stray:
            media_pool.MoveClips(stray, folder)
    if fresh:
        media_pool.SetCurrentFolder(folder)
        for clip in media_pool.ImportMedia(fresh) or []:
            path = clip.GetClipProperty("File Path")
            if path:
                known[path] = clip
    return sum(1 for p in fresh if p in known), missing


def open_project(resolve, name, settings):
    pm = resolve.GetProjectManager()
    current = pm.GetCurrentProject()
    if current is not None and current.GetName() == name:
        return current
    if current is not None and not current.GetName().startswith("Untitled Project"):
        pm.SaveProject()  # do not lose work in the project we are leaving
    elif current is not None:
        # Saving an unnamed project opens a dialog in Resolve and blocks the script.
        pool = current.GetMediaPool().GetRootFolder()
        if int(current.GetTimelineCount() or 0) or pool.GetClipList() or pool.GetSubFolderList():
            raise RuntimeError("Das offene Projekt ist noch unbenannt. Bitte in Resolve erst speichern.")
    project = pm.LoadProject(name)
    if project is None:
        project = pm.CreateProject(name)
        if project is None:
            raise RuntimeError(f"Projekt '{name}' konnte nicht geöffnet oder angelegt werden.")
        for key, value in settings.items():  # only a new project takes its format from the job
            project.SetSetting(key, str(value))
    return project


def find_timeline(project, name):
    for i in range(1, int(project.GetTimelineCount() or 0) + 1):
        timeline = project.GetTimelineByIndex(i)
        if timeline.GetName() == name:
            return timeline
    return None


def used_cuts(timeline, label):
    """(file path, first source frame) of the clips this short already has in the timeline.

    A short's part of the timeline runs from each of its green markers to the
    next green marker. Other shorts may use the same cut; that is not a repeat.
    """
    origin = timeline.GetStartFrame()
    greens = sorted((frame, m["name"]) for frame, m in (timeline.GetMarkers() or {}).items() if m["color"] == "Green")
    spans = [(frame, greens[i + 1][0] if i + 1 < len(greens) else float("inf"))
             for i, (frame, name) in enumerate(greens) if name.startswith(label + ": ")]
    used = set()
    for track in range(1, int(timeline.GetTrackCount("video") or 0) + 1):
        for item in timeline.GetItemListInTrack("video", track) or []:
            pool_item = item.GetMediaPoolItem()
            at = item.GetStart() - origin
            if pool_item and any(a <= at < b for a, b in spans):
                used.add((pool_item.GetClipProperty("File Path"), int(item.GetLeftOffset())))
    return used


def build_timeline(resolve, project, media_pool, spec, known):
    """Add the rough cut to the project's ONE timeline and open it.

    Clips are only ever appended at the end. A cut that is already in the
    short's part of the timeline (same file, same in point) is left alone, so
    sending a short again adds its new shots and never moves or removes what was worked on in Resolve.
    """
    import_files(media_pool, ensure_bin(media_pool, spec["clip_bin"]),
                 [c["path"] for c in spec["clips"]], known)
    missing = sum(1 for c in spec["clips"] if not os.path.exists(c["path"]))
    fps = float(spec.get("fps") or 24)

    name = spec["name"]
    timeline = find_timeline(project, name)
    if timeline is None:
        media_pool.SetCurrentFolder(ensure_bin(media_pool, spec["bin"]))
        timeline = media_pool.CreateEmptyTimeline(name)
        if timeline is None:
            raise RuntimeError(f"Timeline '{name}' konnte nicht angelegt werden.")
        timeline.SetSetting("useCustomSettings", "1")
        timeline.SetSetting("timelineResolutionWidth", str(spec.get("width") or 1080))
        timeline.SetSetting("timelineResolutionHeight", str(spec.get("height") or 1920))
    project.SetCurrentTimeline(timeline)
    label = spec.get("label") or name
    used = used_cuts(timeline, label)

    placed, skipped, already = [], 0, 0
    for clip in spec["clips"]:
        item = known.get(clip["path"])
        if item is None:
            skipped += 1
            continue
        # In and out are frames at the cut's rate; the source may run at another one.
        try:
            rate = float(item.GetClipProperty("FPS") or fps)
        except ValueError:
            rate = fps
        start = int(round(clip["start"] / fps * rate))
        end = max(start + 1, int(round(clip["end"] / fps * rate)))
        try:
            end = min(end, int(item.GetClipProperty("Frames") or end))  # never past the end of the file
        except ValueError:
            pass
        if (clip["path"], start) in used:
            already += 1
            continue
        added = media_pool.AppendToTimeline([{"mediaPoolItem": item, "startFrame": start, "endFrame": end}])
        if added:
            placed.append((added[0], clip))
            used.add((clip["path"], start))
        else:
            skipped += 1

    origin = timeline.GetStartFrame()
    for index, (item, clip) in enumerate(placed):
        title = clip.get("title") or ""
        if index == 0:  # green marker: here a short (or a later delivery of it) begins
            timeline.AddMarker(item.GetStart() - origin, "Green", f"{label}: {title}",
                               clip.get("note") or "", 1)
        else:
            timeline.AddMarker(item.GetStart() - origin, "Blue", title, clip.get("note") or "", 1)

    resolve.OpenPage("edit")
    msg = f"Timeline '{name}': {len(placed)} Clips angehängt"
    if already:
        msg += f", {already} waren schon drin"
    if skipped:
        msg += f", {skipped} nicht platziert ({missing} Datei(en) fehlen)"
    return timeline, msg


def save_copies(resolve, project, timeline, save):
    """Save the project, and write the .drp and the rough cut's FCPXML where the job asks."""
    pm = resolve.GetProjectManager()
    pm.SaveProject()
    notes = []
    stamp = time.strftime("%Y-%m-%d %H%M%S")
    if save.get("drp"):
        os.makedirs(save["drp"], exist_ok=True)
        name = project.GetName()
        target = os.path.join(save["drp"], f"{name} {stamp}.drp")
        if pm.ExportProject(name, target, False):
            notes.append("Projektdatei: " + target)
            old = sorted(glob.glob(os.path.join(glob.escape(save["drp"]), glob.escape(name) + " 20*.drp")))
            for path in old[:-KEEP_DRP]:
                os.remove(path)
        else:
            notes.append("Projektdatei konnte nicht geschrieben werden.")
    if save.get("fcpxml") and timeline is not None and os.path.isdir(save["fcpxml"]):
        kind = next((getattr(resolve, k) for k in ("EXPORT_FCPXML_1_9", "EXPORT_FCPXML_1_8", "EXPORT_FCPXML_1_10")
                     if hasattr(resolve, k)), None)
        target = os.path.join(save["fcpxml"], timeline.GetName() + ".fcpxml")
        # one timeline, one file: the newest state replaces the last
        if os.path.isdir(target):
            shutil.rmtree(target, ignore_errors=True)
        elif os.path.exists(target):
            try:
                os.remove(target)
            except OSError:
                pass
        if kind is not None and not timeline.Export(target, kind):
            # the old file could not be replaced: keep both, the new one with a date
            target = os.path.join(save["fcpxml"], f"{timeline.GetName()} {stamp}.fcpxml")
            kind = kind if timeline.Export(target, kind) else None
        if kind is not None:
            notes.append("Vorschnitt: " + target)
        else:
            notes.append("Vorschnitt-FCPXML konnte nicht geschrieben werden.")
    return notes


def run_plain(resolve, job):
    project = resolve.GetProjectManager().GetCurrentProject()
    if project is None:
        raise RuntimeError("Bitte zuerst ein Projekt öffnen.")
    media_pool = project.GetMediaPool()
    files = [entry["path"] for entry in job.get("files", []) if os.path.exists(entry["path"])]
    missing = len(job.get("files", [])) - len(files)
    target = ensure_bin(media_pool, [job.get("bin") or "Falcon Import"])
    media_pool.SetCurrentFolder(target)
    clips = (media_pool.ImportMedia(files) or []) if files else []
    msg = f"'{job.get('bin')}': {len(clips)} importiert"
    if missing:
        msg += f", {missing} Datei(en) nicht gefunden"
    return len(clips), [msg]


def run_project(resolve, job):
    spec = job.get("timeline")
    settings = {}
    if spec:
        settings = {"timelineFrameRate": spec.get("fps") or 24,
                    "timelinePlaybackFrameRate": spec.get("fps") or 24,
                    "timelineResolutionWidth": spec.get("width") or 1080,
                    "timelineResolutionHeight": spec.get("height") or 1920}
    project = open_project(resolve, job["project"], settings)
    media_pool = project.GetMediaPool()
    known = clips_by_path(media_pool.GetRootFolder(), {})

    total, lost, notes = 0, 0, []
    for entry in job.get("bins", []):
        folder = ensure_bin(media_pool, entry["path"])
        imported, missing = import_files(media_pool, folder, [f["path"] for f in entry.get("files", [])], known, move=True)
        total += imported
        lost += missing
    msg = f"Projekt '{project.GetName()}': {total} neu importiert, {len(job.get('bins', []))} Bins"
    if lost:
        msg += f", {lost} Datei(en) nicht gefunden"
    notes.append(msg)

    timeline = None
    if spec:
        timeline, line = build_timeline(resolve, project, media_pool, spec, known)
        notes.append(line)
    try:
        notes += save_copies(resolve, project, timeline, job.get("save") or {})
    except Exception as error:  # the import itself is done; do not report it as failed
        notes.append(f"Sichern fehlgeschlagen: {error}")
    return total, notes


def main():
    resolve = get_resolve()
    if resolve is None:
        print("Falcon: DaVinci Resolve ist nicht erreichbar. Läuft Resolve und ist das externe Scripting aktiv?")
        return

    if not QUEUE:
        print("Falcon: Auftragsordner unbekannt. Bitte den Falcon-Server einmal starten (python3 server.py).")
        return
    jobs = sorted(glob.glob(os.path.join(QUEUE, "*.json")))
    if not jobs:
        print("Falcon: Keine neuen Aufträge.")
        return

    total = 0
    for job_path in jobs:
        try:
            with open(job_path, encoding="utf-8") as f:
                job = json.load(f)
            count, notes = (run_project if job.get("version") == 2 else run_plain)(resolve, job)
            total += count
            for note in notes:
                print("Falcon: " + note)
            where = DONE
        except Exception as error:  # one broken job must not block the rest
            print(f"Falcon: Auftrag {os.path.basename(job_path)} fehlgeschlagen: {error}")
            where = FAILED
        os.makedirs(where, exist_ok=True)
        shutil.move(job_path, os.path.join(where, os.path.basename(job_path)))

    print(f"Falcon: Fertig, insgesamt {total} Clips importiert.")


if __name__ == "__main__":
    main()
