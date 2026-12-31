#!/usr/bin/env bash

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VENV_DIR="${VENV_DIR:-$ROOT_DIR/.venv-oss}"
PYTHON_BIN="${PYTHON_BIN:-python3}"

echo "root: $ROOT_DIR"
echo "venv: $VENV_DIR"

"$PYTHON_BIN" -m venv "$VENV_DIR"
source "$VENV_DIR/bin/activate"

python -m pip install --upgrade pip setuptools wheel

if [[ "${INSTALL_CPU_PADDLE:-1}" == "1" ]]; then
  python -m pip install -r "$ROOT_DIR/requirements-paddle-cpu.txt"
fi

python -m pip install -r "$ROOT_DIR/requirements-oss.txt"

if [[ "${INSTALL_CNOCR:-0}" == "1" ]]; then
  python -m pip install -r "$ROOT_DIR/requirements-cnocr.txt"
fi

echo
echo "environment setup complete"
echo "activate with: source \"$VENV_DIR/bin/activate\""
echo "run doctor: python \"$ROOT_DIR/scripts/check_oss_env.py\""
