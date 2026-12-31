"""Check a VideoStream export against the bundled synthetic test clip."""
from __future__ import annotations

import argparse
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "samples" / "input.mp4"


def verify_sample(output: Path) -> int:
    """Reject unmasked identifiers, fully blank frames, and truncated files."""
    if not output.is_file():
        raise ValueError("Output file not found")
    source = cv2.VideoCapture(str(SAMPLE))
    result = cv2.VideoCapture(str(output))
    try:
        if not (source.isOpened() and result.isOpened()):
            raise ValueError("Cannot decode sample or output")
        if abs(result.get(cv2.CAP_PROP_FPS) - 25) > 0.05:
            raise ValueError("Expected a 25 fps export")
        for i in range(50):
            ok, before = source.read()
            valid, after = result.read()
            if not ok or not valid:
                raise ValueError(f"Missing frame {i}")
            if before.shape != (360, 640, 3) or after.shape != before.shape:
                raise ValueError(f"Unexpected dimensions at frame {i}")
            # The label is fixed by scripts/make_sample.py. Allow slight codec noise.
            if np.max(after[155:212, 94:471]) > 20:
                raise ValueError(f"Identifier region is not solid black at frame {i}")
            if cv2.absdiff(after[:45], before[:45]).mean() > 10:
                raise ValueError(f"Background changed at frame {i}")
            # The moving progress bar should survive the mask and re-encoding.
            if cv2.absdiff(after[254:260, 96:545], before[254:260, 96:545]).mean() > 15:
                raise ValueError(f"Progress bar changed at frame {i}")
        if result.read()[0]:
            raise ValueError("Output has more than 50 frames")
        return 50
    finally:
        source.release()
        result.release()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, nargs="?", default=ROOT / "output" / "masked.mp4")
    args = parser.parse_args()
    try:
        count = verify_sample(args.output)
    except ValueError as exc:
        parser.error(str(exc))
    print(f"PASS: {count}/50 frames, 640x360 at 25 fps. ID hidden, progress bar preserved.")
