from __future__ import annotations

import logging
import subprocess
import threading
from pathlib import Path

logger = logging.getLogger(__name__)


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
) -> list[str]:
    is_stream = output_target.startswith(("rtmp://", "rtsp://"))
    base = [
        "ffmpeg",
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
        base += ["-tune", "zerolatency"]
        effective_bitrate = bitrate or "4M"
        base += ["-b:v", effective_bitrate]
        effective_gop = gop if gop > 0 else max(1, int(fps * 2))
        base += ["-g", str(effective_gop)]
    else:
        base += ["-crf", str(crf)]

    if output_target.startswith("rtmp://"):
        return base + ["-f", "flv", "-flvflags", "no_duration_filesize", output_target]
    if output_target.startswith("rtsp://"):
        return base + ["-f", "rtsp", "-rtsp_transport", "tcp", output_target]
    return base + [output_target]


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
        if not output_target.startswith(("rtmp://", "rtsp://")):
            Path(output_target).parent.mkdir(parents=True, exist_ok=True)
        command = build_ffmpeg_command(output_target, width, height, fps, codec, preset, crf, bitrate=bitrate, gop=gop)
        logger.info("ffmpeg command: %s", " ".join(command))
        self._process = subprocess.Popen(
            command,
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )
        # Drain stderr in a background thread to avoid blocking and log errors
        self._stderr_thread_running = True
        self._stderr_thread = threading.Thread(target=self._drain_stderr, daemon=True)
        self._stderr_thread.start()

    def _drain_stderr(self) -> None:
        """Read FFmpeg stderr line-by-line and log at appropriate levels."""
        try:
            assert self._process.stderr is not None
            for line in self._process.stderr:
                text = line.decode("utf-8", errors="replace").rstrip()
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
        if self._process.stdin is None:
            raise RuntimeError("ffmpeg stdin is not available")
        try:
            self._process.stdin.write(frame_bytes)
        except BrokenPipeError:
            raise RuntimeError(
                "FFmpeg process has terminated. Check logs for ffmpeg errors. "
                f"Return code: {self._process.poll()}"
            ) from None

    def close(self) -> None:
        if self._process.stdin is not None:
            try:
                self._process.stdin.close()
            except BrokenPipeError:
                pass
        self._process.wait(timeout=30)
        return_code = self._process.returncode
        if return_code != 0:
            logger.warning("FFmpeg exited with return code %d", return_code)
        else:
            logger.info("FFmpeg finished successfully")
