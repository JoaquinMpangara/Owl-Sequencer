#!/usr/bin/env python3
"""Owl: ein Soundarchiv lokal einsortieren.

Liest einen Quellordner (nur lesend), gibt jeder Aufnahme einen Namen nach Regel
und einen Zielordner, konvertiert sie in ein einheitliches Format und legt dabei
zwei Verzeichnisse an:

  1. eine Eagle-Bibliothek zum Schneiden mit Falcon: Ordner, Namen, Tags, Notiz
  2. ein Hörverzeichnis für Motion Studio neben der Bibliothek (Name.owl/):
     eintraege.jsonl beschreibt jede Aufnahme, vektoren.f32 hält später den
     Klang-Fingerabdruck je Aufnahme (siehe hoeren.py)

Beispiel:
  python3 einsortieren.py --quelle "/Volumes/Quelle/Archiv" \\
      --ziel "/Volumes/Ziel/SFX.library" --format wav16 --stichprobe 200

Der Lauf lässt sich jederzeit abbrechen und mit demselben Aufruf fortsetzen.
In der Quelle wird nie etwas geschrieben, gelöscht oder umbenannt.
"""
import argparse
import collections
import json
import os
import random
import re
import shutil
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import benennung
import kataloge

AUDIO = (".aif", ".aiff", ".aifc", ".wav", ".flac", ".mp3", ".m4a", ".aac", ".ogg", ".opus")
FORMATE = {  # name: (Endung, FFmpeg-Optionen, Beschreibung)
    "wav16": ("wav", ["-ar", "48000", "-c:a", "pcm_s16le", "-rf64", "auto"], "WAV, 48 kHz, 16 Bit"),
    "wav24": ("wav", ["-ar", "48000", "-c:a", "pcm_s24le", "-rf64", "auto"], "WAV, 48 kHz, 24 Bit"),
    "m4a": ("m4a", ["-ar", "48000", "-c:a", "aac", "-profile:a", "aac_low", "-b:a", "256k", "-movflags", "+faststart"],
            "M4A, 48 kHz, AAC 256 kbit/s"),
}
_TRACK = re.compile(r"^\d{1,3}([-.]\d{1,3})?\s*[-.]?\s+\S")
_ZIFFERN = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"


def neue_id():
    """Eine Kennung im Stil von Eagle: Zeit in Basis 36 plus fünf Zufallszeichen."""
    n, text = int(time.time() * 1000), ""
    while n:
        n, r = divmod(n, 36)
        text = _ZIFFERN[r] + text
    return text + "".join(random.choice(_ZIFFERN) for _ in range(5))


def schreibe_json(pfad, daten):
    """Ersetzt eine JSON-Datei in einem Schritt, damit nie eine halbe Datei liegen bleibt."""
    tmp = Path(str(pfad) + ".owl-tmp")
    tmp.write_text(json.dumps(daten, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, pfad)


def pruefe_orte(quelle, ziel):
    """Die Bibliothek darf nie in der Quelle liegen: dort wird nichts geschrieben."""
    quelle, ziel = Path(quelle).resolve(), Path(ziel).resolve()
    if not quelle.is_dir():
        raise ValueError(f"Quellordner nicht gefunden: {quelle}")
    if ziel.suffix != ".library":
        raise ValueError("Das Ziel muss auf .library enden, zum Beispiel SFX.library.")
    if ziel == quelle or quelle in ziel.parents or ziel in quelle.parents:
        raise ValueError("Das Ziel darf nicht in der Quelle liegen und die Quelle nicht im Ziel.")
    return quelle, ziel


# --- 1. Quelle lesen ---------------------------------------------------------------------------

def finde_dateien(quelle):
    """Alle Audiodateien unter der Quelle als sortierte Liste relativer Pfade."""
    gefunden = []
    for ordner, unterordner, dateien in os.walk(quelle):
        unterordner[:] = sorted(d for d in unterordner if not d.startswith(".") and not d.endswith(".library"))
        for datei in dateien:
            if datei.lower().endswith(AUDIO) and not datei.startswith("."):
                gefunden.append(os.path.relpath(os.path.join(ordner, datei), quelle))
    return sorted(gefunden)


def lies_kopfdaten(pfad):
    """Eingebettete Angaben und Tonformat einer Datei, über ffprobe. Liest nur."""
    antwort = subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(pfad)],
                             capture_output=True, timeout=120)
    daten = json.loads(antwort.stdout or b"{}")
    ton = next((s for s in daten.get("streams", []) if s.get("codec_type") == "audio"), None)
    if ton is None:
        raise ValueError("keine Tonspur")
    tags = {k.lower(): v for k, v in daten.get("format", {}).get("tags", {}).items()}
    return {"titel": tags.get("title", ""), "album": tags.get("album", ""), "genre": tags.get("genre", ""),
            "dauer": round(float(daten["format"].get("duration") or 0), 3), "kanaele": int(ton.get("channels") or 0),
            "rate": int(ton.get("sample_rate") or 0),
            "bits": int(ton.get("bits_per_sample") or ton.get("bits_per_raw_sample") or 0)}


def lies_quelle(quelle, dateien, zwischenspeicher, arbeiter=8, melde=print):
    """Kopfdaten aller Dateien. Schon gelesene kommen aus dem Zwischenspeicher (Pfad, Größe, Änderungszeit)."""
    bekannt = {}
    if zwischenspeicher.exists():
        for zeile in zwischenspeicher.read_text(encoding="utf-8").splitlines():
            e = json.loads(zeile)
            bekannt[(e["pfad"], e["groesse"], e["geaendert"])] = e

    def lies(rel):
        voll = Path(quelle) / rel
        st = voll.stat()
        schluessel = (rel, st.st_size, int(st.st_mtime))
        if schluessel in bekannt:
            return bekannt[schluessel], False
        eintrag = {"pfad": rel, "groesse": st.st_size, "geaendert": int(st.st_mtime)}
        try:
            eintrag.update(lies_kopfdaten(voll))
        except Exception as fehler:
            eintrag["fehler"] = str(fehler)[:120]
        return eintrag, True

    eintraege, neu = [], 0
    with ThreadPoolExecutor(arbeiter) as pool, open(zwischenspeicher, "a", encoding="utf-8") as datei:
        for i, (eintrag, frisch) in enumerate(pool.map(lies, dateien), 1):
            eintraege.append(eintrag)
            if frisch:
                neu += 1
                datei.write(json.dumps(eintrag, ensure_ascii=False) + "\n")
            if i % 2000 == 0:
                melde(f"  gelesen: {i} von {len(dateien)}")
    return eintraege


# --- 2. Plan: Name und Ordner für jede Datei ------------------------------------------------------

def dateiname(name):
    """Ein Name, der als Dateiname taugt: ohne Schrägstrich und Doppelpunkt, nicht zu lang."""
    name = re.sub(r"[/\\:]", "-", name)
    name = re.sub(r"[\x00-\x1f]", " ", name).strip(" .")
    while len(name.encode("utf-8")) > 200:
        name = name[:-1]
    return name or "Ohne Namen"


def plane(quelle, eintraege):
    """Vergibt Zielordner, Regelname, Tags und laufende Nummer. Fasst keine Datei an."""
    quelle = str(quelle)
    lesbar = [e for e in eintraege if "fehler" not in e]
    katalog = kataloge.lade(quelle, [(os.path.join(quelle, e["pfad"]), e.get("dauer", 0)) for e in lesbar])
    je_ordner = collections.defaultdict(list)
    for e in lesbar:
        je_ordner[os.path.dirname(e["pfad"])].append(e)
    plan = []
    for ordner, liste in je_ordner.items():
        nummeriert = sum(1 for e in liste if _TRACK.match(os.path.basename(e["pfad"]))) >= 0.6 * len(liste)
        for e in liste:
            r = benennung.einordnen(os.path.basename(e["pfad"]), ordner, e.get("titel", ""), e.get("album", ""),
                                    e.get("genre", ""), nummeriert, katalog.get(os.path.join(quelle, e["pfad"]), ""))
            kanaele = e.get("kanaele", 0)
            tags = [r["merkmal"], r["handlung"], *r["umgebung"], *r["tags"],
                    {1: "Mono", 2: "Stereo"}.get(kanaele, f"{kanaele} Kanäle" if kanaele else "")]
            plan.append({"quelle": e["pfad"], "haupt": r["haupt"], "unter": r["unter"], "regelname": r["name"],
                         "original": r["original"], "stuetze": r["stuetze"], "namensart": r["namensart"],
                         "merkmal": r["merkmal"], "handlung": r["handlung"], "umgebung": r["umgebung"],
                         "tags": list(dict.fromkeys(t for t in tags if t)), "dauer": e.get("dauer", 0),
                         "kanaele": kanaele, "rate": e.get("rate", 0), "bits": e.get("bits", 0)})
    # laufende Nummer je Zielordner; Gleiches steht nebeneinander
    je_ziel = collections.defaultdict(list)
    for p in plan:
        je_ziel[(p["haupt"], p["unter"])].append(p)
    for liste in je_ziel.values():
        liste.sort(key=lambda p: (p["regelname"].lower(), p["quelle"]))
        for nr, p in enumerate(liste, 1):
            p["nummer"] = nr
            p["name"] = dateiname(f"{nr}. {p['regelname']}")
    plan.sort(key=lambda p: (p["haupt"], p["unter"], p["nummer"]))
    return plan


# --- 3. Eagle-Bibliothek ------------------------------------------------------------------------

class Bibliothek:
    """Schreibt eine Eagle-Bibliothek im Format von Eagle 4. Nur für Bibliotheken,
    die Eagle gerade nicht geöffnet hat."""

    def __init__(self, pfad):
        self.pfad = Path(pfad)
        self.sperre = threading.Lock()
        (self.pfad / "images").mkdir(parents=True, exist_ok=True)
        for name, inhalt in (("actions.json", []), ("saved-filters.json", []),
                             ("tags.json", {"historyTags": [], "starredTags": []}), ("mtime.json", {})):
            if not (self.pfad / name).exists():
                schreibe_json(self.pfad / name, inhalt)
        meta = self.pfad / "metadata.json"
        if meta.exists():
            self.meta = json.loads(meta.read_text(encoding="utf-8"))
        else:
            self.meta = {"applicationVersion": "4.0.0", "folders": [], "smartFolders": [], "quickAccess": [],
                         "tagsGroups": [], "modificationTime": int(time.time() * 1000)}
            schreibe_json(meta, self.meta)
        self.mtime = json.loads((self.pfad / "mtime.json").read_text(encoding="utf-8"))

    def _knoten(self, liste, name):
        for k in liste:
            if k["name"] == name:
                return k
        jetzt = int(time.time() * 1000)
        k = {"id": neue_id(), "name": name, "description": "", "children": [], "modificationTime": jetzt,
             "tags": [], "password": "", "passwordTips": ""}
        liste.append(k)
        return k

    def ordner(self, haupt, unter):
        """Die Kennung des Zielordners; fehlende Ordner entstehen dabei."""
        with self.sperre:
            knoten = self._knoten(self.meta["folders"], haupt)
            if unter:
                knoten = self._knoten(knoten["children"], unter)
            return knoten["id"]

    def lege_ab(self, datei, name, endung, ordner_id, tags, notiz, dauer):
        """Verschiebt eine fertige Datei als neues Element in die Bibliothek. Gibt (id, pfad) zurück."""
        kennung = neue_id()
        info = self.pfad / "images" / f"{kennung}.info"
        info.mkdir()
        ziel = info / f"{name}.{endung}"
        shutil.move(str(datei), str(ziel))
        jetzt = int(time.time() * 1000)
        schreibe_json(info / "metadata.json", {
            "id": kennung, "name": name, "size": ziel.stat().st_size, "btime": jetzt, "mtime": jetzt, "ext": endung,
            "tags": tags, "folders": [ordner_id], "isDeleted": False, "url": "", "annotation": notiz,
            "modificationTime": jetzt, "duration": dauer, "lastModified": jetzt})
        with self.sperre:
            self.mtime[kennung] = jetzt
        return kennung, ziel

    def sichere(self):
        """Schreibt Ordnerbaum, Tagliste und Änderungsindex. Nach jedem Block und am Ende."""
        with self.sperre:
            self.meta["modificationTime"] = int(time.time() * 1000)
            schreibe_json(self.pfad / "metadata.json", self.meta)
            self.mtime["all"] = len([k for k in self.mtime if k != "all"])
            schreibe_json(self.pfad / "mtime.json", self.mtime)


# --- 4. Konvertieren und ablegen -------------------------------------------------------------------

def bwf_beschreibung(eintrag, ordner):
    """Der Text für das BWF-Feld Description: Name, Ordner, Tags und Originalname, höchstens 256 Bytes."""
    text = f"{eintrag['name']} | {ordner} | {', '.join(eintrag['tags'])} | Original: {eintrag['original']}"
    while len(text.encode("utf-8")) > 256:
        text = text[:-1]
    return text


def konvertiere(quelldatei, zieldatei, fmt, eintrag):
    """Wandelt eine Datei ins Zielformat. Name und Herkunft stehen danach auch in der Datei selbst."""
    endung, optionen, _ = FORMATE[fmt]
    ordner = f"{eintrag['haupt']} / {eintrag['unter']}".strip(" /")
    angaben = {"title": eintrag["name"], "comment": f"Original: {eintrag['original']} | Quelle: {eintrag['quelle']}",
               "genre": ordner, "album": " · ".join(eintrag["tags"][-3:-1])}
    befehl = ["ffmpeg", "-nostdin", "-v", "error", "-xerror", "-y", "-i", str(quelldatei), "-map", "0:a:0",
              "-map_metadata", "-1", "-map_chapters", "-1"]
    if endung == "wav":
        # BWF: der bext-Block, den Schnittprogramme und Sounddatenbanken lesen. Die Beschreibung fasst
        # höchstens 256 Zeichen. Die INFO-Angaben oben bleiben daneben für alle anderen Programme.
        jetzt = time.localtime()
        del angaben["comment"]  # sonst überdeckt der INFO-Kommentar beim Lesen die BWF-Beschreibung
        angaben.update({"description": bwf_beschreibung(eintrag, ordner), "originator": "Owl Sequencer",
                        "originator_reference": eintrag["quelle"][-32:],
                        "origination_date": time.strftime("%Y-%m-%d", jetzt),
                        "origination_time": time.strftime("%H:%M:%S", jetzt)})
        optionen = optionen + ["-write_bext", "1"]
    for schluessel, wert in angaben.items():
        befehl += ["-metadata", f"{schluessel}={wert}"]
    ergebnis = subprocess.run(befehl + optionen + [str(zieldatei)], stderr=subprocess.PIPE, timeout=3600)
    if ergebnis.returncode or not zieldatei.is_file() or not zieldatei.stat().st_size:
        raise ValueError(ergebnis.stderr.decode("utf-8", "replace").strip()[-200:] or "Konvertierung fehlgeschlagen")


def fuehre_aus(quelle, ziel, plan, fmt, arbeiter=6, melde=print):
    """Konvertiert alle geplanten Dateien, die noch nicht fertig sind, und legt sie ab."""
    quelle, ziel = pruefe_orte(quelle, ziel)
    owl = ziel.with_suffix(".owl")
    (owl / "arbeit").mkdir(parents=True, exist_ok=True)
    fertig_datei = owl / "fertig.jsonl"
    fertig = set()
    if fertig_datei.exists():
        fertig = {json.loads(z)["quelle"] for z in fertig_datei.read_text(encoding="utf-8").splitlines() if z.strip()}
    offen = [p for p in plan if p["quelle"] not in fertig]
    bibliothek = Bibliothek(ziel)
    endung = FORMATE[fmt][0]
    schreibsperre = threading.Lock()
    zaehler = collections.Counter()

    def eine(p):
        arbeit = owl / "arbeit" / f"{neue_id()}.{endung}"
        try:
            konvertiere(quelle / p["quelle"], arbeit, fmt, p)
            notiz = f"Original: {p['original']}\nQuelle: {p['quelle']}\nZuordnung: {p['stuetze']}"
            kennung, abgelegt = bibliothek.lege_ab(arbeit, p["name"], endung, bibliothek.ordner(p["haupt"], p["unter"]),
                                                   p["tags"], notiz, p["dauer"])
            zeile = {"id": kennung, "quelle": p["quelle"], "datei": str(abgelegt.relative_to(ziel)), "name": p["name"],
                     "ordner": [p["haupt"], p["unter"]], "merkmal": p["merkmal"], "handlung": p["handlung"],
                     "umgebung": p["umgebung"], "tags": p["tags"], "dauer": p["dauer"], "kanaele": p["kanaele"],
                     "original": p["original"], "stuetze": p["stuetze"]}
            with schreibsperre, open(fertig_datei, "a", encoding="utf-8") as f:
                f.write(json.dumps(zeile, ensure_ascii=False) + "\n")
            return None
        except Exception as fehler:
            arbeit.unlink(missing_ok=True)
            return f"{p['quelle']}: {str(fehler)[:160]}"

    start = time.time()
    with ThreadPoolExecutor(arbeiter) as pool:
        for i, fehler in enumerate(pool.map(eine, offen), 1):
            zaehler["fehler" if fehler else "ok"] += 1
            if fehler:
                with open(owl / "fehler.txt", "a", encoding="utf-8") as f:
                    f.write(fehler + "\n")
            if i % 200 == 0:
                bibliothek.sichere()
                melde(f"  {i} von {len(offen)} · {i / (time.time() - start):.1f} Dateien/s")
    bibliothek.sichere()
    shutil.rmtree(owl / "arbeit", ignore_errors=True)
    schreibe_hoerverzeichnis(owl, fmt)
    return {"geplant": len(plan), "schon_fertig": len(plan) - len(offen), "neu": zaehler["ok"],
            "fehler": zaehler["fehler"], "sekunden": round(time.time() - start, 1)}


def schreibe_hoerverzeichnis(owl, fmt):
    """Das Verzeichnis für Motion Studio: eine Zeile je Aufnahme, in fester Reihenfolge.

    Die Zeilennummer ist zugleich die Zeile in vektoren.f32, die hoeren.py später füllt.
    """
    ordner = owl / "hoerverzeichnis"
    ordner.mkdir(exist_ok=True)
    zeilen = [z for z in (owl / "fertig.jsonl").read_text(encoding="utf-8").splitlines() if z.strip()]
    (ordner / "eintraege.jsonl").write_text("\n".join(zeilen) + ("\n" if zeilen else ""), encoding="utf-8")
    meta_pfad = ordner / "meta.json"
    meta = json.loads(meta_pfad.read_text(encoding="utf-8")) if meta_pfad.exists() else {}
    meta.update({"version": 1, "eintraege": len(zeilen), "format": FORMATE[fmt][2],
                 "felder": "id, datei (relativ zur Bibliothek), name, ordner, merkmal, handlung, umgebung, tags, dauer, kanaele"})
    meta.setdefault("vektoren", None)  # trägt hoeren.py ein: Modell, Dimension, Anzahl
    schreibe_json(meta_pfad, meta)


# --- Aufruf ------------------------------------------------------------------------------------

def main(argumente=None):
    p = argparse.ArgumentParser(description="Soundarchiv einsortieren: benennen, konvertieren, zwei Verzeichnisse anlegen.")
    p.add_argument("--quelle", required=True, help="Ordner mit dem Archiv. Wird nur gelesen.")
    p.add_argument("--ziel", required=True, help="Neue Eagle-Bibliothek, z. B. /Volumes/Platte/SFX.library")
    p.add_argument("--format", choices=FORMATE, default="wav16", help="Zielformat, Standard: wav16")
    p.add_argument("--stichprobe", type=int, default=0, help="Nur so viele Dateien, gleichmäßig über alle Ordner")
    p.add_argument("--nur-plan", action="store_true", help="Nur planen und plan.json schreiben, nichts konvertieren")
    p.add_argument("--arbeiter", type=int, default=6, help="Wie viele Dateien gleichzeitig konvertiert werden")
    a = p.parse_args(argumente)
    quelle, ziel = pruefe_orte(a.quelle, a.ziel)
    for werkzeug in ("ffmpeg", "ffprobe"):
        if not shutil.which(werkzeug):
            sys.exit(f"{werkzeug} fehlt. Bitte FFmpeg installieren.")
    owl = ziel.with_suffix(".owl")
    owl.mkdir(parents=True, exist_ok=True)

    print(f"Quelle (nur lesen): {quelle}\nZiel: {ziel}\nFormat: {FORMATE[a.format][2]}")
    dateien = finde_dateien(quelle)
    if a.stichprobe and a.stichprobe < len(dateien):
        schritt = len(dateien) / a.stichprobe
        dateien = [dateien[int(i * schritt)] for i in range(a.stichprobe)]
    print(f"{len(dateien)} Audiodateien. Lese Kopfdaten …")
    eintraege = lies_quelle(quelle, dateien, owl / "quelle.jsonl")
    plan = plane(quelle, eintraege)
    schreibe_json(owl / "plan.json", plan)
    stuetzen = collections.Counter(e["stuetze"] for e in plan)
    print(f"Plan: {len(plan)} Dateien in {len({(e['haupt'], e['unter']) for e in plan})} Ordnern · "
          f"Experimentell: {stuetzen['keine']} · nicht lesbar: {len(eintraege) - len(plan)}")
    if a.nur_plan:
        print(f"Nur geplant. Plan liegt in {owl / 'plan.json'}")
        return
    ergebnis = fuehre_aus(quelle, ziel, plan, a.format, a.arbeiter)
    print(f"Fertig: {ergebnis['neu']} neu, {ergebnis['schon_fertig']} waren schon da, {ergebnis['fehler']} Fehler, "
          f"{ergebnis['sekunden']} s\nBibliothek: {ziel}\nHörverzeichnis: {owl / 'hoerverzeichnis'}")


if __name__ == "__main__":
    main()
