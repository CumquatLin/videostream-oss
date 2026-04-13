#!/usr/bin/env python3
from __future__ import annotations

import importlib
import os
import shutil
import sys


MODULES = [
    "cv2",
    "numpy",
    "paddleocr",
    "presidio_analyzer",
    "norfair",
]


def main() -> int:
    os.environ.setdefault("PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK", "True")
    print(f"python: {sys.executable}")
    print(f"version: {sys.version.split()[0]}")
    print(f"ffmpeg: {'OK' if shutil.which('ffmpeg') else 'MISSING'}")
    status = 0
    for module in MODULES:
        try:
            importlib.import_module(module)
            print(f"{module}: OK")
        except Exception as exc:
            status = 1
            print(f"{module}: MISSING_OR_BROKEN -> {exc.__class__.__name__}: {exc}")
    return status


if __name__ == "__main__":
    raise SystemExit(main())
