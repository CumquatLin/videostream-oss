#!/usr/bin/env python3
from __future__ import annotations

import argparse
import os
import queue
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PYTHON_ROOT = ROOT / "python"
if str(PYTHON_ROOT) not in sys.path:
    sys.path.insert(0, str(PYTHON_ROOT))

def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run the open-source privacy masking MVP pipeline.")
    parser.add_argument(
        "--config",
        default=str(ROOT / "config" / "open_source_pipeline.json"),
        help="Path to the pipeline config file.",
    )
    parser.add_argument(
        "--input",
        help="Override the configured input source. Windows app capture: window:TITLE?size=1280x720&fps=30.",
    )
    parser.add_argument("--output", help="Override the configured output target (file / rtmp:// / rtsp://).")
    parser.add_argument("--max-frames", type=int, default=None, help="Optional frame limit for smoke runs.")
    parser.add_argument("--disable-presidio", action="store_true", help="Disable Presidio and use regex/keywords only.")
    parser.add_argument("--verbose", action="store_true", help="Print per-frame statistics.")
    parser.add_argument("--preview", action="store_true", help="Force local preview window output.")
    parser.add_argument(
        "--preview-only",
        action="store_true",
        help="Force local realtime preview without writing any output file or stream.",
    )
    parser.add_argument("--no-preview", action="store_true", help="Disable local preview window output.")
    parser.add_argument("--mode", choices=["rules", "combined", "llm"], help="Privacy classification mode.")
    parser.add_argument(
        "--superpower-mode",
        choices=["high_speed", "high_security", "high-speed", "high-security"],
        help="Apply the superpower profile for name detection and privacy review.",
    )
    parser.add_argument("--llm-model", help="Override the Ollama/LLM model name, for example qwen3:4b.")
    parser.add_argument("--llm-endpoint", help="Override the Ollama chat endpoint.")
    parser.add_argument("--cloud-api-key", help="Optional API key. Prefer --cloud-api-key-env to keep it out of shell history.")
    parser.add_argument("--cloud-api-key-env", metavar="VAR", help="Read the LLM API key from a named environment variable.")
    parser.add_argument("--cloud-api-key-header", default="Authorization", help="Header name for cloud API key.")
    parser.add_argument(
        "--custom-mask-terms",
        help="Comma/newline-separated custom masking terms, for example '项目代号A,内部编号42'.",
    )
    parser.add_argument("--enable-custom-mask-terms", action="store_true", help="Enable custom masking terms.")
    parser.add_argument("--disable-custom-mask-terms", action="store_true", help="Disable custom masking terms.")
    parser.add_argument(
        "--mask-replacement-texts",
        help="Comma/newline-separated replacement texts, for example '***,###,██'.",
    )
    parser.add_argument("--enable-mask-replacement", action="store_true", help="Enable replacement-text masking.")
    parser.add_argument("--disable-mask-replacement", action="store_true", help="Disable replacement-text masking.")
    parser.add_argument("--llm-think", action="store_true", help="Enable LLM thinking mode. Slower, usually not recommended for realtime.")
    parser.add_argument(
        "--strict-realtime",
        action="store_true",
        help="Prioritize recall for realtime preview by running OCR every frame with capped adaptive interval.",
    )
    return parser.parse_args(argv)


def _is_live_capture_source(source: str) -> bool:
    normalized = source.strip().lower()
    return normalized.startswith(("avfoundation:", "camera:", "dshow:", "window:", "screen:", "gdigrab:"))


def _resolve_preview_enabled(args: argparse.Namespace, source: str) -> bool:
    if args.no_preview:
        return False
    if args.preview_only:
        return True
    return bool(args.preview or _is_live_capture_source(source))


def _parse_multi_terms(raw: str | None) -> list[str]:
    if not raw:
        return []
    output: list[str] = []
    for line in raw.splitlines():
        for chunk in line.replace("，", ",").split(","):
            term = chunk.strip()
            if term and term not in output:
                output.append(term)
    return output


def _normalize_superpower_mode(mode: str | None) -> str | None:
    normalized = (mode or "").strip().lower()
    if normalized in {"high-speed", "high_speed"}:
        return "high_speed"
    if normalized in {"high-security", "high_security"}:
        return "high_security"
    return None


def _is_local_endpoint(endpoint: str) -> bool:
    normalized = (endpoint or "").strip().lower()
    if not normalized:
        return True
    return any(local in normalized for local in ("127.0.0.1", "localhost", "::1"))


def _apply_superpower_profile(config, mode: str) -> None:
    normalized = _normalize_superpower_mode(mode)
    if normalized == "high_speed":
        config.privacy.mode = "rules"
        config.privacy.name_detection_mode = "high_speed"
        config.privacy.sticky_mask_enabled = True
        config.privacy.sticky_mask_frames = max(config.privacy.sticky_mask_frames, 180)
        config.privacy.sticky_mask_padding = max(config.privacy.sticky_mask_padding, 12)
        config.privacy.sticky_mask_right_expand = max(config.privacy.sticky_mask_right_expand, 260)
        config.privacy.sticky_mask_min_score = min(config.privacy.sticky_mask_min_score, 0.45)
        config.llm.enabled = False
        config.ocr.threshold = min(config.ocr.threshold, 0.35)
        config.ocr.max_side_len = min(max(config.ocr.max_side_len, 960), 1280)
        config.ocr.process_every_n_frames = 1
        config.ocr.full_frame_interval = 1
        config.ocr.adaptive_interval_factor = min(config.ocr.adaptive_interval_factor, 1.0)
        config.ocr.adaptive_interval_max_frames = min(config.ocr.adaptive_interval_max_frames, 3)
        config.ocr.low_res_enhancement_enabled = True
        config.realtime.enabled = True
        config.realtime.pace_to_input_fps = True
        config.realtime.drop_frames_when_behind = False
        return

    if normalized == "high_security":
        config.privacy.mode = "combined"
        config.privacy.name_detection_mode = "high_security"
        config.privacy.sticky_mask_enabled = True
        config.privacy.sticky_mask_frames = max(config.privacy.sticky_mask_frames, 240)
        config.privacy.sticky_mask_padding = max(config.privacy.sticky_mask_padding, 14)
        config.privacy.sticky_mask_right_expand = max(config.privacy.sticky_mask_right_expand, 320)
        config.privacy.sticky_mask_min_score = min(config.privacy.sticky_mask_min_score, 0.35)
        config.llm.enabled = True
        config.llm.provider = "cloud"
        config.llm.allow_promotion_without_rule = True
        config.llm.security_review_all_texts = True
        config.llm.max_reviews_per_frame = max(config.llm.max_reviews_per_frame, 10)
        config.llm.combined_fast_threshold = min(config.llm.combined_fast_threshold, 0.55)
        config.ocr.threshold = min(config.ocr.threshold, 0.3)
        config.ocr.process_every_n_frames = 1
        config.ocr.full_frame_interval = 1
        config.ocr.low_res_enhancement_enabled = True
        config.ocr.heavy_retry_enabled = True
        config.realtime.enabled = True
        config.realtime.pace_to_input_fps = True
        config.realtime.drop_frames_when_behind = False


def _apply_runtime_overrides(config, args: argparse.Namespace) -> None:
    if getattr(args, "input", None):
        config.input.source = args.input
    if _is_live_capture_source(config.input.source) or config.input.source.lower().startswith(("rtsp://", "rtmp://")):
        config.realtime.enabled = True
    if getattr(args, "output", None) is not None:
        config.output.target = args.output
    if getattr(args, "disable_presidio", False):
        config.privacy.enable_presidio = False
    if getattr(args, "mode", None):
        config.privacy.mode = args.mode
        config.llm.enabled = args.mode in {"llm", "combined"}
    if getattr(args, "superpower_mode", None):
        _apply_superpower_profile(config, args.superpower_mode)
    if getattr(args, "llm_model", None):
        config.llm.model = args.llm_model
    if getattr(args, "llm_endpoint", None):
        config.llm.endpoint = args.llm_endpoint
    if getattr(args, "cloud_api_key_env", None):
        config.llm.api_key = os.environ.get(args.cloud_api_key_env, "")
        if not config.llm.api_key:
            raise ValueError("The requested API key environment variable is not set.")
    elif getattr(args, "cloud_api_key", None):
        config.llm.api_key = args.cloud_api_key
    if getattr(args, "cloud_api_key_header", None):
        config.llm.api_key_header = args.cloud_api_key_header
    custom_terms = _parse_multi_terms(getattr(args, "custom_mask_terms", None))
    if custom_terms:
        config.privacy.custom_mask_terms = custom_terms
        config.privacy.custom_mask_terms_enabled = True
    if getattr(args, "enable_custom_mask_terms", False):
        config.privacy.custom_mask_terms_enabled = True
    if getattr(args, "disable_custom_mask_terms", False):
        config.privacy.custom_mask_terms_enabled = False
    replacement_texts = _parse_multi_terms(getattr(args, "mask_replacement_texts", None))
    if replacement_texts:
        config.mask.replacement_text_candidates = replacement_texts
        config.mask.replacement_text = replacement_texts[0]
        config.mask.replacement_text_enabled = True
        config.mask.replacement_text_strategy = "cycle"
    if getattr(args, "enable_mask_replacement", False):
        config.mask.replacement_text_enabled = True
    if getattr(args, "disable_mask_replacement", False):
        config.mask.replacement_text_enabled = False
    if getattr(args, "llm_think", False):
        config.llm.think = True
    if getattr(args, "preview_only", False):
        # Preview-only mode must not write files or streams.
        config.output.target = ""
        config.output.stream_url = ""
        # Keep file playback aligned to source FPS for realtime-style preview.
        if not _is_live_capture_source(config.input.source):
            config.realtime.enabled = True
            config.realtime.pace_to_input_fps = True
            config.realtime.drop_frames_when_behind = False
            # CPU-friendly defaults for screen-recorded file preview:
            # keep OCR latency bounded while preserving address/phone recall.
            config.ocr.max_side_len = min(config.ocr.max_side_len, 640)
            config.ocr.threshold = min(config.ocr.threshold, 0.35)
            config.ocr.adaptive_interval_max_frames = min(config.ocr.adaptive_interval_max_frames, 20)
            config.tracker.ttl_frames = max(config.tracker.ttl_frames, 45)
        # Favor fresh OCR tasks/results in preview mode.
        config.realtime.capture_queue_size = min(config.realtime.capture_queue_size, 4)
        config.realtime.ocr_queue_size = 1
        config.realtime.ocr_result_queue_size = min(config.realtime.ocr_result_queue_size, 2)
        config.realtime.output_queue_size = min(config.realtime.output_queue_size, 4)
    if getattr(args, "strict_realtime", False):
        # Keep OCR cadence dense enough to avoid long blind windows.
        config.realtime.enabled = True
        config.realtime.pace_to_input_fps = True
        config.realtime.drop_frames_when_behind = False
        config.realtime.capture_queue_size = min(config.realtime.capture_queue_size, 3)
        config.realtime.ocr_queue_size = 1
        config.realtime.ocr_result_queue_size = 1
        config.realtime.output_queue_size = min(config.realtime.output_queue_size, 3)
        config.ocr.process_every_n_frames = 1
        config.ocr.full_frame_interval = 1
        config.ocr.adaptive_interval_max_frames = 3
        config.ocr.adaptive_interval_factor = min(config.ocr.adaptive_interval_factor, 1.0)
        config.ocr.threshold = min(config.ocr.threshold, 0.35)
        config.ocr.max_side_len = max(config.ocr.max_side_len, 1280)
        config.ocr.low_res_enhancement_enabled = True
        config.ocr.low_res_trigger_max_side = max(config.ocr.low_res_trigger_max_side, 2160)


def _has_opencv_gui_backend() -> bool:
    try:
        import cv2
    except ModuleNotFoundError:
        return False
    try:
        cv2.namedWindow("VSD_GUI_PROBE")
        cv2.destroyWindow("VSD_GUI_PROBE")
        return True
    except cv2.error:
        return False


def main(argv: list[str] | None = None) -> int:
    from vsd_oss.config import load_config
    from vsd_oss.pipeline import VideoPrivacyPipeline

    args = parse_args(argv)
    config = load_config(args.config)
    _apply_runtime_overrides(config, args)

    # --- Preview + output are independent; both can be active at the same time ---
    preview_enabled = _resolve_preview_enabled(args, config.input.source)
    if args.preview_only and args.output is not None and str(args.output).strip():
        print("INFO: --preview-only is enabled, so --output is ignored.")

    def on_frame(stats) -> None:
        if args.verbose:
            print(
                f"frame={stats.frame_index} ocr_regions={stats.ocr_region_count} "
                f"pii={stats.pii_detection_count} tracked={stats.tracked_detection_count} "
                f"mode={stats.ocr_mode} lag_ms={stats.lag_ms:.1f} "
                f"dropped={stats.dropped_frame_count} device={stats.ocr_device}"
            )

    if preview_enabled and not _has_opencv_gui_backend():
        print("WARNING: OpenCV has no GUI backend (headless environment). Preview disabled.")
        preview_enabled = False

    print(f"classifier_mode={config.privacy.mode}")
    if config.llm.enabled:
        print(f"llm_model={config.llm.model}")
    if _normalize_superpower_mode(args.superpower_mode) == "high_security" and _is_local_endpoint(config.llm.endpoint):
        print("INFO: using the local LLM endpoint for review.")
    output_desc = config.output.target.strip() or "(none)"
    if "://" in output_desc:
        output_desc = "(stream)"
    print(f"output={output_desc}  preview={'on' if preview_enabled else 'off'}")

    pipeline = VideoPrivacyPipeline(config, config_path=args.config)
    cancel_event = threading.Event()

    if not preview_enabled:
        try:
            pipeline.run(
                max_frames=args.max_frames,
                on_frame=on_frame,
                on_preview=None,
                on_log=print,
                cancel_event=cancel_event,
            )
        except KeyboardInterrupt:
            cancel_event.set()
            return 130
        except BaseException as exc:
            print(f"ERROR: pipeline failed: {exc}", file=sys.stderr)
            return 1
        if config.output.target.strip():
            print(f"completed. output={output_desc}")
        else:
            print("completed.")
        return 0

    # --- Preview mode: render_worker -> queue -> main thread cv2.imshow ---
    import cv2

    preview_queue: queue.Queue[tuple[object, object] | None] = queue.Queue(maxsize=2)
    worker_error: list[BaseException] = []

    def on_preview(frame, stats) -> None:
        try:
            preview_queue.put_nowait((frame, stats))
        except queue.Full:
            try:
                preview_queue.get_nowait()
            except queue.Empty:
                pass
            try:
                preview_queue.put_nowait((frame, stats))
            except queue.Full:
                pass

    def _run_pipeline_worker() -> None:
        try:
            pipeline.run(
                max_frames=args.max_frames,
                on_frame=on_frame,
                on_preview=on_preview,
                on_log=print,
                cancel_event=cancel_event,
            )
        except BaseException as exc:
            worker_error.append(exc)
            cancel_event.set()

    pipeline_thread = threading.Thread(target=_run_pipeline_worker, daemon=True)
    pipeline_thread.start()

    try:
        while pipeline_thread.is_alive() and not cancel_event.is_set():
            try:
                item = preview_queue.get(timeout=0.1)
            except queue.Empty:
                continue
            frame, stats = item
            overlay = frame.copy()
            cv2.putText(
                overlay,
                f"frame={stats.frame_index} tracked={stats.tracked_detection_count} lag={stats.lag_ms:.0f}ms",
                (16, 28),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.7,
                (0, 255, 0),
                2,
                cv2.LINE_AA,
            )
            cv2.imshow("VSD Live Preview", overlay)
            key = cv2.waitKey(1) & 0xFF
            if key in (27, ord("q")):
                cancel_event.set()
                break
    except KeyboardInterrupt:
        cancel_event.set()
    finally:
        pipeline_thread.join()
        try:
            cv2.destroyAllWindows()
        except cv2.error:
            pass

    if worker_error:
        print(f"ERROR: pipeline failed: {worker_error[0]}", file=sys.stderr)
        return 1

    if config.output.target.strip():
        print(f"completed. output={output_desc}")
    else:
        print("completed. preview-only mode finished.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
