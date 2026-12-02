#!/usr/bin/env python3
"""Owl: einen stummen Film mit Klängen aus der Klangsuche vertonen.

Die Szene liefert eine Liste von Klang-Ereignissen (was, wann, wie laut, wie weit
links und rechts). Ein Plan sagt, mit welcher Frage jede Art von Ereignis beim
Server gesucht wird. Dieses Programm fragt /api/klang, holt die Treffer über /media,
schneidet passende Stücke heraus und mischt sie an die Zeitpunkte der Ereignisse.

  ereignisse.json  [{"kind": "tritt", "art": "hirsch", "source": "…", "at": 1.25,
                     "vol": 0.17, "l": 0.19, "r": 0.2}, …]      (at in Sekunden)
  plan.json        {"klaenge": {"tritt/hirsch": {"frage": "footsteps on leaves", "laenge": 0.3}, …},
                    "bett":    [{"frage": "forest at night", "pegel": 0.5}, …]}
                   Wahlweise je Klang: "ordner" (Hauptordner), "gruppe" (Sekunden, in denen
                   mehrere Ereignisse derselben Quelle als ein Klang gelten), "pegel".

Starten:  .venv/bin/python vertonen.py --film stumm.mp4 --ereignisse e.json --plan plan.json \\
              --server http://127.0.0.1:8765 --ausgabe vertont.mp4

Braucht numpy und FFmpeg. Der Bericht (--ausgabe mit Endung .json daneben) nennt, welche
Aufnahme für welche Frage genommen wurde.
"""
import argparse
import json
import subprocess
import urllib.parse
import urllib.request
import wave
from pathlib import Path

import numpy as np

RATE = 48000
SCHRITT = 480  # 10 ms: Raster für die Lautstärkekurve


def frage_server(server, frage, anzahl=5, ordner="", lib=""):
    felder = {"q": frage, "n": anzahl, **({"ordner": ordner} if ordner else {}), **({"lib": lib} if lib else {})}
    with urllib.request.urlopen(f"{server}/api/klang?{urllib.parse.urlencode(felder)}", timeout=300) as antwort:
        return json.loads(antwort.read())["treffer"]


def lade_stereo(quelle):
    """Eine Datei oder Adresse als Stereo-Signal mit 48 kHz, Form (n, 2)."""
    roh = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", str(quelle), "-map", "0:a:0", "-ac", "2",
                          "-ar", str(RATE), "-f", "f32le", "-"], capture_output=True, timeout=600)
    if roh.returncode or not roh.stdout:
        raise ValueError(roh.stderr.decode("utf-8", "replace").strip()[-160:] or "kein Ton lesbar")
    return np.frombuffer(roh.stdout, dtype=np.float32).reshape(-1, 2)


def lautstaerke(signal):
    """Lautstärke je 10 ms (RMS über beide Kanäle)."""
    n = len(signal) // SCHRITT
    if not n:
        return np.zeros(1, np.float32)
    return np.sqrt((signal[:n * SCHRITT] ** 2).reshape(n, SCHRITT * 2).mean(axis=1))


def lauteste_stellen(signal, laenge, anzahl):
    """Startpunkte (in Samples) der lautesten Stücke dieser Länge, ohne Überlappung, lauteste zuerst."""
    kurve = lautstaerke(signal)
    breite = max(1, int(laenge * RATE / SCHRITT))
    if len(kurve) <= breite:
        return [0]
    summe = np.convolve(kurve ** 2, np.ones(breite), "valid")
    stellen = []
    for _ in range(anzahl):
        i = int(summe.argmax())
        if summe[i] <= 0:
            break
        fenster = kurve[i:i + breite]
        einsatz = int(np.argmax(fenster >= 0.25 * fenster.max()))  # dort, wo der Klang im Stück einsetzt
        stellen.append((i + einsatz) * SCHRITT)
        summe[max(0, i - breite):i + breite] = -1
    return stellen or [0]


def stueck(signal, start, laenge, vorlauf=0.02, blende=0.03):
    """Ein Stück ab kurz vor start, mono, mit weichem Anfang und Ende, auf Spitze 1 gebracht."""
    a = max(0, start - int(vorlauf * RATE))
    mono = signal[a:a + int((laenge + vorlauf) * RATE)].mean(axis=1).copy()
    k = min(int(blende * RATE), len(mono) // 2)
    if k:
        mono[:k] *= np.linspace(0, 1, k)
        mono[-k:] *= np.linspace(1, 0, k)
    spitze = np.abs(mono).max() if len(mono) else 0
    return mono / spitze if spitze > 1e-6 else mono


def bett(signal, dauer):
    """Ein durchgehendes Stück für den Hintergrund: aus der Mitte, wenn nötig wiederholt, ein- und ausgeblendet."""
    n = int(dauer * RATE)
    if len(signal) >= n:
        a = (len(signal) - n) // 2
        teil = signal[a:a + n].copy()
    else:
        teil = np.tile(signal, (n // max(1, len(signal)) + 1, 1))[:n].copy()
    k = int(0.5 * RATE)
    teil[:k] *= np.linspace(0, 1, k)[:, None]
    teil[-k:] *= np.linspace(1, 0, k)[:, None]
    rms = np.sqrt((teil ** 2).mean())
    return teil / rms if rms > 1e-6 else teil


def gruppiere(ereignisse, abstand):
    """Ereignisse derselben Quelle, die dicht aufeinander folgen, zählen als eines (das erste, lauteste Werte)."""
    if not abstand:
        return list(ereignisse)
    ergebnis, letzte = [], {}
    for e in sorted(ereignisse, key=lambda e: e["at"]):
        alt = letzte.get(e["source"])
        if alt is not None and e["at"] - alt["at"] < abstand:
            alt["vol"] = max(alt["vol"], e["vol"])
            continue
        letzte[e["source"]] = dict(e)
        ergebnis.append(letzte[e["source"]])
    return ergebnis


def mische(ereignisse, plan, dauer, hole, melde=print):
    """Baut die Stereomischung. hole(frage, ordner) liefert (treffer, signal) der besten lesbaren Aufnahme."""
    n = int(dauer * RATE)
    spur = np.zeros((n, 2), np.float32)
    bericht = []
    for art, regel in plan.get("klaenge", {}).items():
        kind, _, tier = art.partition("/")
        passend = [e for e in ereignisse if e["kind"] == kind and (not tier or e.get("art") == tier)]
        passend = gruppiere(passend, regel.get("gruppe", 0))
        if not passend:
            continue
        treffer, signal = hole(regel["frage"], regel.get("ordner", ""))
        stellen = lauteste_stellen(signal, regel["laenge"], 8)
        gesetzt = 0
        for i, e in enumerate(passend):
            teil = stueck(signal, stellen[i % len(stellen)], regel["laenge"]) * e["vol"] * regel.get("pegel", 1.0)
            a = int(e["at"] * RATE)
            if a >= n or a + len(teil) <= 0:
                continue
            teil, a = (teil[-a:], 0) if a < 0 else (teil, a)
            teil = teil[:n - a]
            spur[a:a + len(teil), 0] += teil * e["l"]
            spur[a:a + len(teil), 1] += teil * e["r"]
            gesetzt += 1
        bericht.append({"art": art, "frage": regel["frage"], "gesetzt": gesetzt, **treffer})
        melde(f"  {art}: {gesetzt}× „{treffer['name']}“ (Nähe {treffer['naehe']})")
    for regel in plan.get("bett", []):
        treffer, signal = hole(regel["frage"], regel.get("ordner", ""))
        spur += bett(signal, dauer) * regel.get("pegel", 1.0) * 0.012
        bericht.append({"art": "bett", "frage": regel["frage"], **treffer})
        melde(f"  Bett: „{treffer['name']}“ (Nähe {treffer['naehe']})")
    spitze = np.abs(spur).max()
    return (spur * (0.7 / spitze) if spitze > 1e-6 else spur), bericht


def schreibe_wav(pfad, spur):
    with wave.open(str(pfad), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes((np.clip(spur, -1, 1) * 32767).astype("<i2").tobytes())


def main(argumente=None):
    p = argparse.ArgumentParser(description="Einen stummen Film mit Klängen aus der Owl-Klangsuche vertonen.")
    p.add_argument("--film", required=True)
    p.add_argument("--ereignisse", required=True)
    p.add_argument("--plan", required=True)
    p.add_argument("--server", default="http://127.0.0.1:8765")
    p.add_argument("--lib", default="", help="Kennung der Bibliothek, sonst die aktive")
    p.add_argument("--ausgabe", required=True)
    a = p.parse_args(argumente)
    dauer = float(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                                           "-of", "csv=p=0", a.film]))
    ereignisse = json.loads(Path(a.ereignisse).read_text(encoding="utf-8"))
    plan = json.loads(Path(a.plan).read_text(encoding="utf-8"))

    def hole(frage, ordner):
        fehler = ""
        for treffer in frage_server(a.server, frage, 5, ordner, a.lib):
            try:
                return treffer, lade_stereo(a.server + treffer["media"])
            except ValueError as grund:
                fehler = str(grund)
        raise SystemExit(f"Für „{frage}“ kam keine lesbare Aufnahme vom Server. {fehler}")

    print(f"{len(ereignisse)} Ereignisse, {dauer:.1f} s Film")
    spur, bericht = mische(ereignisse, plan, dauer, hole)
    ausgabe = Path(a.ausgabe)
    ton = ausgabe.with_suffix(".wav")
    schreibe_wav(ton, spur)
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", a.film, "-i", str(ton), "-map", "0:v:0", "-map", "1:a:0",
                    "-c:v", "copy", "-c:a", "aac", "-b:a", "256k", "-shortest", str(ausgabe)], check=True)
    ausgabe.with_suffix(".json").write_text(json.dumps(bericht, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"Film: {ausgabe}")


if __name__ == "__main__":
    main()
