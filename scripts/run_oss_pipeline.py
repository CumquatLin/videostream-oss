#!/usr/bin/env python3
from __future__ import annotations

import argparse
import queue
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PYTHON_ROOT = ROOT / "python"
if str(PYTHON_ROOT) not in sys.path:
    sys.path.insert(0, str(PYTHON_ROOT))

def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run the open-source privacy masking MVP pipeline.")
    parser.add_argument(
        "--config",
        default=str(ROOT / "config" / "open_source_pipeline.json"),
        help="Path to the pipeline config file.",
    )
    parser.add_argument("--input", help="Override the configured input source.")
    parser.add_argument("--output", help="Override the configured output target (file / rtmp:// / rtsp://).")
    parser.add_argument("--max-frames", type=int, default=None, help="Optional frame limit for smoke runs.")
    parser.add_argument("--disable-presidio", action="store_true", help="Disable Presidio and use regex/keywords only.")
    parser.add_argument("--verbose", action="store_true", help="Print per-frame statistics.")
    parser.add_argument("--preview", action="store_true", help="Force local preview window output.")
    parser.add_argument("--no-preview", action="store_true", help="Disable local preview window output.")
    parser.add_argument("--mode", choices=["rules", "combined", "llm"], help="Privacy classification mode.")
    parser.add_argument("--llm-model", help="Override the Ollama/LLM model name, for example qwen3:4b.")
    parser.add_argument("--llm-endpoint", help="Override the Ollama chat endpoint.")
    parser.add_argument("--llm-think", action="store_true", help="Enable LLM thinking mode. Slower, usually not recommended for realtime.")
    return parser.parse_args()


def _is_live_capture_source(source: str) -> bool:
    normalized = source.strip().lower()
    return normalized.startswith(("avfoundation:", "camera:", "dshow:"))


def main() -> int:
    from vsd_oss.config import load_config
    from vsd_oss.pipeline import VideoPrivacyPipeline

    args = parse_args()
    config = load_config(args.config)
    explicit_output = args.output is not None
    if args.input:
        config.input.source = args.input
    if args.output:
        config.output.target = args.output
    if args.disable_presidio:
        config.privacy.enable_presidio = False
    if args.mode:
        config.privacy.mode = args.mode
        config.llm.enabled = args.mode in {"llm", "combined"}
    if args.llm_model:
        config.llm.model = args.llm_model
    if args.llm_endpoint:
        config.llm.endpoint = args.llm_endpoint
    if args.llm_think:
        config.llm.think = True

    # --- Preview + output are independent; both can be active at the same time ---
    is_live = _is_live_capture_source(config.input.source)
    preview_enabled = (args.preview or (is_live and not args.no_preview)) and not args.no_preview

    # Only clear output.target when the user did NOT explicitly set --output
    # and no output was configured.  This allows --preview --output rtmp://... to work.
    if not explicit_output and not config.output.target.strip() and is_live and not args.no_preview:
        # Live source with no output configured: preview-only by default
        pass  # config.output.target is already empty

    pipeline = VideoPrivacyPipeline(config, config_path=args.config)
    cancel_event = threading.Event()

    # --- Thread-safe preview: render_worker -> queue -> main thread cv2.imshow ---
    preview_queue: queue.Queue[tuple[object, object] | None] = queue.Queue(maxsize=2)

    def on_preview(frame, stats) -> None:
        """Called from render_worker thread; puts frame into queue for main thread."""
        if not preview_enabled:
            return
        try:
            # Non-blocking: drop stale frames if main thread is slow
            preview_queue.put_nowait((frame, stats))
        except queue.Full:
            # Discard oldest frame to keep preview responsive
            try:
                preview_queue.get_nowait()
            except queue.Empty:
                pass
            try:
                preview_queue.put_nowait((frame, stats))
            except queue.Full:
                pass

    def on_frame(stats) -> None:
        if args.verbose:
            print(
                f"frame={stats.frame_index} ocr_regions={stats.ocr_region_count} "
                f"pii={stats.pii_detection_count} tracked={stats.tracked_detection_count} "
                f"mode={stats.ocr_mode} lag_ms={stats.lag_ms:.1f} "
                f"dropped={stats.dropped_frame_count} device={stats.ocr_device}"
            )

    print(f"classifier_mode={config.privacy.mode}")
    if config.llm.enabled:
        print(f"llm_model={config.llm.model} llm_endpoint={config.llm.endpoint}")
    output_desc = config.output.target.strip() or "(none)"
    print(f"output={output_desc}  preview={'on' if preview_enabled else 'off'}")

    # --- Start pipeline in a background thread so main thread can run the preview loop ---
    pipeline_thread = threading.Thread(
        target=pipeline.run,
        kwargs=dict(
            max_frames=args.max_frames,
            on_frame=on_frame,
            on_preview=on_preview,
            cancel_event=cancel_event,
        ),
        daemon=True,
    )
    pipeline_thread.start()

    # --- Main thread: OpenCV preview window event loop ---
    import cv2

    # Detect whether OpenCV has a working GUI backend
    _has_gui = True
    try:
        cv2.setWindowTitle("VSD", "")  # probe — will raise if no backend
        cv2.destroyWindow("VSD")
    except cv2.error:
        _has_gui = False

    if preview_enabled and not _has_gui:
        print("WARNING: OpenCV has no GUI backend (headless environment). Preview disabled.")
        preview_enabled = False

    try:
        while pipeline_thread.is_alive() and not cancel_event.is_set():
            if not preview_enabled:
                # No preview: just wait for pipeline to finish
                pipeline_thread.join(timeout=0.5)
                continue
            try:
                item = preview_queue.get(timeout=0.1)
            except queue.Empty:
                continue

            if item is None:
                break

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
        if _has_gui:
            try:
                cv2.destroyAllWindows()
            except cv2.error:
                pass

    # Wait for pipeline to finish
    pipeline_thread.join(timeout=5)

    if config.output.target.strip():
        print(f"completed. output={config.output.target}")
    elif preview_enabled:
        print("completed. preview-only mode finished.")
    else:
        print("completed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
