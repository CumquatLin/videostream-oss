from __future__ import annotations

import logging
import os
import shutil
import subprocess
import threading
from pathlib import Path
from urllib.parse import parse_qs, unquote

logger = logging.getLogger(__name__)


def _resolve_ffmpeg_executable() -> str | None:
    explicit_path = os.environ.get("VSD_FFMPEG_PATH") or os.environ.get("FFMPEG_BINARY")
    if explicit_path:
        resolved_path = Path(explicit_path)
        if resolved_path.exists():
            return str(resolved_path)
    system_ffmpeg = shutil.which("ffmpeg")
    if system_ffmpeg:
        return system_ffmpeg
    try:
        import imageio_ffmpeg
    except Exception:
        return None
    try:
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return None


def is_ffmpeg_capture_source(source: str) -> bool:
    normalized = source.strip().lower()
    return normalized.startswith(("window:", "screen:", "gdigrab:"))


def parse_ffmpeg_capture_source(source: str) -> dict[str, object]:
    raw_source = source.strip()
    if ":" not in raw_source:
        raise RuntimeError("ffmpeg capture source must use window:, screen:, or gdigrab:")

    prefix, rest = raw_source.split(":", 1)
    backend = prefix.strip().lower()
    if backend not in {"window", "screen", "gdigrab"}:
        raise RuntimeError(f"unsupported ffmpeg capture source: {prefix}")

    target_text, _, query_text = rest.partition("?")
    target = unquote(target_text).strip()
    query = parse_qs(query_text)
    fps = _parse_positive_float(_first_query_value(query, "fps"), default=30.0)
    width, height = _parse_size(_first_query_value(query, "size"), default=(1280, 720))

    if backend == "window":
        if not target:
            raise RuntimeError("window capture source must include a window title, for example window:OBS")
        return {
            "input": f"title={target}",
            "description": f"window title '{target}'",
            "fps": fps,
            "width": width,
            "height": height,
        }

    if backend == "screen":
        capture_target = target or "desktop"
        return {
            "input": "desktop" if capture_target.lower() == "desktop" else capture_target,
            "description": f"screen '{capture_target}'",
            "fps": fps,
            "width": width,
            "height": height,
        }

    if not target:
        target = "desktop"
    if target.startswith("title=") or target == "desktop":
        gdigrab_input = target
    else:
        gdigrab_input = f"title={target}"
    return {
        "input": gdigrab_input,
        "description": f"gdigrab '{target}'",
        "fps": fps,
        "width": width,
        "height": height,
    }


def _first_query_value(query: dict[str, list[str]], key: str) -> str | None:
    values = query.get(key)
    if not values:
        return None
    return values[0]


def _parse_positive_float(raw_value: str | None, default: float) -> float:
    if not raw_value:
        return default
    try:
        value = float(raw_value)
    except ValueError:
        return default
    return value if value > 0 else default


def _parse_size(raw_value: str | None, default: tuple[int, int]) -> tuple[int, int]:
    if not raw_value:
        return default
    normalized = raw_value.lower().replace("*", "x")
    if "x" not in normalized:
        return default
    width_text, height_text = normalized.split("x", 1)
    try:
        width = int(width_text)
        height = int(height_text)
    except ValueError:
        return default
    if width <= 0 or height <= 0:
        return default
    return width, height


def build_ffmpeg_command(
    output_target: str,
    width: int,
    height: int,
    fps: float,
    codec: str,
    preset: str,
    crf: int,
    bitrate: str = "",
    gop: int = 0,
    executable: str = "ffmpeg",
) -> list[str]:
    is_stream = output_target.startswith(("rtmp://", "rtsp://"))
    is_nvenc = codec.lower() in {"h264_nvenc", "hevc_nvenc"}
    base = [
        executable,
        "-y",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "bgr24",
        "-s",
        f"{width}x{height}",
        "-r",
        f"{fps:.3f}",
        "-i",
        "-",
        "-an",
        "-c:v",
        codec,
        "-preset",
        preset,
    ]
    if is_stream:
        if is_nvenc:
            base += ["-tune", "ll"]
        else:
            base += ["-tune", "zerolatency"]
        effective_bitrate = bitrate or "4M"
        base += ["-b:v", effective_bitrate]
        effective_gop = gop if gop > 0 else max(1, int(fps * 2))
        base += ["-g", str(effective_gop)]
    else:
        if is_nvenc:
            base += ["-cq", str(crf)]
        else:
            base += ["-crf", str(crf)]
    base += ["-pix_fmt", "yuv420p"]

    if output_target.startswith("rtmp://"):
        return base + ["-f", "flv", "-flvflags", "no_duration_filesize", output_target]
    if output_target.startswith("rtsp://"):
        return base + ["-f", "rtsp", "-rtsp_transport", "tcp", output_target]
    return base + [output_target]


def build_ffmpeg_capture_command(source: str, executable: str = "ffmpeg") -> list[str]:
    if os.name != "nt":
        raise RuntimeError("window/screen capture currently uses FFmpeg gdigrab and is only supported on Windows")
    capture_config = parse_ffmpeg_capture_source(source)
    width = int(capture_config["width"])
    height = int(capture_config["height"])
    fps = float(capture_config["fps"])
    scale_filter = (
        f"scale={width}:{height}:force_original_aspect_ratio=decrease,"
        f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2"
    )
    return [
        executable,
        "-hide_banner",
        "-loglevel",
        "warning",
        "-f",
        "gdigrab",
        "-framerate",
        f"{fps:.3f}",
        "-i",
        str(capture_config["input"]),
        "-vf",
        scale_filter,
        "-an",
        "-pix_fmt",
        "bgr24",
        "-f",
        "rawvideo",
        "pipe:1",
    ]


class FfmpegRawReader:
    def __init__(self, source: str) -> None:
        capture_config = parse_ffmpeg_capture_source(source)
        self._source = source
        self._width = int(capture_config["width"])
        self._height = int(capture_config["height"])
        self._fps = float(capture_config["fps"])
        self._process: subprocess.Popen[bytes] | None = None
        self._stderr_thread_running = False
        self._stderr_thread: threading.Thread | None = None

        ffmpeg_executable = _resolve_ffmpeg_executable()
        if ffmpeg_executable is None:
            raise RuntimeError("ffmpeg executable was not found; install ffmpeg or imageio-ffmpeg first.")
        command = build_ffmpeg_capture_command(source, executable=ffmpeg_executable)
        logger.info("Starting FFmpeg capture")
        self._process = subprocess.Popen(
            command,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        self._stderr_thread_running = True
        self._stderr_thread = threading.Thread(target=self._drain_stderr, daemon=True)
        self._stderr_thread.start()

    def isOpened(self) -> bool:
        return self._process is not None and self._process.poll() is None and self._process.stdout is not None

    def get(self, prop_id: int) -> float:
        if prop_id == 3:
            return float(self._width)
        if prop_id == 4:
            return float(self._height)
        if prop_id == 5:
            return float(self._fps)
        return 0.0

    def read(self) -> tuple[bool, object | None]:
        if not self.isOpened() or self._process is None or self._process.stdout is None:
            return False, None
        expected_size = self._width * self._height * 3
        data = self._read_exact(expected_size)
        if len(data) != expected_size:
            return False, None
        try:
            import numpy as np
        except ModuleNotFoundError as exc:
            raise RuntimeError("numpy is required for FFmpeg window capture.") from exc
        frame = np.frombuffer(data, dtype=np.uint8).reshape((self._height, self._width, 3))
        return True, frame

    def release(self) -> None:
        process = self._process
        if process is None:
            return
        try:
            process.terminate()
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
        finally:
            if process.stdout is not None:
                process.stdout.close()
            if self._stderr_thread is not None:
                self._stderr_thread.join(timeout=2)
            if process.stderr is not None:
                process.stderr.close()
            self._process = None

    def _read_exact(self, byte_count: int) -> bytes:
        assert self._process is not None and self._process.stdout is not None
        chunks: list[bytes] = []
        remaining = byte_count
        while remaining > 0:
            chunk = self._process.stdout.read(remaining)
            if not chunk:
                break
            chunks.append(chunk)
            remaining -= len(chunk)
        return b"".join(chunks)

    def _drain_stderr(self) -> None:
        try:
            assert self._process is not None and self._process.stderr is not None
            for line in self._process.stderr:
                text = line.decode("utf-8", errors="replace").rstrip()
                if text:
                    logger.debug("FFmpeg capture diagnostic suppressed")
        except Exception:
            pass
        finally:
            self._stderr_thread_running = False


class FfmpegRawWriter:
    def __init__(
        self,
        output_target: str,
        width: int,
        height: int,
        fps: float,
        codec: str,
        preset: str,
        crf: int,
        bitrate: str = "",
        gop: int = 0,
    ) -> None:
        self._output_target = output_target
        self._width = max(1, int(width))
        self._height = max(1, int(height))
        self._fps = fps if fps > 0 else 25.0
        self._process: subprocess.Popen[bytes] | None = None
        self._writer = None
        self._stderr_thread_running = False
        self._stderr_thread: threading.Thread | None = None

        if not output_target.startswith(("rtmp://", "rtsp://")):
            Path(output_target).parent.mkdir(parents=True, exist_ok=True)

        ffmpeg_executable = _resolve_ffmpeg_executable()
        if ffmpeg_executable is not None:
            command = build_ffmpeg_command(
                output_target,
                width=self._width,
                height=self._height,
                fps=self._fps,
                codec=codec,
                preset=preset,
                crf=crf,
                bitrate=bitrate,
                gop=gop,
                executable=ffmpeg_executable,
            )
            logger.info("Starting FFmpeg encoder (%s)", codec)
            self._process = subprocess.Popen(
                command,
                stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
            )
            self._stderr_thread_running = True
            self._stderr_thread = threading.Thread(target=self._drain_stderr, daemon=True)
            self._stderr_thread.start()
            return

        if output_target.startswith(("rtmp://", "rtsp://")):
            raise RuntimeError("ffmpeg executable was not found in PATH, so streaming output is unavailable.")

        self._init_opencv_writer()

    def _init_opencv_writer(self) -> None:
        try:
            import cv2
        except ModuleNotFoundError as exc:
            raise RuntimeError("Neither ffmpeg nor OpenCV video writing support is available.") from exc
        fourcc_candidates = ("mp4v", "avc1", "XVID", "MJPG")
        output_path = str(Path(self._output_target))
        for fourcc_name in fourcc_candidates:
            writer = cv2.VideoWriter(
                output_path,
                cv2.VideoWriter_fourcc(*fourcc_name),
                self._fps,
                (self._width, self._height),
            )
            if writer.isOpened():
                logger.warning(
                    "ffmpeg not found; falling back to OpenCV VideoWriter with codec %s for %s",
                    fourcc_name,
                    output_path,
                )
                self._writer = writer
                return
            writer.release()
        raise RuntimeError("ffmpeg executable was not found and OpenCV VideoWriter could not open the output file.")

    def _drain_stderr(self) -> None:
        try:
            assert self._process is not None and self._process.stderr is not None
            for line in self._process.stderr:
                text = line.decode("utf-8", errors="replace").rstrip()
                if self._output_target:
                    text = text.replace(self._output_target, "[output]")
                if "://" in text:
                    continue
                if not text:
                    continue
                text_lower = text.lower()
                if any(kw in text_lower for kw in ("error", "failed", "invalid", "could not")):
                    logger.error("[ffmpeg] %s", text)
                elif any(kw in text_lower for kw in ("warning", "deprecated")):
                    logger.warning("[ffmpeg] %s", text)
                else:
                    logger.debug("[ffmpeg] %s", text)
        except Exception:
            pass
        finally:
            self._stderr_thread_running = False

    def write(self, frame_bytes: bytes) -> None:
        if self._process is not None:
            if self._process.stdin is None:
                raise RuntimeError("ffmpeg stdin is not available")
            try:
                self._process.stdin.write(frame_bytes)
                return
            except BrokenPipeError:
                raise RuntimeError(
                    "FFmpeg process has terminated. Check logs for ffmpeg errors. "
                    f"Return code: {self._process.poll()}"
                ) from None

        if self._writer is None:
            raise RuntimeError("video writer is not initialized")

        try:
            import numpy as np
        except ModuleNotFoundError as exc:
            raise RuntimeError("numpy is required for OpenCV output fallback.") from exc

        frame = np.frombuffer(frame_bytes, dtype=np.uint8)
        expected_size = self._height * self._width * 3
        if frame.size != expected_size:
            raise RuntimeError(
                f"unexpected frame size for OpenCV output fallback: got {frame.size}, expected {expected_size}"
            )
        frame = frame.reshape((self._height, self._width, 3))
        self._writer.write(frame)

    def close(self) -> None:
        process = self._process
        if process is not None:
            if process.stdin is not None:
                try:
                    process.stdin.close()
                except BrokenPipeError:
                    pass
            try:
                return_code = process.wait(timeout=30)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
                raise
            finally:
                if self._stderr_thread is not None:
                    self._stderr_thread.join(timeout=2)
                if process.stderr is not None:
                    process.stderr.close()
                self._process = None
            if return_code != 0:
                raise RuntimeError(f"FFmpeg failed to finalize the output (exit code {return_code})")
            logger.info("FFmpeg finished successfully")
            return

        if self._writer is not None:
            self._writer.release()
            logger.info("OpenCV VideoWriter finished successfully")
