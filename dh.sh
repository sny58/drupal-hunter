#!/usr/bin/env bash
# Run the CLI from anywhere: symlink this into ~/.local/bin/dh
# Uses the project's .venv when present (needed only for the Claude API
# commands: judge, hunt, serve's Judge button); otherwise plain python3.
DIR="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")" && pwd)"
PY="$DIR/.venv/bin/python"
[ -x "$PY" ] || PY=python3
PYTHONPATH="$DIR${PYTHONPATH:+:$PYTHONPATH}" exec "$PY" -m dh "$@"
