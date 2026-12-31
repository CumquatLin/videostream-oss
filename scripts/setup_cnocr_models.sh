#!/usr/bin/env bash

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VENV_DIR="${VENV_DIR:-$ROOT_DIR/.venv-oss}"
PYTHON_BIN="$VENV_DIR/bin/python"
PIP_BIN="$VENV_DIR/bin/pip"

MODEL_ROOT="$ROOT_DIR/.model-cache"
CNOCR_REC_ROOT="${CNOCR_REC_ROOT:-$MODEL_ROOT/cnocr}"
CNOCR_DET_ROOT="${CNOCR_DET_ROOT:-$MODEL_ROOT/cnstd}"
MPLCONFIGDIR="${MPLCONFIGDIR:-$MODEL_ROOT/matplotlib}"

if [[ ! -x "$PYTHON_BIN" ]]; then
  echo "python venv not found: $PYTHON_BIN" >&2
  echo "run scripts/setup_oss_env.sh first" >&2
  exit 1
fi

mkdir -p "$CNOCR_REC_ROOT" "$CNOCR_DET_ROOT" "$MPLCONFIGDIR"

export MPLCONFIGDIR

echo "root: $ROOT_DIR"
echo "venv: $VENV_DIR"
echo "cnocr rec root: $CNOCR_REC_ROOT"
echo "cnocr det root: $CNOCR_DET_ROOT"
"$PIP_BIN" install cnocr onnxruntime "httpx[socks]"

export CNOCR_REC_ROOT CNOCR_DET_ROOT
"$PYTHON_BIN" - <<'PYCODE'
import os
from cnocr import CnOcr

CnOcr(rec_root=os.environ['CNOCR_REC_ROOT'], det_root=os.environ['CNOCR_DET_ROOT'])
print("CnOCR init ok")
PYCODE
