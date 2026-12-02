#!/usr/bin/env python3
"""Copy the Falcon scripts into DaVinci Resolve's script folder.

Afterwards they show up in Resolve under Workspace > Scripts. Run this again
after every update of the files in resolve/.

Run:  python3 install_resolve.py
"""
import shutil
from pathlib import Path

SOURCE = Path(__file__).resolve().parent / "resolve"
TARGET = (Path.home() / "Library" / "Application Support" / "Blackmagic Design"
          / "DaVinci Resolve" / "Fusion" / "Scripts" / "Edit")


def main():
    scripts = sorted(SOURCE.glob("*.py"))
    if not scripts:
        print(f"Keine Skripte in {SOURCE} gefunden.")
        return
    TARGET.mkdir(parents=True, exist_ok=True)
    for script in scripts:
        shutil.copy2(script, TARGET / script.name)
        print(f"Installiert: {script.name}")
    print(f"Ziel: {TARGET}")
    print("In Resolve: Workspace > Scripts. Falls die Skripte fehlen, Resolve neu starten.")


if __name__ == "__main__":
    main()
