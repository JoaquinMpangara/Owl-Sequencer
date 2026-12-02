#!/bin/zsh
# Doppelklick im Finder startet den Falcon-Server. Fenster schließen beendet ihn.
cd "$(dirname "$0")" || exit 1
# Mit .venv kann der Server auch nach Klang suchen (/api/klang), ohne läuft alles andere.
[ -x .venv/bin/python ] && exec .venv/bin/python server.py
exec python3 server.py
