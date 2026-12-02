#!/usr/bin/env python3
"""Owl: maschinelles Hören für das Hörverzeichnis.

Hört jede Aufnahme aus einem Hörverzeichnis (Name.owl/hoerverzeichnis) an und
speichert je Aufnahme einen Klang-Fingerabdruck. Ton und Text liegen dabei im
selben Zahlenraum: Die Suche nach "violin" findet Aufnahmen, die nach Geige
klingen, egal wie die Datei heißt.

  vektoren.f32   eine Zeile je Aufnahme, in der Reihenfolge von eintraege.jsonl,
                 512 Zahlen (float32), auf Länge 1 gebracht
  meta.json      nennt Modell, Dimension und Anzahl

Anhören:  .venv/bin/python hoeren.py "/Pfad/Name.library"
Suchen:   .venv/bin/python hoeren.py "/Pfad/Name.library" --suche "violin" "car passing by"

Braucht torch, transformers und numpy (liegen in .venv) und FFmpeg. Das Modell
wird beim ersten Start von Hugging Face geladen und danach lokal benutzt.
"""
import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

MODELL = "laion/larger_clap_general"
RATE = 48000          # das Modell erwartet 48 kHz
FENSTER = 10          # Sekunden, die das Modell auf einmal hört
MAX_FENSTER = 3       # lange Aufnahmen: Anfang, Mitte und Ende


def lade_ton(pfad):
    """Eine Datei als Mono-Signal mit 48 kHz. Dekodiert mit FFmpeg, liest nur."""
    roh = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", str(pfad), "-map", "0:a:0", "-ac", "1",
                          "-ar", str(RATE), "-f", "f32le", "-"], capture_output=True, timeout=600)
    if roh.returncode or not roh.stdout:
        raise ValueError(roh.stderr.decode("utf-8", "replace").strip()[-160:] or "kein Ton lesbar")
    return np.frombuffer(roh.stdout, dtype=np.float32)


def fenster(signal, rate=RATE, laenge=FENSTER, hoechstens=MAX_FENSTER):
    """Schneidet aus einem Signal die Stücke, die angehört werden.

    Kurze Aufnahmen ganz, lange an Anfang, Mitte und Ende. So zählt bei einer
    Vorbeifahrt nicht nur das Herankommen.
    """
    n = laenge * rate
    if len(signal) <= n:
        return [signal]
    if len(signal) <= 2 * n:
        return [signal[:n], signal[-n:]]
    starts = np.linspace(0, len(signal) - n, hoechstens).astype(int)
    return [signal[s:s + n] for s in starts]


def normiere(matrix):
    laenge = np.linalg.norm(matrix, axis=-1, keepdims=True)
    return (matrix / np.maximum(laenge, 1e-12)).astype(np.float32)


class Ohr:
    """Das geladene Modell. Macht aus Ton oder Text einen Fingerabdruck."""

    def __init__(self, modell=MODELL, geraet=None):
        import torch
        from transformers import ClapModel, ClapProcessor
        self.torch = torch
        self.geraet = geraet or ("mps" if torch.backends.mps.is_available() else "cpu")
        self.prozessor = ClapProcessor.from_pretrained(modell)
        self.modell = ClapModel.from_pretrained(modell).eval().to(self.geraet)
        self.name = modell

    def ton(self, signal):
        """Fingerabdruck einer Aufnahme: Mittel über ihre Fenster, auf Länge 1 gebracht."""
        stuecke = fenster(signal)
        # Ohne eigene Füll-Angabe: Das Modell wiederholt kurze Klänge dann bis 10 Sekunden. Mit Stille
        # aufgefüllt klingt ein Türschlag für das Modell fast wie nichts.
        eingabe = self.prozessor(audios=stuecke, sampling_rate=RATE, return_tensors="pt")
        with self.torch.no_grad():
            v = self.modell.get_audio_features(**{k: t.to(self.geraet) for k, t in eingabe.items()})
        v = normiere(v.float().cpu().numpy())
        return normiere(v.mean(axis=0, keepdims=True))[0]

    def text(self, texte):
        """Fingerabdrücke für Suchtexte, eine Zeile je Text."""
        eingabe = self.prozessor(text=list(texte), return_tensors="pt", padding=True)
        with self.torch.no_grad():
            v = self.modell.get_text_features(**{k: t.to(self.geraet) for k, t in eingabe.items()})
        return normiere(v.float().cpu().numpy())


def hoertipp_woerter():
    """Die Wörter, zwischen denen die Maschine beim Tipp wählt: alle Merkmale der Benennung."""
    import benennung
    return sorted(set(benennung.MERKMAL.values()) | {m for m, _, _ in benennung._GENAU})


def hoertipps(ohr, matrix, anzahl=3):
    """Was die Maschine in jeder Aufnahme zu hören glaubt: je Zeile [(wort, naehe)], beste zuerst.

    Der Tipp kommt allein aus dem Klang. Namen und Ordner fließen nicht ein.
    """
    woerter = hoertipp_woerter()
    naehe = matrix @ ohr.text([f"the sound of {w.lower()}" for w in woerter]).T
    tipps = []
    for zeile, vektor in zip(naehe, matrix):
        if not vektor.any():  # Aufnahme ohne lesbaren Ton
            tipps.append([])
            continue
        tipps.append([(woerter[i], round(float(zeile[i]), 3)) for i in np.argsort(-zeile)[:anzahl]])
    return tipps


def verzeichnis(bibliothek):
    bibliothek = Path(bibliothek)
    return bibliothek, bibliothek.with_suffix(".owl") / "hoerverzeichnis"


def lies_eintraege(ordner):
    return [json.loads(z) for z in (ordner / "eintraege.jsonl").read_text(encoding="utf-8").splitlines() if z.strip()]


def hoere_an(bibliothek, ohr, melde=print):
    """Füllt vektoren.f32. Schon angehörte Aufnahmen werden nicht noch einmal angehört."""
    bibliothek, ordner = verzeichnis(bibliothek)
    eintraege = lies_eintraege(ordner)
    alt_ids, alt = [], None
    if (ordner / "vektoren.ids.json").exists() and (ordner / "vektoren.f32").exists():
        alt_ids = json.loads((ordner / "vektoren.ids.json").read_text())
        alt = np.fromfile(ordner / "vektoren.f32", dtype=np.float32).reshape(len(alt_ids), -1)
    bekannt = {kennung: alt[i] for i, kennung in enumerate(alt_ids)} if alt is not None else {}

    zeilen, neu, fehler, start = [], 0, [], time.time()
    for i, e in enumerate(eintraege, 1):
        if e["id"] in bekannt:
            zeilen.append(bekannt[e["id"]])
            continue
        try:
            zeilen.append(ohr.ton(lade_ton(bibliothek / e["datei"])))
            neu += 1
        except Exception as grund:
            fehler.append(f"{e['datei']}: {str(grund)[:120]}")
            zeilen.append(None)
        if neu and neu % 100 == 0:
            melde(f"  {i} von {len(eintraege)} · {neu / (time.time() - start):.1f} Aufnahmen/s")
    dimension = next((len(z) for z in zeilen if z is not None), 0)
    matrix = np.stack([z if z is not None else np.zeros(dimension, np.float32) for z in zeilen]) if zeilen \
        else np.zeros((0, 0), np.float32)
    matrix.astype(np.float32).tofile(ordner / "vektoren.f32")
    (ordner / "vektoren.ids.json").write_text(json.dumps([e["id"] for e in eintraege]))
    meta = json.loads((ordner / "meta.json").read_text(encoding="utf-8"))
    if len(eintraege) and dimension:
        # Der Hör-Tipp kommt als eigenes Feld in jede Zeile von eintraege.jsonl
        for e, tipp in zip(eintraege, hoertipps(ohr, matrix)):
            e["gehoert"] = [wort for wort, _ in tipp]
            e["gehoert_naehe"] = [n for _, n in tipp]
        (ordner / "eintraege.jsonl").write_text("".join(json.dumps(e, ensure_ascii=False) + "\n" for e in eintraege),
                                                encoding="utf-8")
        meta["hoertipp"] = ("gehoert: was die Maschine allein am Klang zu hören glaubt, beste zuerst. "
                            "gehoert_naehe: wie nah, höher ist sicherer. Unabhängig von Name und Ordner.")
    meta["vektoren"] = {"datei": "vektoren.f32", "modell": ohr.name, "dimension": int(dimension),
                        "anzahl": len(eintraege), "typ": "float32, zeilenweise, Länge 1",
                        "ohne_ton": sum(1 for z in zeilen if z is None)}
    (ordner / "meta.json").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
    return {"aufnahmen": len(eintraege), "neu": neu, "fehler": fehler, "sekunden": round(time.time() - start, 1)}


def lade_vektoren(bibliothek):
    bibliothek, ordner = verzeichnis(bibliothek)
    eintraege = lies_eintraege(ordner)
    matrix = np.fromfile(ordner / "vektoren.f32", dtype=np.float32).reshape(len(eintraege), -1)
    return eintraege, matrix


def suche(eintraege, matrix, textvektor, anzahl=5):
    """Die Aufnahmen, die einem Suchtext am ähnlichsten klingen: [(aehnlichkeit, eintrag)]."""
    naehe = matrix @ textvektor
    beste = np.argsort(-naehe)[:anzahl]
    return [(float(naehe[i]), eintraege[i]) for i in beste]


def main(argumente=None):
    p = argparse.ArgumentParser(description="Hörverzeichnis mit Klang-Fingerabdrücken füllen oder darin suchen.")
    p.add_argument("bibliothek", help="Die Eagle-Bibliothek, neben der das Hörverzeichnis liegt")
    p.add_argument("--suche", nargs="+", metavar="TEXT", help="Statt anzuhören: nach diesen Texten suchen (englisch)")
    p.add_argument("--anzahl", type=int, default=5)
    a = p.parse_args(argumente)
    if not verzeichnis(a.bibliothek)[1].is_dir():
        sys.exit("Neben dieser Bibliothek liegt kein Hörverzeichnis. Erst einsortieren.py laufen lassen.")
    ohr = Ohr()
    if a.suche:
        eintraege, matrix = lade_vektoren(a.bibliothek)
        for text, vektor in zip(a.suche, ohr.text(a.suche)):
            print(f"\n{text}")
            for naehe, e in suche(eintraege, matrix, vektor, a.anzahl):
                print(f"  {naehe:.2f}  {' / '.join(x for x in e['ordner'] if x)} · {e['name']}")
        return
    ergebnis = hoere_an(a.bibliothek, ohr)
    print(f"Angehört: {ergebnis['neu']} neu von {ergebnis['aufnahmen']}, {len(ergebnis['fehler'])} Fehler, "
          f"{ergebnis['sekunden']} s auf {ohr.geraet}")
    for zeile in ergebnis["fehler"][:10]:
        print("  Fehler:", zeile)


if __name__ == "__main__":
    main()
