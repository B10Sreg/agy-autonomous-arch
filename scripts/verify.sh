#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

echo "==> Checking shell script syntax"
bash -n install.sh scripts/open-skydive-launch.sh scripts/verify.sh

echo "==> Checking Python syntax"
python3 -m py_compile \
  plugin/autonomous-perfection/scripts/stop-check.py \
  scripts/patch-picom.py \
  tests/test_installer.py

echo "==> Checking for hardcoded personal paths"
SELF_PATH_CHECK="/home/""reg"
if grep -rn --exclude-dir=.git --exclude-dir=__pycache__ "$SELF_PATH_CHECK" . ; then
  echo "ERROR: found hardcoded personal path in repository!" >&2
  exit 1
fi

echo "==> Running automated test suite"
python3 -m unittest discover -s tests -v

echo "==> All checks passed!"
