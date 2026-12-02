#!/usr/bin/env python3
"""Owl: das Klangwissen als Vokabeln für den Wissensschatz von Motion Studio.

Aus dem Hörverzeichnis wird je Merkmal ("Owl", "Door", "Thunder") eine Vokabel im
Format des Wissensschatzes: [Name, Erklärung, Verweise]. Die Erklärung sagt, wie viele
Aufnahmen es gibt, wo sie liegen, was darin geschieht und was die Maschine darin hört.
Die Verweise nennen die Merkmale, die am ähnlichsten klingen (aus den Fingerabdrücken).

Die Vokabeln nennen keine einzelnen Aufnahmen. Sie liegen in
Name.owl/hoerverzeichnis/vokabeln.json, der Server gibt sie unter /api/klang/vokabeln aus.

Starten:  .venv/bin/python vokabular.py "/Pfad/Name.library"
"""
import collections
import json
import sys
from pathlib import Path

import numpy as np

import hoeren

VORSATZ = "Klang: "
MINDESTENS = 5            # seltenere Merkmale sind meist Eigennamen einzelner Sammlungen
OHNE_HAUPTORDNER = {"Filmton", "Experimentell"}


def _haeufig(werte, anzahl=3):
    return [w for w, _ in collections.Counter(w for w in werte if w).most_common(anzahl)]


def baue(eintraege, matrix, verwandte=4):
    """Die Vokabeln als Liste [Name, Erklärung, Verweise], nach Name sortiert."""
    gruppen = collections.defaultdict(list)
    for i, e in enumerate(eintraege):
        if e.get("merkmal") and (e.get("ordner") or [""])[0] not in OHNE_HAUPTORDNER:
            gruppen[e["merkmal"]].append(i)
    gruppen = {m: zeilen for m, zeilen in gruppen.items() if len(zeilen) >= MINDESTENS}
    namen = sorted(gruppen)
    mitte = hoeren.normiere(np.stack([matrix[gruppen[m]].mean(axis=0) for m in namen])) if namen else None
    vokabeln = []
    for k, merkmal in enumerate(namen):
        teil = [eintraege[i] for i in gruppen[merkmal]]
        ordner = _haeufig([" / ".join(x for x in e["ordner"] if x) for e in teil], 2)
        saetze = [f"Geräusch aus der Klangbibliothek: {len(teil)} Aufnahmen, meist im Ordner {' oder '.join(ordner)}."]
        handlung = _haeufig([e.get("handlung") for e in teil])
        if handlung:
            saetze.append(f"Häufige Handlungen: {', '.join(handlung)}.")
        umgebung = _haeufig([u for e in teil for u in e.get("umgebung") or []])
        if umgebung:
            saetze.append(f"Häufige Umgebungen: {', '.join(umgebung)}.")
        gehoert = _haeufig([(e.get("gehoert") or [""])[0] for e in teil])
        if gehoert:
            saetze.append(f"Die Maschine hört darin am häufigsten: {', '.join(gehoert)}.")
        saetze.append(f"Suchwort für die Klangsuche: {merkmal.lower()}.")
        naehe = mitte @ mitte[k]
        naehe[k] = -1
        aehnlich = [namen[i] for i in np.argsort(-naehe)[:verwandte] if naehe[i] > 0]
        vokabeln.append([VORSATZ + merkmal, " ".join(saetze), ", ".join(VORSATZ + a for a in aehnlich)])
    return vokabeln


def schreibe(bibliothek):
    eintraege, matrix = hoeren.lade_vektoren(bibliothek)
    vokabeln = baue(eintraege, matrix)
    ziel = hoeren.verzeichnis(bibliothek)[1] / "vokabeln.json"
    ziel.write_text("[\n" + ",\n".join(json.dumps(v, ensure_ascii=False) for v in vokabeln) + "\n]\n", encoding="utf-8")
    return ziel, len(vokabeln)


def lies(bibliothek):
    """Die gespeicherten Vokabeln einer Bibliothek, oder None."""
    datei = Path(bibliothek).with_suffix(".owl") / "hoerverzeichnis" / "vokabeln.json"
    return json.loads(datei.read_text(encoding="utf-8")) if datei.is_file() else None


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    ort, anzahl = schreibe(sys.argv[1])
    print(f"{anzahl} Vokabeln: {ort}")
