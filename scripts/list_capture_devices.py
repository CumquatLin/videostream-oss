#!/usr/bin/env python3
"""List capture-card / camera devices available on the current platform."""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
PYTHON_ROOT = ROOT / "python"
if str(PYTHON_ROOT) not in sys.path:
    sys.path.insert(0, str(PYTHON_ROOT))

from vsd_oss.capture_devices import choose_default_capture_source, list_capture_devices


def main() -> int:
    parser = argparse.ArgumentParser(
        description="List capture-card / camera devices for the current platform."
    )
    parser.add_argument("--probe", action="store_true", help="Probe device indices to check availability.")
    parser.add_argument("--max-index", type=int, default=8, help="Maximum device index to probe (default: 8).")
    args = parser.parse_args()

    if sys.platform == "darwin":
        print("Platform: macOS (AVFoundation)")
    elif sys.platform == "win32":
        print("Platform: Windows (DirectShow preferred, MSMF fallback)")
    else:
        print(f"Platform: {sys.platform} (device enumeration may not be supported)")

    try:
        devices = list_capture_devices(args.max_index)
    except RuntimeError as exc:
        print(f"Failed to enumerate capture devices: {exc}")
        if sys.platform == "win32":
            print("  Tip: Run `python -m pip install -r requirements-oss.txt` in the same Python environment.")
        return 2
    if not devices:
        print("No capture devices found.")
        if sys.platform == "darwin":
            print("  Tip: Grant camera access in System Settings > Privacy & Security > Camera.")
        elif sys.platform == "win32":
            print("  Tip: Ensure your camera is connected and not in use by another application.")
        return 1

    print(f"\nFound {len(devices)} device(s):\n")
    for i, dev in enumerate(devices):
        status = "available" if dev.available else "unavailable"
        size = f"{dev.width}x{dev.height}" if dev.width and dev.height else "unknown"
        fps = f"{dev.fps:.1f}fps" if dev.fps else "unknown fps"
        source_str = f"source={dev.source}" if dev.source else "no source string"
        print(f"  [{status}] {i}: {dev.name}  ({size} {fps})  {source_str}")

    preferred_source = choose_default_capture_source(devices)
    if preferred_source:
        print(f"\nPreferred default source: {preferred_source}")

    print("\nUsage example:")
    if sys.platform == "darwin":
        print("  python scripts/run_oss_pipeline.py --input avfoundation:0")
    elif sys.platform == "win32":
        print("  python scripts/run_oss_pipeline.py --input dshow:0")
    else:
        print("  python scripts/run_oss_pipeline.py --input /path/to/video.mp4")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
