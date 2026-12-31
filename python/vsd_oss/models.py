from __future__ import annotations

from dataclasses import field
from typing import Any, Tuple

from .dataclass_compat import dataclass


BBox = Tuple[int, int, int, int]


@dataclass(slots=True)
class TextRegion:
    text: str
    score: float
    bbox: BBox


@dataclass(slots=True)
class Detection:
    entity_type: str
    score: float
    bbox: BBox
    text: str
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class FrameStats:
    frame_index: int
    ocr_region_count: int
    pii_detection_count: int
    tracked_detection_count: int
    dropped_frame_count: int = 0
    ocr_mode: str = "skip"
    lag_ms: float = 0.0
    ocr_device: str = "cpu"
    detections: list["Detection"] = field(default_factory=list)


@dataclass(slots=True)
class FramePacket:
    frame_index: int
    frame: Any
    captured_at: float


@dataclass(slots=True)
class OcrTask:
    frame_index: int
    frame: Any
    ocr_mode: str
    roi_bboxes: list[BBox] = field(default_factory=list)


@dataclass(slots=True)
class OcrResult:
    frame_index: int
    detections: list["Detection"]
    ocr_region_count: int
    pii_detection_count: int
    ocr_mode: str
    ocr_elapsed_ms: float
