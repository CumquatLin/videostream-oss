from __future__ import annotations

from typing import Any

try:
    import numpy as np
except Exception:  # pragma: no cover - environment-specific dependency failure
    np = None  # type: ignore[assignment]

from .config import MaskConfig
from .models import BBox, Detection


def expand_bbox(bbox: BBox, padding: int, width: int, height: int, min_width: int = 0, min_height: int = 0) -> BBox:
    x1, y1, x2, y2 = bbox
    left = max(0, x1 - padding)
    top = max(0, y1 - padding)
    right = min(width, x2 + padding)
    bottom = min(height, y2 + padding)
    current_width = right - left
    current_height = bottom - top

    if min_width > current_width:
        extra = min_width - current_width
        grow_left = extra // 2
        grow_right = extra - grow_left
        left = max(0, left - grow_left)
        right = min(width, right + grow_right)
        if right - left < min_width:
            left = max(0, right - min_width)
            right = min(width, left + min_width)
    if min_height > current_height:
        extra = min_height - current_height
        grow_top = extra // 2
        grow_bottom = extra - grow_top
        top = max(0, top - grow_top)
        bottom = min(height, bottom + grow_bottom)
        if bottom - top < min_height:
            top = max(0, bottom - min_height)
            bottom = min(height, top + min_height)
    return (left, top, right, bottom)


class MaskRenderer:
    def __init__(self, config: MaskConfig) -> None:
        self._config = config
        self._replacement_cursor = 0

    def apply(self, frame: Any, detections: list[Detection]) -> Any:
        if np is None:
            raise RuntimeError("numpy is required for mask rendering but is not available in the current Python environment.")
        masked = frame.copy()
        height, width = masked.shape[:2]
        for detection in detections:
            padding = self._config.entity_padding.get(detection.entity_type, self._config.default_padding)
            min_width, min_height = self._resolve_min_size(detection)
            bbox = expand_bbox(detection.bbox, padding, width, height, min_width=min_width, min_height=min_height)
            style = str(detection.metadata.get("mask_style_override") or self._config.entity_styles.get(detection.entity_type, self._config.default_style))
            if self._should_use_replacement_text(detection.entity_type):
                style = "text"
            self._apply_style(masked, bbox, style, detection=detection)
        forced_style = self._config.forced_mask_style or self._config.default_style
        for region in self._config.forced_mask_regions:
            if len(region) != 4:
                continue
            bbox = (
                max(0, min(width, int(region[0]))),
                max(0, min(height, int(region[1]))),
                max(0, min(width, int(region[2]))),
                max(0, min(height, int(region[3]))),
            )
            self._apply_style(masked, bbox, forced_style, detection=None)
        return masked

    def _resolve_min_size(self, detection: Detection) -> tuple[int, int]:
        min_width = self._config.entity_min_widths.get(detection.entity_type, self._config.default_min_width)
        min_height = self._config.entity_min_heights.get(detection.entity_type, self._config.default_min_height)
        compact_text = "".join((detection.text or "").split())
        if compact_text:
            estimated_width = max(0, len(compact_text) * 18)
            # Apply text-length-based minimum for ALL entity types, not just PERSON/ADDRESS
            min_width = max(min_width, estimated_width)
        # Apply minimum height for ALL entity types to ensure full coverage
        min_height = max(min_height, 26)
        return min_width, min_height

    def _apply_style(self, frame: Any, bbox: BBox, style: str, detection: Detection | None = None) -> None:
        x1, y1, x2, y2 = bbox
        if x2 <= x1 or y2 <= y1:
            return
        roi = frame[y1:y2, x1:x2]
        if roi.size == 0:
            return
        if style == "mosaic":
            frame[y1:y2, x1:x2] = self._mosaic(roi)
            return
        if style == "blur":
            frame[y1:y2, x1:x2] = self._blur(roi)
            return
        if style == "text":
            self._draw_replacement_text(frame, bbox, detection)
            return
        frame[y1:y2, x1:x2] = np.array([0, 0, 0], dtype=frame.dtype)

    def _should_use_replacement_text(self, entity_type: str) -> bool:
        if not self._config.replacement_text_enabled:
            return False
        if not self._config.replacement_text and not self._config.replacement_text_candidates:
            return False
        entities = self._config.replacement_text_entities
        return not entities or entity_type in entities

    def _resolve_replacement_text(self, detection: Detection | None = None) -> str:
        candidates = [item for item in self._config.replacement_text_candidates if (item or "").strip()]
        if not candidates:
            return self._config.replacement_text

        strategy = (self._config.replacement_text_strategy or "cycle").strip().lower()
        if strategy == "by_entity" and detection is not None:
            key = f"{detection.entity_type}:{''.join((detection.text or '').split())}"
            index = abs(hash(key)) % len(candidates)
            return candidates[index]
        if strategy == "cycle":
            text = candidates[self._replacement_cursor % len(candidates)]
            self._replacement_cursor += 1
            return text
        return candidates[0]

    def _draw_replacement_text(self, frame: Any, bbox: BBox, detection: Detection | None = None) -> None:
        try:
            import cv2
        except ModuleNotFoundError:
            self._apply_style(frame, bbox, "solid", detection=detection)
            return
        x1, y1, x2, y2 = bbox
        frame[y1:y2, x1:x2] = np.array([0, 0, 0], dtype=frame.dtype)
        text = self._resolve_replacement_text(detection)
        if not text:
            return
        text_scale = max(0.4, self._config.replacement_text_scale)
        thickness = max(1, self._config.replacement_text_thickness)
        (text_width, text_height), baseline = cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, text_scale, thickness)
        available_width = max(1, x2 - x1 - 8)
        if text_width > available_width:
            text_scale *= available_width / float(max(1, text_width))
            (text_width, text_height), baseline = cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, text_scale, thickness)
        text_x = x1 + max(4, ((x2 - x1) - text_width) // 2)
        text_y = y1 + max(text_height + 4, ((y2 - y1) + text_height) // 2)
        text_y = min(y2 - baseline - 2, text_y)
        cv2.putText(
            frame,
            text,
            (text_x, text_y),
            cv2.FONT_HERSHEY_SIMPLEX,
            text_scale,
            (255, 255, 255),
            thickness,
            lineType=cv2.LINE_AA,
        )

    def _mosaic(self, roi: Any, block_size: int = 12) -> Any:
        result = roi.copy()
        height, width = result.shape[:2]
        for y in range(0, height, block_size):
            for x in range(0, width, block_size):
                tile = result[y : y + block_size, x : x + block_size]
                if tile.size == 0:
                    continue
                tile[...] = np.mean(tile, axis=(0, 1), dtype=np.float32).astype(result.dtype)
        return result

    def _blur(self, roi: Any) -> Any:
        try:
            import cv2
        except ModuleNotFoundError:
            return self._mosaic(roi, block_size=6)
        kernel = max(3, (min(roi.shape[0], roi.shape[1]) // 6) | 1)
        return cv2.GaussianBlur(roi, (kernel, kernel), 0)
