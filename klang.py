"""Owl: Klangsuche für den Server. Aus einem Wort werden die Aufnahmen, die danach klingen.

Das ist der Anschluss für Motion Studio: Die Engine fragt "violin" und bekommt die
ähnlichsten Aufnahmen aus dem Hörverzeichnis einer Bibliothek (Name.owl/hoerverzeichnis,
gefüllt von einsortieren.py und hoeren.py).

Braucht numpy, torch und transformers. Die liegen in .venv, der Server muss also mit
.venv/bin/python laufen. Ohne sie meldet die Suche das, der Rest des Servers läuft weiter.
Das Modell wird erst bei der ersten Frage geladen und bleibt dann im Speicher.
"""
import json
import threading
from pathlib import Path

FELDER = ("id", "name", "ordner", "merkmal", "handlung", "umgebung", "tags", "dauer", "kanaele", "gehoert")
HOECHSTENS = 100

_lock = threading.Lock()
_ohr = None
_verzeichnisse = {}   # Pfad der Bibliothek -> (Stempel, Einträge, Matrix)
_texte = {}           # Suchtext -> Fingerabdruck


class NichtBereit(ValueError):
    """Die Suche kann nicht antworten: Modell oder Hörverzeichnis fehlt."""


def _hoeren():
    try:
        import hoeren
    except ImportError as grund:
        raise NichtBereit("Die Klangsuche braucht numpy, torch und transformers. "
                          "Den Server mit .venv/bin/python starten.") from grund
    return hoeren


def lade(bibliothek):
    """Einträge und Fingerabdrücke einer Bibliothek. Neu gelesen wird nur, wenn sich die Dateien ändern."""
    hoeren = _hoeren()
    ordner = hoeren.verzeichnis(bibliothek)[1]
    dateien = [ordner / "vektoren.f32", ordner / "eintraege.jsonl"]
    if not all(d.is_file() for d in dateien):
        raise NichtBereit(f"{Path(bibliothek).name} hat kein Hörverzeichnis mit Fingerabdrücken. "
                          "Erst einsortieren.py und hoeren.py laufen lassen.")
    stempel = tuple((d.stat().st_mtime_ns, d.stat().st_size) for d in dateien)
    alt = _verzeichnisse.get(str(bibliothek))
    if alt and alt[0] == stempel:
        return alt[1], alt[2]
    eintraege, matrix = hoeren.lade_vektoren(bibliothek)
    _verzeichnisse[str(bibliothek)] = (stempel, eintraege, matrix)
    return eintraege, matrix


def _textvektor(text, ohr):
    global _ohr
    if ohr is None:
        if text in _texte:
            return _texte[text]
        if _ohr is None:
            _ohr = _hoeren().Ohr()
        ohr = _ohr
    vektor = ohr.text([text])[0]
    if ohr is _ohr:
        _texte[text] = vektor
    return vektor


def suche(bibliothek, text, anzahl=10, ordner="", ohr=None):
    """Die Aufnahmen, die am ehesten nach dem Text klingen, beste zuerst.

    text    englisch, z. B. "violin" oder "car passing by"
    ordner  nur in diesem Hauptordner suchen, z. B. "Tiere"
    Jeder Treffer trägt naehe (höher ist ähnlicher) und die Felder aus dem Hörverzeichnis.
    """
    text = " ".join(str(text or "").split())
    if not text:
        raise ValueError("Suchtext fehlt.")
    anzahl = max(1, min(int(anzahl or 10), HOECHSTENS))
    with _lock:  # ein Modell, eine Frage zur Zeit
        eintraege, matrix = lade(bibliothek)
        if not len(eintraege):
            return []
        naehe = matrix @ _textvektor(text, ohr)
    treffer = []
    for i in (-naehe).argsort():
        e = eintraege[i]
        if not matrix[i].any() or (ordner and (e.get("ordner") or [""])[0] != ordner):
            continue  # ohne lesbaren Ton oder im falschen Ordner
        treffer.append({**{f: e[f] for f in FELDER if f in e}, "naehe": round(float(naehe[i]), 3)})
        if len(treffer) == anzahl:
            break
    return treffer


def vokabeln(bibliothek):
    """Das Klangwissen als Vokabeln für den Wissensschatz: [[Name, Erklärung, Verweise], …]."""
    datei = Path(bibliothek).with_suffix(".owl") / "hoerverzeichnis" / "vokabeln.json"
    if not datei.is_file():
        raise NichtBereit(f"{Path(bibliothek).name} hat noch keine Klang-Vokabeln. Erst vokabular.py laufen lassen.")
    return json.loads(datei.read_text(encoding="utf-8"))
