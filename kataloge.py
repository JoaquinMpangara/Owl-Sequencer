"""Namen aus Katalogen, die im Quellarchiv neben den Aufnahmen liegen.

Manche Sammlungen tragen nur Kurznamen ("RANGIE~1"). Ihr Katalog nennt den
echten Titel ("Rangierzug 1"). Dieses Modul liest solche Kataloge nur aus dem
Quellordner. Es enthält selbst keine Titel und schreibt nichts.
"""
import glob
import html
import os
import re


def _schluessel(dateiname):
    return re.sub(r"[ .]", "", os.path.splitext(dateiname)[0]).upper()


def _bluebox_katalog(ordner):
    """Liest die HTML-Seiten des BlueBox-Katalogs: {cd: [{schluessel, titel, sekunden}]}."""
    katalog = {}
    for seite in sorted(glob.glob(os.path.join(ordner, "German Blue Box Datei", "Pages", "Cd*.htm"))):
        cd = int(re.search(r"Cd(\d+)", os.path.basename(seite)).group(1))
        text = open(seite, encoding="latin-1").read()
        eintraege = []
        for zeile in re.findall(r"<tr[^>]*>(.*?)</tr>", text, flags=re.S | re.I):
            zellen = [html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", z))).strip()
                      for z in re.findall(r"<td[^>]*>(.*?)</td>", zeile, flags=re.S | re.I)]
            zellen = [z for z in zellen if z and z != "_"]
            i = next((k for k, z in enumerate(zellen) if z.lower().endswith(".wav")), None)
            if i is None:
                continue
            zahlen = [int(z) for z in zellen[:i] if z.isdigit()]
            eintraege.append({"schluessel": _schluessel(zellen[i]), "titel": zellen[-1],
                              "sekunden": zahlen[-2] * 60 + zahlen[-1] if len(zahlen) >= 2 else None})
        katalog[cd] = eintraege
    return katalog


def bluebox(dateien):
    """Ordnet BlueBox-Kurznamen ihren Katalogtiteln zu.

    `dateien` ist eine Liste von (voller_pfad, dauer_in_sekunden). Ein Titel wird
    nur vergeben, wenn Namensanfang und Länge der Aufnahme zu genau einem
    Katalogeintrag passen. Gibt {voller_pfad: titel} zurück.
    """
    je_cd = {}
    for pfad, dauer in dateien:
        m = re.search(r"^(.*/Sammlung BlueBox)/BlueBox (\d\d) [^/]*/([^/]+)\.aiff?$", pfad)
        if m:
            je_cd.setdefault((m.group(1), int(m.group(2))), []).append((m.group(3), dauer or 0, pfad))
    kataloge, namen = {}, {}
    for (ordner, cd), liste in je_cd.items():
        if ordner not in kataloge:
            kataloge[ordner] = _bluebox_katalog(ordner)
        eintraege = kataloge[ordner].get(cd, [])
        frei = set(range(len(eintraege)))
        gruppen = {}  # Katalogeinträge mit gleichem Namensanfang, in Katalogreihenfolge
        for i, e in enumerate(eintraege):
            gruppen.setdefault(e["schluessel"][:6], []).append(i)
        offen, der_reihe_nach = {}, {}
        for name, dauer, pfad in liste:
            kurz = name.split(" ")[0]
            m = re.match(r"^(.{1,6})~(\d+)$", kurz)
            if m:
                passend = {i for i, e in enumerate(eintraege) if e["schluessel"].startswith(m.group(1))
                           and e["sekunden"] is not None and abs(e["sekunden"] - dauer) <= 1.6}
                # "TRAIN~5" ist meist der fünfte Eintrag, der so anfängt
                nummer = int(m.group(2))
                kandidaten = [g[nummer - 1] for anfang, g in gruppen.items()
                              if anfang.startswith(m.group(1)) and len(g) >= nummer]
                if len(kandidaten) == 1:
                    der_reihe_nach[pfad] = kandidaten[0]
            else:
                passend = {i for i, e in enumerate(eintraege) if e["schluessel"] == _schluessel(kurz)}
            offen[pfad] = passend
        # Eindeutige Paare vergeben, dann die Reste neu prüfen, bis sich nichts mehr ändert
        weiter = True
        while weiter:
            weiter = False
            for pfad in list(offen):
                moeglich = offen[pfad] & frei
                if len(moeglich) > 1 and der_reihe_nach.get(pfad) in moeglich:
                    moeglich = {der_reihe_nach[pfad]}  # mehrere gleich lange: die Reihenfolge entscheidet
                if len(moeglich) == 1:
                    i = moeglich.pop()
                    namen[pfad] = eintraege[i]["titel"]
                    frei.discard(i)
                    del offen[pfad]
                    weiter = True
    return namen


def lade(wurzel, dateien):
    """Alle Katalognamen für ein Quellarchiv: {voller_pfad: name}."""
    return bluebox(dateien)
