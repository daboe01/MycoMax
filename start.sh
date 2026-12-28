#!/bin/bash
# Richtet beim ersten Aufruf alles ein und startet danach nur noch den Server.
set -euo pipefail
cd "$(dirname "$0")"
PORT="${PORT:-8765}"
export DATABASE_URL="${DATABASE_URL:-postgresql://localhost/mykoabgleich}"
export PATH="$PATH:/opt/homebrew/bin:/usr/local/bin:/Applications/Postgres.app/Contents/Versions/latest/bin"
for d in /opt/homebrew/opt/postgresql@*/bin /usr/local/opt/postgresql@*/bin; do [ -d "$d" ] && PATH="$PATH:$d"; done

if [ ! -x .venv/bin/python ]; then
  PY=""
  for p in python3.13 python3.12 python3.14 python3.11 python3.10 python3; do
    if command -v "$p" >/dev/null && "$p" -c 'import sys; sys.exit(sys.version_info < (3,10))'; then PY="$p"; break; fi
  done
  [ -n "$PY" ] || { echo "Python 3.10 oder neuer fehlt. Installieren mit: brew install python@3.13"; exit 1; }
  echo "Richte die Python-Umgebung ein ..."
  "$PY" -m venv .venv
fi
if ! cmp -s requirements.txt .venv/requirements.done; then
  .venv/bin/python -m pip install --quiet --upgrade pip
  .venv/bin/python -m pip install --quiet -r requirements.txt
  cp requirements.txt .venv/requirements.done
fi

.venv/bin/python - <<'PY'
import os, sys
import psycopg
from psycopg import conninfo, sql
url = os.environ["DATABASE_URL"]
try:
    psycopg.connect(url, connect_timeout=5).close()
except psycopg.OperationalError as e:
    info = conninfo.conninfo_to_dict(url)
    name = info.pop("dbname", "mykoabgleich")
    try:
        with psycopg.connect(**info, dbname="postgres", autocommit=True, connect_timeout=5) as c:
            if c.execute("SELECT 1 FROM pg_database WHERE datname=%s", (name,)).fetchone():
                raise e
            c.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
            print(f"Datenbank {name} angelegt.")
    except psycopg.Error as e2:
        sys.exit(f"Postgres ist nicht erreichbar oder verweigert den Zugriff:\n  {e2}\n"
                 "Läuft Postgres? Andere Zugangsdaten so angeben:\n"
                 "  DATABASE_URL=postgresql://benutzer:passwort@localhost/mykoabgleich ./start.sh")
PY

if command -v lsof >/dev/null && lsof -nP -iTCP:"$PORT" -sTCP:LISTEN >/dev/null 2>&1; then
  echo "Port $PORT ist schon belegt. Läuft die App bereits? Dann einfach http://localhost:$PORT öffnen."
  echo "Sonst mit anderem Port starten: PORT=8766 bash start.sh"
  exit 1
fi
echo "Mykoabgleich läuft auf http://localhost:$PORT  (Beenden mit Ctrl+C)"
if [ -z "${NO_OPEN:-}" ] && command -v open >/dev/null; then (sleep 2; open "http://localhost:$PORT") & fi
exec .venv/bin/python -m uvicorn app.main:app --host "${HOST:-127.0.0.1}" --port "$PORT" --log-level warning
