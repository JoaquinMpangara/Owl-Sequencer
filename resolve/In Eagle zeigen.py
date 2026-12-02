#!/usr/bin/env python3
"""Falcon Plugin for DaVinci Resolve: jump from a clip to its item in Eagle.

Takes the clip under the playhead (or, failing that, the clips selected in the
Media Pool), reads the Eagle id from the file path inside the .library folder
and opens Eagle on that item. Switches Eagle to the right library first.

Run it from Workspace > Scripts > In Eagle zeigen.

Install: copy this file to
  ~/Library/Application Support/Blackmagic Design/DaVinci Resolve/Fusion/Scripts/Edit/
"""
import json
import os
import re
import subprocess
import time
import urllib.request

EAGLE_API = "http://localhost:41595"
IN_LIBRARY = re.compile(r"^(.*?\.library)/images/([A-Za-z0-9]+)\.info/")


def get_resolve():
    try:
        return bmd.scriptapp("Resolve")  # noqa: F821
    except NameError:
        import sys
        sys.path.append("/Library/Application Support/Blackmagic Design/DaVinci Resolve/Developer/Scripting/Modules")
        import DaVinciResolveScript as dvr
        return dvr.scriptapp("Resolve")


def eagle(route, payload=None):
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(EAGLE_API + route, data=data, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=3) as res:
        return json.load(res)


def switch_library(path):
    """Make Eagle show the library at `path`. Starts nothing; Eagle opens via the link if closed."""
    try:
        current = eagle("/api/library/info")["data"]["library"]["path"]
        if not os.path.samefile(current, path):
            eagle("/api/library/switch", {"libraryPath": path})
            time.sleep(1.5)  # give Eagle a moment to load before the link arrives
    except Exception:
        pass


def selected_paths(project):
    paths = []
    timeline = project.GetCurrentTimeline()
    item = timeline.GetCurrentVideoItem() if timeline else None
    pool_item = item.GetMediaPoolItem() if item else None
    if pool_item:
        paths.append(pool_item.GetClipProperty("File Path"))
    if not paths:
        try:
            for clip in project.GetMediaPool().GetSelectedClips() or []:
                paths.append(clip.GetClipProperty("File Path"))
        except Exception:
            pass
    return [p for p in paths if p]


def main():
    resolve = get_resolve()
    project = resolve.GetProjectManager().GetCurrentProject() if resolve else None
    if project is None:
        print("Falcon: Kein Projekt offen.")
        return
    paths = selected_paths(project)
    if not paths:
        print("Falcon: Kein Clip unter dem Abspielkopf und keiner in der Bin markiert.")
        return
    match = next((m for m in map(IN_LIBRARY.match, paths) if m), None)
    if match is None:
        print("Falcon: Dieser Clip liegt nicht in einer Eagle-Bibliothek: " + paths[0])
        return
    library, item_id = match.groups()
    switch_library(library)
    subprocess.run(["open", "eagle://item/" + item_id], check=False)
    print(f"Falcon: In Eagle geöffnet: {item_id} ({os.path.basename(library)})")


if __name__ == "__main__":
    main()
