#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT"

if [[ ! -x .venv/bin/python ]]; then
  python3 -m venv .venv
fi

if ! .venv/bin/python -c 'import paho.mqtt, dotenv' >/dev/null 2>&1; then
  .venv/bin/python -m pip install -r requirements.txt
fi

source .venv/bin/activate

DRY_RUN=0
INTERACTIVE=0
PREV=""

for arg in "$@"; do
  if [[ "$arg" == "--dry-run" ]]; then
    DRY_RUN=1
  fi
  if [[ "$arg" == "--interactive" ]]; then
    INTERACTIVE=1
  fi
  if [[ "$PREV" == "--log-path" ]]; then
    LOG_FILE="$arg"
  fi
  case "$arg" in
    --log-path=*) LOG_FILE="${arg#--log-path=}" ;;
  esac
  PREV="$arg"
done

if [[ -t 0 && $# -eq 0 ]]; then
  INTERACTIVE=1
fi

LOG_FILE="${LOG_FILE:-evidence/logs/demo.log}"
if [[ -f .env && "${LOG_FILE:-}" == "evidence/logs/demo.log" ]]; then
  ENV_LOG="$(.venv/bin/python - <<'PY'
import os
from dotenv import load_dotenv

load_dotenv(dotenv_path=".env")
print(os.getenv("LOG_PATH", "evidence/logs/demo.log"))
PY
)"
  if [[ -n "$ENV_LOG" ]]; then
    LOG_FILE="$ENV_LOG"
  fi
fi

open_log_terminal() {
  local log_file="$1"
  mkdir -p "$(dirname "$log_file")"
  touch "$log_file"
  [[ -t 1 ]] || return 0
  if [[ "$(uname -s)" == "Darwin" ]] && command -v osascript >/dev/null 2>&1; then
    osascript - "$ROOT" "$log_file" <<'APPLESCRIPT' >/dev/null 2>&1 &
on run argv
  set rootPath to item 1 of argv
  set logPath to item 2 of argv
  set cmd to "cd " & quoted form of rootPath & " && tail -n 200 -f " & quoted form of logPath
  tell application "Terminal"
    do script cmd
    activate
  end tell
end run
APPLESCRIPT
    return 0
  fi
  if command -v gnome-terminal >/dev/null 2>&1; then
    gnome-terminal -- bash -lc "tail -n 200 -f $(printf '%q' "$log_file")" >/dev/null 2>&1 &
    return 0
  fi
  if command -v xterm >/dev/null 2>&1; then
    xterm -e tail -n 200 -f "$log_file" >/dev/null 2>&1 &
  fi
}

if (( DRY_RUN == 0 )); then
  if [[ ! -f .env ]]; then
    cp .env.example .env
    echo "Created .env from template; add TB_TOKEN_NUWAKOT_NODE/RASUWA_NODE/BIDUR_NODE then rerun." >&2
    exit 1
  fi
  .venv/bin/python - <<'PY'
import os
import sys
from dotenv import load_dotenv

load_dotenv(dotenv_path=".env")
pairs = (
    ("TB_TOKEN_NUWAKOT_NODE", "TB_TOKEN_NODE1"),
    ("TB_TOKEN_RASUWA_NODE", "TB_TOKEN_NODE2"),
    ("TB_TOKEN_BIDUR_NODE", "TB_TOKEN_NODE3"),
)
missing = [primary for primary, fallback in pairs if not (os.getenv(primary, "").strip() or os.getenv(fallback, "").strip())]
if missing:
    print("Missing or empty: " + ", ".join(missing), file=sys.stderr)
    sys.exit(1)
PY
fi

open_log_terminal "$LOG_FILE"

if (( $# == 0 )); then
  if (( INTERACTIVE == 1 )); then
    set -- --interactive --interval 5 --duration-s 0
  else
    set -- --interval 5 --duration-s 900 --intrusion-after-s 120 --outage-after-s 300 --outage-duration-s 120
  fi
fi

if (( INTERACTIVE == 1 )); then
  echo "Live control mode. Type 'help' for commands. Logs are in a separate terminal."
fi

python3 -m src.simulator "$@"
