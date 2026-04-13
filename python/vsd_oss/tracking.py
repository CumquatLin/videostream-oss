from __future__ import annotations

import math
from typing import Any

import numpy as np

from .config import TrackerConfig
from .dataclass_compat import dataclass
from .models import BBox, Detection


def _bbox_center(bbox: BBox) -> tuple[float, float]:
    x1, y1, x2, y2 = bbox
    return ((x1 + x2) / 2.0, (y1 + y2) / 2.0)


def _distance(a: BBox, b: BBox) -> float:
    ax, ay = _bbox_center(a)
    bx, by = _bbox_center(b)
    return math.hypot(ax - bx, ay - by)


@dataclass(slots=True)
class _Track:
    detection: Detection
    ttl: int


def _to_norfair_points(bbox: BBox) -> np.ndarray:
    x1, y1, x2, y2 = bbox
    return np.asarray([[float(x1), float(y1)], [float(x2), float(y2)]], dtype=np.float32)


class TrackingManager:
    def __init__(self, config: TrackerConfig) -> None:
        self._config = config
        self._tracks: list[_Track] = []
        self._norfair_tracker: Any | None = None
        self._norfair_detection_cls: Any | None = None
        self._norfair_backend_ready = False

    def _ensure_norfair(self) -> bool:
        if self._config.backend != "norfair":
            return False
        if self._norfair_backend_ready:
            return self._norfair_tracker is not None
        self._norfair_backend_ready = True
        try:
            from norfair import Detection as NorfairDetection
            from norfair import Tracker
        except Exception:
            return False
        self._norfair_detection_cls = NorfairDetection
        self._norfair_tracker = Tracker(
            distance_function="euclidean",
            distance_threshold=self._config.distance_threshold,
            hit_counter_max=self._config.hit_counter_max,
            initialization_delay=self._config.initialization_delay,
        )
        return True

    def update(self, detections: list[Detection]) -> list[Detection]:
        if not self._config.enabled:
            return detections
        if self._ensure_norfair():
            tracked = self._update_with_norfair(detections)
            if tracked is not None:
                return tracked

        remaining = list(self._tracks)
        next_tracks: list[_Track] = []
        output: list[Detection] = []

        for detection in detections:
            best_index = -1
            best_distance = float("inf")
            for index, track in enumerate(remaining):
                if track.detection.entity_type != detection.entity_type:
                    continue
                distance = _distance(track.detection.bbox, detection.bbox)
                if distance < best_distance:
                    best_distance = distance
                    best_index = index
            if best_index >= 0 and best_distance <= self._config.distance_threshold:
                track = remaining.pop(best_index)
                track.detection = detection
                track.ttl = self._config.ttl_frames
                next_tracks.append(track)
                output.append(detection)
            else:
                track = _Track(detection=detection, ttl=self._config.ttl_frames)
                next_tracks.append(track)
                output.append(detection)

        for track in remaining:
            track.ttl -= 1
            if track.ttl > 0:
                next_tracks.append(track)
                output.append(track.detection)

        self._tracks = next_tracks
        return output

    def _update_with_norfair(self, detections: list[Detection]) -> list[Detection] | None:
        if self._norfair_tracker is None or self._norfair_detection_cls is None:
            return None

        norfair_inputs = []
        for detection in detections:
            norfair_inputs.append(
                self._norfair_detection_cls(
                    points=_to_norfair_points(detection.bbox),
                    scores=np.asarray([detection.score, detection.score], dtype=np.float32),
                    data=detection,
                )
            )

        tracked_objects = self._norfair_tracker.update(detections=norfair_inputs)
        if not tracked_objects:
            return detections

        output: list[Detection] = []
        for tracked_object in tracked_objects:
            source = tracked_object.last_detection.data if tracked_object.last_detection is not None else None
            if source is None:
                continue
            points = tracked_object.estimate
            x1 = int(min(points[0][0], points[1][0]))
            y1 = int(min(points[0][1], points[1][1]))
            x2 = int(max(points[0][0], points[1][0]))
            y2 = int(max(points[0][1], points[1][1]))
            output.append(
                Detection(
                    entity_type=source.entity_type,
                    score=source.score,
                    bbox=(x1, y1, x2, y2),
                    text=source.text,
                    metadata={**source.metadata, "tracker": "norfair"},
                )
            )
        return output or detections
