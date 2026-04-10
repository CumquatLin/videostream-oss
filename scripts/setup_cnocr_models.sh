#!/usr/bin/env bash

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VENV_DIR="${VENV_DIR:-$ROOT_DIR/.venv-oss}"
PYTHON_BIN="$VENV_DIR/bin/python"
PIP_BIN="$VENV_DIR/bin/pip"

PROXY_HOST="${PROXY_HOST:-127.0.0.1}"
PROXY_PORT="${PROXY_PORT:-8080}"
PROXY_HTTP_URL="${PROXY_HTTP_URL:-http://${PROXY_HOST}:${PROXY_PORT}}"
PROXY_SOCKS_URL="${PROXY_SOCKS_URL:-socks5://${PROXY_HOST}:${PROXY_PORT}}"

MODEL_ROOT="$ROOT_DIR/.model-cache"
CNOCR_REC_ROOT="${CNOCR_REC_ROOT:-$MODEL_ROOT/cnocr}"
CNOCR_DET_ROOT="${CNOCR_DET_ROOT:-$MODEL_ROOT/cnstd}"
MPLCONFIGDIR="${MPLCONFIGDIR:-/tmp/vsd_mpl_cache}"

if [[ ! -x "$PYTHON_BIN" ]]; then
  echo "python venv not found: $PYTHON_BIN" >&2
  echo "run scripts/setup_oss_env.sh first" >&2
  exit 1
fi

mkdir -p "$CNOCR_REC_ROOT" "$CNOCR_DET_ROOT" "$MPLCONFIGDIR"

if [[ "${DISABLE_PROXY:-1}" != "1" ]]; then
  export HTTPS_PROXY="$PROXY_HTTP_URL"
  export HTTP_PROXY="$PROXY_HTTP_URL"
  export ALL_PROXY="$PROXY_SOCKS_URL"
fi
export MPLCONFIGDIR

echo "root: $ROOT_DIR"
echo "venv: $VENV_DIR"
echo "cnocr rec root: $CNOCR_REC_ROOT"
echo "cnocr det root: $CNOCR_DET_ROOT"
if [[ "${DISABLE_PROXY:-1}" != "1" ]]; then
  echo "proxy configured"
else
  echo "proxy: disabled"
fi

"$PIP_BIN" install cnocr onnxruntime "httpx[socks]"

"$PYTHON_BIN" - <<PY
from cnocr import CnOcr

ocr = CnOcr(
    rec_root=r"${CNOCR_REC_ROOT}",
    det_root=r"${CNOCR_DET_ROOT}",
)
print("CnOCR init ok")
print("rec_root:", r"${CNOCR_REC_ROOT}")
print("det_root:", r"${CNOCR_DET_ROOT}")
PY

echo
echo "CnOCR model setup complete"
echo "You can now run:"
echo "  $PYTHON_BIN scripts/run_oss_pipeline.py --config config/location_video_cnocr.json"
