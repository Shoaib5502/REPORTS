#!/usr/bin/env bash
# Single-command launcher (Mac/Linux):
#   bash start.sh            -> setup (first run) + full pipeline + API/scheduler resident
#   bash start.sh --once     -> setup + pipeline once, then exit
set -euo pipefail
cd "$(dirname "$0")"

if [ ! -d .venv ]; then
  echo "[start] Creating virtualenv and installing dependencies (first run only)..."
  python3 -m venv .venv
  .venv/bin/pip install --quiet --upgrade pip
  .venv/bin/pip install -r requirements.txt
fi

if [ ! -f .env ]; then
  echo "[start] No .env found - creating one from .env.example comments."
  echo "# Local SQLite demo mode (no Docker/Postgres needed). Uncomment DATABASE_URL for PostgreSQL." > .env
  echo "REPORT_TIME=20:00" >> .env
  echo "TIMEZONE=Asia/Kolkata" >> .env
  echo "WHATSAPP_MODE=disabled" >> .env
fi

if [ "${1:-}" = "--once" ]; then
  exec .venv/bin/python scripts/run_all.py
else
  exec .venv/bin/python scripts/run_all.py --serve
fi
