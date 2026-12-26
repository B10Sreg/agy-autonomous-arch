#!/usr/bin/env bash
set -euo pipefail

DEFAULT_SKYDIVE_DIR="__SKYDIVE_DIR__"
SKYDIVE_DIR="${OPEN_SKYDIVE_DIR:-$DEFAULT_SKYDIVE_DIR}"

if [ ! -d "$SKYDIVE_DIR" ]; then
  echo "open-skydive directory not found: $SKYDIVE_DIR" >&2
  exit 1
fi

export DISPLAY="${DISPLAY:-:0}"
export PATH="$HOME/.local/bin:/usr/local/bin:/usr/bin:$PATH"

cd "$SKYDIVE_DIR"
if [ -x "$SKYDIVE_DIR/node_modules/.bin/electron" ]; then
  exec "$SKYDIVE_DIR/node_modules/.bin/electron" . "$@"
fi
exec npm start "$@"
