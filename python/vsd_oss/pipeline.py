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
from .capture_devices import choose_default_capture_source, list_capture_devices
from .ffmpeg_io import FfmpegRawWriter
from .masking import MaskRenderer
from .models import BBox, Detection, FramePacket, FrameStats, OcrResult, OcrTask
from .ocr_engine import PaddleOcrEngine
from .pii import PrivacyClassifier, sanitize_text
from .tracking import TrackingManager

_STOP = object()


class VideoPrivacyPipeline:
    def __init__(self, config: PipelineConfig, config_path: str | None = None) -> None:
        self._state_lock = threading.Lock()
        config.llm.enabled = config.privacy.mode in {"llm", "combined"}
        self._config = config
        self._config_path = str(config_path) if config_path else None
        self._config_mtime = _get_config_mtime(self._config_path)
        self._ocr = PaddleOcrEngine(config.ocr)
        self._classifier = PrivacyClassifier(config.privacy, config.llm)
        self._tracker = TrackingManager(config.tracker)
        self._renderer = MaskRenderer(config.mask)

    def switch_mode(self, new_mode: str) -> None:
        normalized_mode = (new_mode or "").strip().lower()
        if normalized_mode not in {"rules", "llm", "combined"}:
            raise ValueError(f"unsupported privacy mode: {new_mode}")
        with self._state_lock:
            self._config.privacy.mode = normalized_mode
            self._config.llm.enabled = normalized_mode in {"llm", "combined"}
            self._classifier.reconfigure(self._config.privacy, self._config.llm)

    def reload_config(self, config_path: str) -> None:
        new_config = load_config(config_path)
        with self._state_lock:
            ocr_changed = self._config.ocr != new_config.ocr
            new_config.llm.enabled = new_config.privacy.mode in {"llm", "combined"}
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
                    regions = ocr_engine.recognize(task.frame, roi_bboxes=task.roi_bboxes if task.ocr_mode == "roi" else None)
                    detections = classifier.classify_regions(regions)
                    elapsed_ms = (time.perf_counter() - started) * 1000.0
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
                detection_history: list[tuple[int, list[Detection], OcrResult]] = []
                pending_packets: deque[FramePacket] = deque()
                process_every = max(1, self._config.ocr.process_every_n_frames)
                next_ocr_frame = 0
                full_frame_interval = max(1, self._config.ocr.full_frame_interval)
                next_full_frame_index = 0
                output_delay_frames = max(0, self._config.realtime.output_delay_frames)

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

                    if not had_ocr_update:
                        current_tracks = self._tracker.update([])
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
                        use_full_frame = (packet.frame_index >= next_full_frame_index and not focus_roi_mode) or not roi_bboxes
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
                    self._emit_ready_packets(
                        pending_packets=pending_packets,
                        detection_history=detection_history,
                        output_queue=output_queue,
                        counters=counters,
                        counter_lock=counter_lock,
                        pipeline_started=pipeline_started,
                        fps=fps,
                        delay_frames=output_delay_frames,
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
        detection_history: list[tuple[int, list[Detection], OcrResult]],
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
        detection_history: list[tuple[int, list[Detection], OcrResult]],
    ) -> tuple[list[Detection], OcrResult | None, int, int]:
        latest_result = item
        with self._state_lock:
            tracker = self._tracker
            full_frame_interval = self._config.ocr.full_frame_interval
        current_tracks = tracker.update(item.detections)
        detection_history.append((item.frame_index, _clone_detections(current_tracks), item))
        if len(detection_history) > 256:
            del detection_history[:-128]
        next_ocr_frame = max(next_ocr_frame, item.frame_index + self._recommend_process_interval(fps, process_every, item.ocr_elapsed_ms))
        if item.ocr_mode == "full":
            next_full_frame_index = max(next_full_frame_index, item.frame_index + (process_every * full_frame_interval))
        return current_tracks, latest_result, next_ocr_frame, next_full_frame_index

    def _emit_ready_packets(
        self,
        pending_packets: deque[FramePacket],
        detection_history: list[tuple[int, list[Detection], OcrResult]],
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
            if debug_enabled:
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
        return max(base_interval, adaptive_frames)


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
        return cv2.VideoCapture(index, cv2.CAP_AVFOUNDATION), f"avfoundation device index {index}"
    if backend == "camera":
        if not device.isdigit():
            raise RuntimeError("camera source must use a numeric device index or 'auto', for example 'camera:1'")
        index = int(device)
        if sys.platform == "win32":
            return cv2.VideoCapture(index, cv2.CAP_MSMF), f"camera device index {index} (MSMF)"
        return cv2.VideoCapture(index), f"camera device index {index}"
    if backend == "dshow":
        if not device.isdigit():
            raise RuntimeError(
                "dshow source must use a numeric device index or 'auto', for example 'dshow:0'. "
                "Run `python scripts/list_capture_devices.py` first."
            )
        index = int(device)
        return cv2.VideoCapture(index, cv2.CAP_DSHOW), f"dshow device index {index}"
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
    if normalized in {"avfoundation", "camera", "dshow"}:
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


def _select_render_state(
    frame_index: int,
    detection_history: list[tuple[int, list[Detection], OcrResult]],
) -> tuple[list[Detection], OcrResult | None]:
    for item_frame_index, detections, result in reversed(detection_history):
        if item_frame_index <= frame_index:
            return _clone_detections(detections), result
    return [], None
