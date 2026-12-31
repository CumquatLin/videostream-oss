"""Regenerate the synthetic, silent demo clip without a camera or external assets."""
from pathlib import Path
import sys

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "python"))
from vsd_oss.ffmpeg_io import FfmpegRawWriter


def main() -> None:
    target = ROOT / "samples" / "input.mp4"
    width, height, ticks = 640, 360, 50
    writer = FfmpegRawWriter(str(target), width, height, 25, "libx264", "medium", 17)
    try:
        for tick in range(ticks):
            frame = np.full((height, width, 3), (55, 35, 22), np.uint8)
            cv2.rectangle(frame, (58, 68), (582, 292), (250, 249, 244), -1)
            cv2.putText(frame, "SAMPLE  /  LOCAL", (96, 120), cv2.FONT_HERSHEY_SIMPLEX,
                        0.62, (94, 84, 45), 1, cv2.LINE_AA)
            cv2.putText(frame, "VSD123456", (96, 207), cv2.FONT_HERSHEY_SIMPLEX,
                        2.10, (43, 28, 10), 4, cv2.LINE_AA)
            cv2.rectangle(frame, (96, 254), (544, 259), (221, 221, 216), -1)
            cv2.rectangle(frame, (96, 254), (96 + round(448 * (tick+1)/ticks), 259),
                          (128, 138, 14), -1)
            writer.write(frame.tobytes())
    finally:
        writer.close()
    print(f"Created {target.name} ({ticks} frames)")


if __name__ == "__main__":
    main()
