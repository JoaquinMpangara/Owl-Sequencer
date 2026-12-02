#!/bin/zsh
# Doppelklick im Finder startet den Falcon-Server. Fenster schließen beendet ihn.
cd "$(dirname "$0")" || exit 1
exec python3 server.py
