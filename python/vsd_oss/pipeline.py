from __future__ import annotations

from collections import deque
from collections.abc import Callable
import math
from pathlib import Path
import queue
import sys
import threading
import time
from typing import Any

from .config import PipelineConfig, load_config
from .capture_devices import apply_preferred_capture_mode, choose_default_capture_source, list_capture_devices
from .dataclass_compat import dataclass
from .ffmpeg_io import FfmpegRawReader, FfmpegRawWriter, is_ffmpeg_capture_source, parse_ffmpeg_capture_source
from .masking import MaskRenderer
from .models import BBox, Detection, FramePacket, FrameStats, OcrResult, OcrTask, TextRegion
from .ocr_engine import PaddleOcrEngine
from .pii import LlmReviewEvent, PrivacyClassifier, sanitize_text
from .tracking import TrackingManager

_STOP = object()


@dataclass(slots=True)
class _StickyRegion:
    entity_type: str
    bbox: BBox
    expires_at_frame: int
    text: str = ""
    score: float = 0.0


class _StickyRegionMemory:
    def __init__(
        self,
        enabled: bool,
        hold_frames: int,
        padding: int,
        right_expand: int,
        min_score: float,
        entities: set[str],
    ) -> None:
        self._enabled = enabled
        self._hold_frames = max(0, hold_frames)
        self._padding = max(0, padding)
        self._right_expand = max(0, right_expand)
        self._min_score = float(min_score)
        self._entities = {item for item in entities if item}
        self._regions: list[_StickyRegion] = []

    def apply(self, frame_index: int, detections: list[Detection]) -> list[Detection]:
        if not self._enabled:
            return detections
        self._regions = [region for region in self._regions if region.expires_at_frame >= frame_index]
        self._ingest_detections(frame_index, detections)
        return self._merge_with_sticky_regions(detections)

    def _ingest_detections(self, frame_index: int, detections: list[Detection]) -> None:
        for detection in detections:
            if detection.entity_type not in self._entities:
                continue
            if detection.score < self._min_score:
                continue
            candidate_bbox = self._expand_bbox_for_sticky(detection.bbox, detection.entity_type)
            matched_index = self._find_matching_region(detection.entity_type, candidate_bbox)
            if matched_index >= 0:
                existing = self._regions[matched_index]
                self._regions[matched_index] = _StickyRegion(
                    entity_type=detection.entity_type,
                    bbox=_merge_boxes(existing.bbox, candidate_bbox),
                    expires_at_frame=frame_index + self._hold_frames,
                    text=detection.text or existing.text,
                    score=max(existing.score, detection.score),
                )
            else:
                self._regions.append(
                    _StickyRegion(
                        entity_type=detection.entity_type,
                        bbox=candidate_bbox,
                        expires_at_frame=frame_index + self._hold_frames,
                        text=detection.text,
                        score=detection.score,
                    )
                )

    def _merge_with_sticky_regions(self, detections: list[Detection]) -> list[Detection]:
        output = _clone_detections(detections)
        for region in self._regions:
            matched = False
            for detection in output:
                if detection.entity_type != region.entity_type:
                    continue
                if _boxes_overlap(detection.bbox, region.bbox, gap=22):
                    detection.bbox = _merge_boxes(detection.bbox, region.bbox)
                    detection.metadata["reason"] = f"{detection.metadata.get('reason', 'detected')}+sticky_memory"
                    matched = True
                    break
            if matched:
                continue
            output.append(
                Detection(
                    entity_type=region.entity_type,
                    score=region.score,
                    bbox=region.bbox,
                    text=region.text,
                    metadata={"reason": "sticky_memory"},
                )
            )
        return output

    def _find_matching_region(self, entity_type: str, bbox: BBox) -> int:
        for index, region in enumerate(self._regions):
            if region.entity_type != entity_type:
                continue
            if _boxes_overlap(region.bbox, bbox, gap=48):
                return index
        return -1

    def _expand_bbox_for_sticky(self, bbox: BBox, entity_type: str) -> BBox:
        x1, y1, x2, y2 = bbox
        left_expand = self._padding
        top_expand = self._padding
        bottom_expand = self._padding
        right_expand = self._padding
        if entity_type in {"PERSON", "ADDRESS", "CUSTOM_TEXT"}:
            right_expand += self._right_expand
            left_expand += max(4, self._right_expand // 8)
            bottom_expand += max(4, self._padding)
        else:
            right_expand += max(12, self._right_expand // 3)
        return (
            max(0, x1 - left_expand),
            max(0, y1 - top_expand),
            x2 + right_expand,
            y2 + bottom_expand,
        )


def _normalize_privacy_mode(mode: str) -> str:
    normalized = (mode or "").strip().lower()
    if normalized in {"high_speed", "high-speed"}:
        return "high_speed"
    if normalized in {"high_security", "high-security"}:
        return "high_security"
    if normalized in {"rules", "combined", "llm"}:
        return normalized
    return "rules"


def _mode_uses_llm(mode: str) -> bool:
    normalized = _normalize_privacy_mode(mode)
    return normalized in {"llm", "combined", "high_security"}


class VideoPrivacyPipeline:
    def __init__(self, config: PipelineConfig, config_path: str | None = None) -> None:
        self._state_lock = threading.Lock()
        config.llm.enabled = _mode_uses_llm(config.privacy.mode)
        self._config = config
        self._config_path = str(config_path) if config_path else None
        self._config_mtime = _get_config_mtime(self._config_path)
        self._ocr = PaddleOcrEngine(config.ocr)
        self._classifier = PrivacyClassifier(config.privacy, config.llm)
        self._tracker = TrackingManager(config.tracker)
        self._renderer = MaskRenderer(config.mask)

    def switch_mode(self, new_mode: str) -> None:
        normalized_mode = _normalize_privacy_mode(new_mode)
        if normalized_mode not in {"rules", "llm", "combined", "high_speed", "high_security"}:
            raise ValueError(f"unsupported privacy mode: {new_mode}")
        with self._state_lock:
            self._config.privacy.mode = normalized_mode
            if normalized_mode == "high_speed":
                self._config.privacy.name_detection_mode = "high_speed"
            elif normalized_mode == "high_security":
                self._config.privacy.name_detection_mode = "high_security"
            self._config.llm.enabled = _mode_uses_llm(normalized_mode)
            self._classifier.reconfigure(self._config.privacy, self._config.llm)

    def reload_config(self, config_path: str) -> None:
        new_config = load_config(config_path)
        with self._state_lock:
            ocr_changed = self._config.ocr != new_config.ocr
            new_config.llm.enabled = _mode_uses_llm(new_config.privacy.mode)
            self._config = new_config
            self._config_path = config_path
            self._config_mtime = _get_config_mtime(config_path)
            if ocr_changed:
                self._ocr = PaddleOcrEngine(new_config.ocr)
            else:
                self._ocr._config = new_config.ocr
            self._classifier.reconfigure(new_config.privacy, new_config.llm)
            self._tracker._config = new_config.tracker
            self._renderer._config = new_config.mask

    def run(
        self,
        max_frames: int | None = None,
        on_frame: Callable[[FrameStats], None] | None = None,
        on_preview: Callable[[Any, FrameStats], None] | None = None,
        on_log: Callable[[str], None] | None = None,
        cancel_event: threading.Event | None = None,
    ) -> None:
        try:
            import cv2
        except ModuleNotFoundError as exc:
            raise RuntimeError("opencv-python is not installed. Install requirements from requirements-oss.txt first.") from exc

        capture, capture_desc = _open_video_capture(self._config.input.source)
        if not capture.isOpened():
            permission_hint = ""
            if sys.platform == "darwin" and self._config.input.source.startswith(("avfoundation:", "camera:")):
                permission_hint = " Grant camera access to your terminal or Python app in macOS System Settings > Privacy & Security > Camera."
            elif sys.platform == "win32" and self._config.input.source.startswith("dshow:"):
                permission_hint = " Ensure your camera is not in use by another application (e.g., Zoom, Teams)."
            raise RuntimeError(f"failed to open input source: {capture_desc}.{permission_hint}")

        width = int(capture.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
        height = int(capture.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
        fps = float(capture.get(cv2.CAP_PROP_FPS) or 25.0)
        should_write_output = bool(self._config.output.target.strip())
        should_stream = bool(self._config.output.stream_url.strip())
        writer = None
        stream_writer = None
        if should_write_output:
            writer = FfmpegRawWriter(
                output_target=self._config.output.target,
                width=width,
                height=height,
                fps=fps if fps > 0 else 25.0,
                codec=self._config.output.codec,
                preset=self._config.output.preset,
                crf=self._config.output.crf,
            )
        if should_stream:
            stream_writer = FfmpegRawWriter(
                output_target=self._config.output.stream_url,
                width=width,
                height=height,
                fps=fps if fps > 0 else 25.0,
                codec=self._config.output.codec,
                preset=self._config.output.preset,
                crf=self._config.output.crf,
                bitrate=self._config.output.stream_bitrate,
                gop=self._config.output.stream_gop,
            )

        capture_queue: queue.Queue[Any] = queue.Queue(maxsize=max(1, self._config.realtime.capture_queue_size))
        ocr_queue: queue.Queue[Any] = queue.Queue(maxsize=max(1, self._config.realtime.ocr_queue_size))
        ocr_result_queue: queue.Queue[Any] = queue.Queue(maxsize=max(1, self._config.realtime.ocr_result_queue_size))
        output_queue: queue.Queue[Any] | None = (
            queue.Queue(maxsize=max(1, self._config.realtime.output_queue_size)) if (should_write_output or should_stream) else None
        )

        stop_event = threading.Event()
        error_lock = threading.Lock()
        counter_lock = threading.Lock()
        errors: list[BaseException] = []
        counters = {
            "capture_drops": 0,
            "lag_drops": 0,
            "output_drops": 0,
            "ocr_task_drops": 0,
        }
        if self._config.ocr.warmup:
            self._ocr.prepare()
        pipeline_started = time.perf_counter()

        def is_cancelled() -> bool:
            return cancel_event is not None and cancel_event.is_set()

        def emit_log(message: str) -> None:
            if on_log is not None:
                on_log(message)

        def record_error(exc: BaseException) -> None:
            with error_lock:
                errors.append(exc)
            stop_event.set()
            _offer_sentinel(capture_queue)
            _offer_sentinel(ocr_queue)
            if output_queue is not None:
                _offer_sentinel(output_queue)

        def capture_worker() -> None:
            nonlocal capture
            try:
                frame_index = 0
                while not stop_event.is_set() and not is_cancelled():
                    if max_frames is not None and frame_index >= max_frames:
                        break
                    if self._config.realtime.enabled and self._config.realtime.pace_to_input_fps and fps > 0:
                        target_time = pipeline_started + (frame_index / fps)
                        delay = target_time - time.perf_counter()
                        if delay > 0:
                            time.sleep(delay)
                    ok, frame = capture.read()
                    if not ok:
                        reconnected_capture = self._reconnect_rtsp_capture(capture, emit_log)
                        if reconnected_capture is None:
                            break
                        capture = reconnected_capture
                        ok, frame = capture.read()
                    if not ok:
                        break
                    self._maybe_reload_watched_config(frame_index, emit_log)
                    packet = FramePacket(frame_index=frame_index, frame=frame, captured_at=time.perf_counter())
                    if self._config.realtime.enabled:
                        dropped = _put_latest(capture_queue, packet)
                        if dropped:
                            with counter_lock:
                                counters["capture_drops"] += dropped
                    else:
                        _put_blocking(capture_queue, packet, stop_event)
                    frame_index += 1
            except BaseException as exc:
                record_error(exc)
            finally:
                _put_blocking(capture_queue, _STOP, stop_event)

        def ocr_worker() -> None:
            try:
                while not stop_event.is_set() and not is_cancelled():
                    task = ocr_queue.get()
                    if task is _STOP:
                        break
                    started = time.perf_counter()
                    with self._state_lock:
                        ocr_engine = self._ocr
                        classifier = self._classifier
                        debug_enabled = self._config.debug
                    regions = ocr_engine.recognize(task.frame, roi_bboxes=task.roi_bboxes if task.ocr_mode == "roi" else None)
                    detections = classifier.classify_regions(regions)
                    llm_events = classifier.consume_llm_events()
                    detections = self._build_grouped_mask_detections(regions, detections)
                    elapsed_ms = (time.perf_counter() - started) * 1000.0
                    for event in llm_events:
                        emit_log(_format_llm_review_message(task.frame_index, event))
                    if debug_enabled:
                        emit_log(_format_debug_ocr_message(task.frame_index, task.ocr_mode, elapsed_ms, regions, detections))
                    result = OcrResult(
                        frame_index=task.frame_index,
                        detections=detections,
                        ocr_region_count=len(regions),
                        pii_detection_count=len(detections),
                        ocr_mode=task.ocr_mode,
                        ocr_elapsed_ms=elapsed_ms,
                    )
                    _put_latest(ocr_result_queue, result)
            except BaseException as exc:
                record_error(exc)
            finally:
                _offer_sentinel(ocr_result_queue)

        def render_worker() -> None:
            try:
                current_tracks: list[Detection] = []
                latest_result: OcrResult | None = None
                detection_history: list[tuple[int, list[Detection], OcrResult | None]] = []
                pending_packets: deque[FramePacket] = deque()
                sticky_memory = _StickyRegionMemory(
                    enabled=self._config.privacy.sticky_mask_enabled,
                    hold_frames=self._config.privacy.sticky_mask_frames,
                    padding=self._config.privacy.sticky_mask_padding,
                    right_expand=self._config.privacy.sticky_mask_right_expand,
                    min_score=self._config.privacy.sticky_mask_min_score,
                    entities=set(self._config.privacy.sticky_mask_entities),
                )
                process_every = max(1, self._config.ocr.process_every_n_frames)
                next_ocr_frame = 0
                full_frame_interval = max(1, self._config.ocr.full_frame_interval)
                next_full_frame_index = 0
                output_delay_frames = max(0, self._config.realtime.output_delay_frames)
                startup_hold_enabled = self._config.realtime.enabled and self._config.input.source.lower().startswith(
                    ("dshow:", "camera:", "avfoundation:")
                )
                startup_buffer_limit = max(output_delay_frames + 1, process_every * 4, 16)

                while not stop_event.is_set() and not is_cancelled():
                    packet = capture_queue.get()
                    if packet is _STOP:
                        _put_blocking(ocr_queue, _STOP, stop_event)
                        while True:
                            try:
                                item = ocr_result_queue.get(timeout=0.1)
                            except queue.Empty:
                                continue
                            if item is _STOP:
                                break
                            current_tracks, latest_result, next_ocr_frame, next_full_frame_index = self._consume_ocr_result(
                                item=item,
                                current_tracks=current_tracks,
                                latest_result=latest_result,
                                next_ocr_frame=next_ocr_frame,
                                next_full_frame_index=next_full_frame_index,
                                fps=fps,
                                process_every=process_every,
                                detection_history=detection_history,
                            )
                        self._emit_ready_packets(
                            pending_packets=pending_packets,
                            detection_history=detection_history,
                            sticky_memory=sticky_memory,
                            output_queue=output_queue,
                            counters=counters,
                            counter_lock=counter_lock,
                            pipeline_started=pipeline_started,
                            fps=fps,
                            delay_frames=0,
                            force_flush=True,
                            stop_event=stop_event,
                            on_frame=on_frame,
                            on_preview=on_preview,
                            emit_log=emit_log,
                        )
                        break

                    had_detection_history = bool(detection_history)
                    current_tracks, latest_result, next_ocr_frame, next_full_frame_index, had_ocr_update = self._drain_ocr_results(
                        ocr_result_queue=ocr_result_queue,
                        current_tracks=current_tracks,
                        latest_result=latest_result,
                        next_ocr_frame=next_ocr_frame,
                        next_full_frame_index=next_full_frame_index,
                        fps=fps,
                        process_every=process_every,
                        detection_history=detection_history,
                    )
                    first_ocr_result_ready = (not had_detection_history) and bool(detection_history)

                    if not had_ocr_update:
                        # No OCR result arrived for this frame, so keep the
                        # current tracks visible for this frame while still
                        # aging them by one frame to avoid stale masks hanging.
                        current_tracks = self._tracker.tick()
                        if current_tracks or detection_history or latest_result is not None:
                            _append_detection_history_snapshot(
                                detection_history=detection_history,
                                frame_index=packet.frame_index,
                                detections=current_tracks,
                                result=None,
                            )
                    lag_drops = self._drop_stale_capture_frames(
                        capture_queue=capture_queue,
                        current_frame_index=packet.frame_index,
                        fps=fps,
                        pipeline_started=pipeline_started,
                    )
                    if lag_drops:
                        with counter_lock:
                            counters["lag_drops"] += lag_drops

                    scheduled_mode = "skip"
                    if packet.frame_index >= next_ocr_frame:
                        roi_bboxes = self._build_roi_bboxes(packet.frame, current_tracks)
                        focus_roi_mode = (
                            not current_tracks
                            and bool(roi_bboxes)
                            and self._config.ocr.low_res_enhancement_enabled
                        )
                        # Bootstrap live preview with a full-frame OCR pass until we have
                        # at least one tracked sensitive region; otherwise the startup ROI
                        # heuristics can miss text that sits outside the preset zones.
                        use_full_frame = (
                            not current_tracks
                            or ((packet.frame_index >= next_full_frame_index and not focus_roi_mode) or not roi_bboxes)
                        )
                        scheduled_mode = "full" if use_full_frame else "roi"
                        ocr_task = OcrTask(
                            frame_index=packet.frame_index,
                            frame=packet.frame.copy(),
                            ocr_mode=scheduled_mode,
                            roi_bboxes=[] if use_full_frame else roi_bboxes,
                        )
                        if self._config.realtime.enabled:
                            dropped = _put_latest(ocr_queue, ocr_task)
                            if dropped:
                                with counter_lock:
                                    counters["ocr_task_drops"] += dropped
                        else:
                            _put_blocking(ocr_queue, ocr_task, stop_event)
                        next_ocr_frame = packet.frame_index + process_every
                        if use_full_frame:
                            next_full_frame_index = packet.frame_index + (process_every * full_frame_interval)

                    pending_packets.append(packet)
                    if startup_hold_enabled and not detection_history:
                        startup_dropped = 0
                        while len(pending_packets) > startup_buffer_limit:
                            pending_packets.popleft()
                            startup_dropped += 1
                        if startup_dropped:
                            with counter_lock:
                                counters["output_drops"] += startup_dropped
                        continue

                    self._emit_ready_packets(
                        pending_packets=pending_packets,
                        detection_history=detection_history,
                        sticky_memory=sticky_memory,
                        output_queue=output_queue,
                        counters=counters,
                        counter_lock=counter_lock,
                        pipeline_started=pipeline_started,
                        fps=fps,
                        delay_frames=0 if first_ocr_result_ready else output_delay_frames,
                        force_flush=False,
                        stop_event=stop_event,
                        on_frame=on_frame,
                        on_preview=on_preview,
                        emit_log=emit_log,
                    )
            except BaseException as exc:
                record_error(exc)
            finally:
                if output_queue is not None:
                    _put_blocking(output_queue, _STOP, stop_event)

        def output_worker() -> None:
            try:
                while not stop_event.is_set() and not is_cancelled():
                    if output_queue is None:
                        break
                    item = output_queue.get()
                    if item is _STOP:
                        break
                    _, frame, _ = item
                    frame_bytes = frame.tobytes()
                    if writer is not None:
                        writer.write(frame_bytes)
                    if stream_writer is not None:
                        try:
                            stream_writer.write(frame_bytes)
                        except RuntimeError:
                            pass
            except BaseException as exc:
                record_error(exc)

        threads = [
            threading.Thread(target=capture_worker, name="capture-worker", daemon=True),
            threading.Thread(target=ocr_worker, name="ocr-worker", daemon=True),
            threading.Thread(target=render_worker, name="render-worker", daemon=True),
        ]
        if should_write_output or should_stream:
            threads.append(threading.Thread(target=output_worker, name="output-worker", daemon=True))

        try:
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
            if errors:
                raise RuntimeError(f"async pipeline failed: {errors[0]}")
        finally:
            stop_event.set()
            capture.release()
            if writer is not None:
                writer.close()
            if stream_writer is not None:
                stream_writer.close()

    def _maybe_reload_watched_config(self, frame_index: int, emit_log: Callable[[str], None]) -> None:
        with self._state_lock:
            config_path = self._config_path
            watch_enabled = self._config.config_watch_enabled
            interval = max(1, self._config.config_watch_interval_frames)
        if not config_path or not watch_enabled or frame_index <= 0 or frame_index % interval != 0:
            return
        latest_mtime = _get_config_mtime(config_path)
        if latest_mtime is None or self._config_mtime is None or latest_mtime <= self._config_mtime:
            return
        self.reload_config(config_path)
        emit_log(f"config reloaded from {config_path}")

    def _reconnect_rtsp_capture(self, capture: Any, emit_log: Callable[[str], None]) -> Any | None:
        with self._state_lock:
            source = self._config.input.source
            max_attempts = max(0, self._config.input.reconnect_max_attempts)
            delay_seconds = max(0.0, self._config.input.reconnect_delay_seconds)
        if not source.lower().startswith("rtsp://"):
            return None
        capture.release()
        for attempt in range(1, max_attempts + 1):
            emit_log(f"rtsp reconnect attempt {attempt}/{max_attempts}")
            if delay_seconds > 0:
                time.sleep(delay_seconds)
            reopened, _ = _open_video_capture(source)
            if reopened.isOpened():
                emit_log("rtsp reconnect succeeded")
                return reopened
            reopened.release()
        emit_log("rtsp reconnect exhausted")
        return None

    def _drain_ocr_results(
        self,
        ocr_result_queue: queue.Queue[Any],
        current_tracks: list[Detection],
        latest_result: OcrResult | None,
        next_ocr_frame: int,
        next_full_frame_index: int,
        fps: float,
        process_every: int,
        detection_history: list[tuple[int, list[Detection], OcrResult | None]],
    ) -> tuple[list[Detection], OcrResult | None, int, int, bool]:
        had_ocr_update = False
        while True:
            try:
                item = ocr_result_queue.get_nowait()
            except queue.Empty:
                break
            if item is _STOP:
                break
            had_ocr_update = True
            current_tracks, latest_result, next_ocr_frame, next_full_frame_index = self._consume_ocr_result(
                item=item,
                current_tracks=current_tracks,
                latest_result=latest_result,
                next_ocr_frame=next_ocr_frame,
                next_full_frame_index=next_full_frame_index,
                fps=fps,
                process_every=process_every,
                detection_history=detection_history,
            )
        return current_tracks, latest_result, next_ocr_frame, next_full_frame_index, had_ocr_update

    def _consume_ocr_result(
        self,
        item: OcrResult,
        current_tracks: list[Detection],
        latest_result: OcrResult | None,
        next_ocr_frame: int,
        next_full_frame_index: int,
        fps: float,
        process_every: int,
        detection_history: list[tuple[int, list[Detection], OcrResult | None]],
    ) -> tuple[list[Detection], OcrResult | None, int, int]:
        latest_result = item
        with self._state_lock:
            tracker = self._tracker
            full_frame_interval = self._config.ocr.full_frame_interval
        if item.detections:
            current_tracks = tracker.update(item.detections)
        else:
            # A single OCR miss should not instantly clear masks; decay tracks
            # by one frame and force an earlier full-frame retry to recover ROI drift.
            current_tracks = tracker.tick()
            if current_tracks:
                next_full_frame_index = min(next_full_frame_index, item.frame_index + process_every)
        _append_detection_history_snapshot(
            detection_history=detection_history,
            frame_index=item.frame_index,
            detections=current_tracks,
            result=item,
        )
        next_ocr_frame = max(next_ocr_frame, item.frame_index + self._recommend_process_interval(fps, process_every, item.ocr_elapsed_ms))
        if item.ocr_mode == "full":
            next_full_frame_index = max(next_full_frame_index, item.frame_index + (process_every * full_frame_interval))
        return current_tracks, latest_result, next_ocr_frame, next_full_frame_index

    def _emit_ready_packets(
        self,
        pending_packets: deque[FramePacket],
        detection_history: list[tuple[int, list[Detection], OcrResult | None]],
        sticky_memory: _StickyRegionMemory,
        output_queue: queue.Queue[Any] | None,
        counters: dict[str, int],
        counter_lock: threading.Lock,
        pipeline_started: float,
        fps: float,
        delay_frames: int,
        force_flush: bool,
        stop_event: threading.Event,
        on_frame: Callable[[FrameStats], None] | None,
        on_preview: Callable[[Any, FrameStats], None] | None,
        emit_log: Callable[[str], None],
    ) -> None:
        while pending_packets and (force_flush or len(pending_packets) > delay_frames):
            packet = pending_packets.popleft()
            detections, matched_result = _select_render_state(packet.frame_index, detection_history)
            detections = sticky_memory.apply(packet.frame_index, detections)
            with self._state_lock:
                renderer = self._renderer
                debug_enabled = self._config.debug
                realtime_enabled = self._config.realtime.enabled
                ocr_engine = self._ocr
            masked = renderer.apply(packet.frame, detections)
            with counter_lock:
                total_frame_drops = counters["capture_drops"] + counters["lag_drops"] + counters["output_drops"]
            lag_ms = max(0.0, (time.perf_counter() - pipeline_started - (packet.frame_index / fps)) * 1000.0) if fps > 0 else 0.0
            stats = FrameStats(
                frame_index=packet.frame_index,
                ocr_region_count=matched_result.ocr_region_count if matched_result is not None else 0,
                pii_detection_count=matched_result.pii_detection_count if matched_result is not None else 0,
                tracked_detection_count=len(detections),
                dropped_frame_count=total_frame_drops,
                ocr_mode=matched_result.ocr_mode if matched_result is not None else "skip",
                lag_ms=lag_ms,
                ocr_device=ocr_engine.resolved_device,
                detections=_clone_detections(detections),
            )
            if output_queue is not None:
                if realtime_enabled:
                    dropped = _put_latest(output_queue, (packet.frame_index, masked, stats))
                    if dropped:
                        with counter_lock:
                            counters["output_drops"] += dropped
                else:
                    _put_blocking(output_queue, (packet.frame_index, masked, stats), stop_event)

            if on_preview is not None:
                on_preview(masked.copy(), stats)
            if on_frame is not None:
                on_frame(stats)
            if debug_enabled and packet.frame_index % 30 == 0:
                detection_summary = ",".join(sanitize_text(item.text, item.entity_type, debug=True) for item in detections[:3])
                emit_log(
                    f"debug frame={packet.frame_index} ocr_scheduled={stats.ocr_mode} "
                    f"tracked={len(detections)} lag_ms={lag_ms:.1f} "
                    f"dropped_total={total_frame_drops} device={ocr_engine.resolved_device} "
                    f"detections={detection_summary or 'none'}"
                )

    def _build_roi_bboxes(self, frame: Any, tracked: list[Detection]) -> list[BBox]:
        frame_height, frame_width = frame.shape[:2]
        if not tracked:
            return _build_low_res_focus_rois(
                frame_width=frame_width,
                frame_height=frame_height,
                region_names=self._config.ocr.focus_region_names,
                enabled=self._config.ocr.low_res_enhancement_enabled and max(frame_width, frame_height) <= self._config.ocr.low_res_trigger_max_side,
            )
        rois: list[BBox] = []
        for detection in tracked[: self._config.ocr.max_roi_count]:
            rois.append(
                _expand_bbox(
                    detection.bbox,
                    padding=self._config.ocr.roi_padding,
                    frame_width=frame_width,
                    frame_height=frame_height,
                )
            )
        merged = _merge_bboxes(rois, gap=self._config.ocr.roi_merge_gap)
        total_area = sum(max(0, x2 - x1) * max(0, y2 - y1) for x1, y1, x2, y2 in merged)
        frame_area = max(1, frame_width * frame_height)
        if total_area / frame_area > self._config.ocr.max_roi_area_ratio:
            return []
        return merged[: self._config.ocr.max_roi_count]

    def _drop_stale_capture_frames(
        self,
        capture_queue: queue.Queue[Any],
        current_frame_index: int,
        fps: float,
        pipeline_started: float,
    ) -> int:
        if not self._config.realtime.enabled or not self._config.realtime.drop_frames_when_behind or fps <= 0:
            return 0
        lag_frames = max(0.0, (time.perf_counter() - pipeline_started - (current_frame_index / fps)) * fps)
        if lag_frames <= self._config.realtime.max_lag_frames:
            return 0
        dropped = 0
        while dropped < self._config.realtime.max_drop_batch:
            try:
                item = capture_queue.get_nowait()
            except queue.Empty:
                break
            if item is _STOP:
                _offer_sentinel(capture_queue)
                break
            dropped += 1
        return dropped

    def _recommend_process_interval(self, fps: float, base_interval: int, ocr_elapsed_ms: float) -> int:
        if fps <= 0 or ocr_elapsed_ms <= 0:
            return base_interval
        adaptive_frames = math.ceil((ocr_elapsed_ms / 1000.0) * fps * self._config.ocr.adaptive_interval_factor)
        max_frames = max(1, int(self._config.ocr.adaptive_interval_max_frames))
        adaptive_frames = min(adaptive_frames, max_frames)
        return max(base_interval, adaptive_frames)

    def _build_grouped_mask_detections(
        self,
        regions: list[TextRegion],
        detections: list[Detection],
    ) -> list[Detection]:
        if not regions or not detections:
            return detections
        rows = _group_text_regions_into_rows(regions)
        if not rows:
            return detections

        row_targets: list[Detection] = []
        for row in rows:
            row_detections = _select_row_detections(row, detections)
            if not row_detections:
                continue
            row_targets.append(_build_row_mask_detection(row, row_detections))

        if not row_targets:
            return detections

        block_targets = _merge_row_targets_to_blocks(row_targets)
        return block_targets or row_targets


def _put_latest(target_queue: queue.Queue[Any], item: Any) -> int:
    dropped = 0
    while True:
        try:
            target_queue.put_nowait(item)
            return dropped
        except queue.Full:
            try:
                removed = target_queue.get_nowait()
            except queue.Empty:
                continue
            if removed is _STOP:
                target_queue.put_nowait(_STOP)
                raise RuntimeError("attempted to drop stop sentinel from a full queue")
            dropped += 1


def _clip_debug_text(text: str, limit: int = 24) -> str:
    compact = " ".join((text or "").split())
    if len(compact) <= limit:
        return compact
    return compact[: max(0, limit - 3)] + "..."


def _format_debug_regions(regions: list[TextRegion], limit: int = 4) -> str:
    if not regions:
        return "none"
    samples = [f"'{_clip_debug_text(region.text)}'@{region.score:.2f}" for region in regions[:limit]]
    if len(regions) > limit:
        samples.append(f"+{len(regions) - limit} more")
    return " | ".join(samples)


def _format_debug_detections(detections: list[Detection], limit: int = 4) -> str:
    if not detections:
        return "none"
    samples: list[str] = []
    for detection in detections[:limit]:
        reason = str(detection.metadata.get("reason") or "-")
        samples.append(
            f"{detection.entity_type}:'{_clip_debug_text(detection.text)}' "
            f"score={detection.score:.2f} reason={reason}"
        )
    if len(detections) > limit:
        samples.append(f"+{len(detections) - limit} more")
    return " | ".join(samples)


def _format_debug_ocr_message(
    frame_index: int,
    ocr_mode: str,
    elapsed_ms: float,
    regions: list[TextRegion],
    detections: list[Detection],
) -> str:
    return (
        f"[DEBUG OCR] frame={frame_index} mode={ocr_mode} elapsed_ms={elapsed_ms:.1f} "
        f"regions={len(regions)} texts={_format_debug_regions(regions)} "
        f"matches={len(detections)} hits={_format_debug_detections(detections)}"
    )


def _format_llm_review_message(frame_index: int, event: LlmReviewEvent) -> str:
    candidate = event.candidate_entity or "NONE"
    entity = event.entity_type or "NONE"
    text_summary = sanitize_text(event.text, entity if entity != "NONE" else candidate, debug=True)
    if event.outcome == "decision":
        return (
            f"[LLM REVIEW] frame={frame_index} mode={event.mode} candidate={candidate} "
            f"outcome=decision mask={event.mask} entity={entity} "
            f"confidence={event.confidence:.2f} reason={_clip_debug_text(event.reason, 48)} "
            f"cached={str(event.cached).lower()} text={text_summary}"
        )
    return (
        f"[LLM REVIEW] frame={frame_index} mode={event.mode} candidate={candidate} "
        f"outcome={event.outcome} text={text_summary}"
    )


def _put_blocking(target_queue: queue.Queue[Any], item: Any, stop_event: threading.Event) -> None:
    while not stop_event.is_set():
        try:
            target_queue.put(item, timeout=0.1)
            return
        except queue.Full:
            continue


def _offer_sentinel(target_queue: queue.Queue[Any]) -> None:
    try:
        target_queue.put_nowait(_STOP)
    except queue.Full:
        pass


def _get_config_mtime(config_path: str | None) -> float | None:
    if not config_path:
        return None
    try:
        return Path(config_path).stat().st_mtime
    except OSError:
        return None


def _open_video_capture(source: str) -> tuple[Any, str]:
    import cv2

    if is_ffmpeg_capture_source(source):
        capture_config = parse_ffmpeg_capture_source(source)
        return FfmpegRawReader(source), str(capture_config["description"])

    backend, device = _parse_capture_source(source)
    if backend in {"avfoundation", "camera", "dshow"} and device == "auto":
        resolved_source = _resolve_auto_capture_source()
        capture, resolved_desc = _open_video_capture(resolved_source)
        return capture, f"{backend} auto -> {resolved_source} ({resolved_desc})"
    if backend == "avfoundation":
        if not device.isdigit():
            raise RuntimeError(
                "avfoundation source must use a numeric device index, for example 'avfoundation:1'. "
                "Run `python scripts/list_capture_devices.py --probe` first."
            )
        index = int(device)
        capture = cv2.VideoCapture(index, cv2.CAP_AVFOUNDATION)
        apply_preferred_capture_mode(capture)
        return capture, f"avfoundation device index {index}"
    if backend == "camera":
        if not device.isdigit():
            raise RuntimeError("camera source must use a numeric device index or 'auto', for example 'camera:1'")
        index = int(device)
        if sys.platform == "win32":
            capture = cv2.VideoCapture(index, cv2.CAP_MSMF)
            apply_preferred_capture_mode(capture)
            return capture, f"camera device index {index} (MSMF)"
        capture = cv2.VideoCapture(index)
        apply_preferred_capture_mode(capture)
        return capture, f"camera device index {index}"
    if backend == "dshow":
        if not device.isdigit():
            raise RuntimeError(
                "dshow source must use a numeric device index or 'auto', for example 'dshow:0'. "
                "Run `python scripts/list_capture_devices.py` first."
            )
        index = int(device)
        capture = cv2.VideoCapture(index, cv2.CAP_DSHOW)
        apply_preferred_capture_mode(capture)
        return capture, f"dshow device index {index}"
    return cv2.VideoCapture(source), source


def _resolve_auto_capture_source() -> str:
    devices = list_capture_devices(15)
    selected_source = choose_default_capture_source(devices)
    if not selected_source:
        raise RuntimeError("no capture devices found while resolving an automatic capture source")
    return selected_source


def _parse_capture_source(source: str) -> tuple[str | None, str]:
    if ":" not in source:
        return None, source
    prefix, rest = source.split(":", 1)
    normalized = prefix.strip().lower()
    if normalized in {"avfoundation", "camera", "dshow", "window", "screen", "gdigrab"}:
        return normalized, rest.strip()
    return None, source


def _expand_bbox(bbox: BBox, padding: int, frame_width: int, frame_height: int) -> BBox:
    x1, y1, x2, y2 = bbox
    return (
        max(0, x1 - padding),
        max(0, y1 - padding),
        min(frame_width, x2 + padding),
        min(frame_height, y2 + padding),
    )


def _bbox_width(bbox: BBox) -> int:
    return max(0, bbox[2] - bbox[0])


def _bbox_height(bbox: BBox) -> int:
    return max(0, bbox[3] - bbox[1])


def _bbox_center_x(bbox: BBox) -> float:
    return (bbox[0] + bbox[2]) / 2.0


def _bbox_center_y(bbox: BBox) -> float:
    return (bbox[1] + bbox[3]) / 2.0


def _merge_region_bboxes(regions: list[TextRegion]) -> BBox:
    bbox = regions[0].bbox
    for region in regions[1:]:
        bbox = _merge_boxes(bbox, region.bbox)
    return bbox


def _group_text_regions_into_rows(regions: list[TextRegion]) -> list[list[TextRegion]]:
    if not regions:
        return []
    ordered_regions = sorted(regions, key=lambda item: (_bbox_center_y(item.bbox), item.bbox[0], item.bbox[1]))
    rows: list[list[TextRegion]] = []
    for region in ordered_regions:
        region_center_y = _bbox_center_y(region.bbox)
        region_height = _bbox_height(region.bbox)
        matched_row: list[TextRegion] | None = None
        for row in rows:
            row_centers = [_bbox_center_y(item.bbox) for item in row]
            row_heights = [_bbox_height(item.bbox) for item in row]
            row_center_y = sum(row_centers) / max(1, len(row_centers))
            row_height = max(row_heights) if row_heights else region_height
            tolerance = max(18.0, row_height * 0.9, region_height * 0.9)
            if abs(region_center_y - row_center_y) <= tolerance:
                matched_row = row
                break
        if matched_row is None:
            rows.append([region])
        else:
            matched_row.append(region)

    normalized_rows: list[list[TextRegion]] = []
    for row in rows:
        normalized_rows.append(sorted(row, key=lambda item: (item.bbox[0], item.bbox[1], item.text)))
    normalized_rows.sort(key=lambda row: (_bbox_center_y(_merge_region_bboxes(row)), _merge_region_bboxes(row)[0]))
    return normalized_rows


def _select_row_detections(row: list[TextRegion], detections: list[Detection]) -> list[Detection]:
    row_bbox = _merge_region_bboxes(row)
    row_center_y = _bbox_center_y(row_bbox)
    row_height = _bbox_height(row_bbox)
    row_left, _, row_right, _ = row_bbox
    matched: list[Detection] = []
    for detection in detections:
        detection_center_y = _bbox_center_y(detection.bbox)
        same_row = abs(detection_center_y - row_center_y) <= max(20.0, row_height * 0.7, _bbox_height(detection.bbox))
        near_horizontally = detection.bbox[2] >= row_left - 48 and detection.bbox[0] <= row_right + 48
        if same_row and near_horizontally:
            matched.append(detection)
    return matched


def _select_group_entity_type(detections: list[Detection]) -> str:
    priority = [
        "ID_CARD",
        "PHONE_NUMBER",
        "CUSTOM_ID",
        "ADDRESS",
        "PERSON",
        "CUSTOM_TEXT",
    ]
    grouped_types = {item.entity_type for item in detections if item.entity_type}
    for entity_type in priority:
        if entity_type in grouped_types:
            return entity_type
    if detections:
        best = max(detections, key=lambda item: item.score)
        return best.entity_type or "CUSTOM_TEXT"
    return "CUSTOM_TEXT"


def _build_row_mask_detection(row: list[TextRegion], row_detections: list[Detection]) -> Detection:
    row_bbox = _merge_region_bboxes(row)
    row_text = " ".join(region.text for region in row if (region.text or "").strip())
    source_entities = sorted({item.entity_type for item in row_detections if item.entity_type})
    return Detection(
        entity_type=_select_group_entity_type(row_detections),
        score=max(item.score for item in row_detections),
        bbox=row_bbox,
        text=row_text,
        metadata={
            "reason": "row_group",
            "mask_scope": "row",
            "source_entities": source_entities,
            "source_detection_count": len(row_detections),
        },
    )


def _should_merge_row_targets(current: Detection, candidate: Detection) -> bool:
    current_bbox = current.bbox
    candidate_bbox = candidate.bbox
    vertical_gap = max(0, candidate_bbox[1] - current_bbox[3], current_bbox[1] - candidate_bbox[3])
    max_row_height = max(_bbox_height(current_bbox), _bbox_height(candidate_bbox))
    if vertical_gap > max(28, int(max_row_height * 1.2)):
        return False
    horizontal_overlap = max(0, min(current_bbox[2], candidate_bbox[2]) - max(current_bbox[0], candidate_bbox[0]))
    min_width = max(1, min(_bbox_width(current_bbox), _bbox_width(candidate_bbox)))
    overlap_ratio = horizontal_overlap / float(min_width)
    center_distance = abs(_bbox_center_x(current_bbox) - _bbox_center_x(candidate_bbox))
    max_width = max(_bbox_width(current_bbox), _bbox_width(candidate_bbox))
    return overlap_ratio >= 0.35 or center_distance <= max(48.0, max_width * 0.28)


def _merge_grouped_detections(detections: list[Detection]) -> Detection:
    merged_bbox = detections[0].bbox
    merged_texts: list[str] = []
    merged_entities: set[str] = set()
    merged_rows = 0
    best_score = 0.0
    for detection in detections:
        merged_bbox = _merge_boxes(merged_bbox, detection.bbox)
        if detection.text:
            merged_texts.append(detection.text)
        merged_entities.update(str(item) for item in detection.metadata.get("source_entities", []) if item)
        if detection.entity_type:
            merged_entities.add(detection.entity_type)
        merged_rows += max(1, int(detection.metadata.get("row_count", 1)))
        best_score = max(best_score, detection.score)
    return Detection(
        entity_type=_select_group_entity_type(detections),
        score=best_score,
        bbox=merged_bbox,
        text="\n".join(merged_texts),
        metadata={
            "reason": "block_group",
            "mask_scope": "block",
            "source_entities": sorted(merged_entities),
            "source_detection_count": sum(int(item.metadata.get("source_detection_count", 1)) for item in detections),
            "row_count": merged_rows,
        },
    )


def _merge_row_targets_to_blocks(row_targets: list[Detection]) -> list[Detection]:
    if not row_targets:
        return []
    ordered = sorted(row_targets, key=lambda item: (item.bbox[1], item.bbox[0]))
    grouped: list[list[Detection]] = []
    for target in ordered:
        if grouped and _should_merge_row_targets(grouped[-1][-1], target):
            grouped[-1].append(target)
        else:
            grouped.append([target])

    merged_targets: list[Detection] = []
    for group in grouped:
        if len(group) == 1:
            merged_targets.append(group[0])
        else:
            merged_targets.append(_merge_grouped_detections(group))
    return merged_targets


def _boxes_overlap(a: BBox, b: BBox, gap: int) -> bool:
    ax1, ay1, ax2, ay2 = a
    bx1, by1, bx2, by2 = b
    return not (ax2 + gap < bx1 or bx2 + gap < ax1 or ay2 + gap < by1 or by2 + gap < ay1)


def _merge_boxes(a: BBox, b: BBox) -> BBox:
    return (
        min(a[0], b[0]),
        min(a[1], b[1]),
        max(a[2], b[2]),
        max(a[3], b[3]),
    )


def _merge_bboxes(boxes: list[BBox], gap: int) -> list[BBox]:
    merged: list[BBox] = []
    for box in boxes:
        current = box
        next_merged: list[BBox] = []
        changed = False
        for existing in merged:
            if _boxes_overlap(current, existing, gap):
                current = _merge_boxes(current, existing)
                changed = True
            else:
                next_merged.append(existing)
        next_merged.append(current)
        merged = next_merged
        if changed:
            merged = _merge_bboxes(merged, gap)
    return merged


def _build_low_res_focus_rois(frame_width: int, frame_height: int, region_names: list[str], enabled: bool) -> list[BBox]:
    if not enabled:
        return []
    # Expanded coverage: edges extended to 0%/100% to eliminate blind zones.
    # upper_text covers the title bar / status bar area (top 45%)
    # center_card covers the main content area (full frame minus thin margins)
    # lower_map covers the bottom map/info area (bottom 60%)
    proposals = {
        "upper_text": (
            0,
            0,
            frame_width,
            int(frame_height * 0.45),
        ),
        "center_card": (
            0,
            int(frame_height * 0.05),
            frame_width,
            int(frame_height * 0.95),
        ),
        "lower_map": (
            0,
            int(frame_height * 0.40),
            frame_width,
            frame_height,
        ),
    }
    output: list[BBox] = []
    for name in region_names:
        bbox = proposals.get(name)
        if bbox is not None:
            output.append(bbox)
    return output


def _clone_detections(detections: list[Detection]) -> list[Detection]:
    return [
        Detection(
            entity_type=item.entity_type,
            score=item.score,
            bbox=item.bbox,
            text=item.text,
            metadata=dict(item.metadata),
        )
        for item in detections
    ]


def _append_detection_history_snapshot(
    detection_history: list[tuple[int, list[Detection], OcrResult | None]],
    frame_index: int,
    detections: list[Detection],
    result: OcrResult | None,
) -> None:
    detection_history.append((frame_index, _clone_detections(detections), result))
    if len(detection_history) > 256:
        del detection_history[:-128]


def _select_render_state(
    frame_index: int,
    detection_history: list[tuple[int, list[Detection], OcrResult | None]],
) -> tuple[list[Detection], OcrResult | None]:
    for item_frame_index, detections, result in reversed(detection_history):
        if item_frame_index <= frame_index:
            return _clone_detections(detections), result
    return [], None
