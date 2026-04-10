from __future__ import annotations

import json
import subprocess
import sys
from dataclasses import dataclass


@dataclass(slots=True)
class CaptureDevice:
    name: str
    model: str = ""
    unique_id: str = ""
    source: str = ""
    width: int = 0
    height: int = 0
    fps: float = 0.0
    available: bool = False
    kind: str = "video"
    manufacturer: str = ""


def system_profiler_json(data_type: str) -> list[dict]:
    result = subprocess.run(
        ["system_profiler", data_type, "-json"],
        check=True,
        capture_output=True,
        text=True,
    )
    payload = json.loads(result.stdout)
    return payload.get(data_type, [])


def list_macos_video_devices() -> list[CaptureDevice]:
    if sys.platform != "darwin":
        return []
    devices: list[CaptureDevice] = []
    for item in system_profiler_json("SPCameraDataType"):
        devices.append(
            CaptureDevice(
                name=item.get("_name", "<unknown>"),
                model=item.get("spcamera_model-id", ""),
                unique_id=item.get("spcamera_unique-id", ""),
                kind="video",
            )
        )
    return devices


def list_macos_audio_devices() -> list[CaptureDevice]:
    if sys.platform != "darwin":
        return []
    devices: list[CaptureDevice] = []
    for root in system_profiler_json("SPAudioDataType"):
        for item in root.get("_items", []):
            devices.append(
                CaptureDevice(
                    name=item.get("_name", "<unknown>"),
                    manufacturer=item.get("coreaudio_device_manufacturer", ""),
                    kind="audio",
                )
            )
    return devices


def probe_avfoundation_indices(max_index: int) -> list[CaptureDevice]:
    if sys.platform != "darwin":
        return []
    try:
        import cv2
    except ModuleNotFoundError:
        return []

    devices: list[CaptureDevice] = []
    for index in range(max(0, max_index) + 1):
        capture = cv2.VideoCapture(index, cv2.CAP_AVFOUNDATION)
        opened = capture.isOpened()
        width = int(capture.get(cv2.CAP_PROP_FRAME_WIDTH) or 0) if opened else 0
        height = int(capture.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0) if opened else 0
        fps = float(capture.get(cv2.CAP_PROP_FPS) or 0.0) if opened else 0.0
        capture.release()
        devices.append(
            CaptureDevice(
                name=f"AVFoundation {index}",
                source=f"avfoundation:{index}",
                width=width,
                height=height,
                fps=fps,
                available=opened,
                kind="video",
            )
        )
    return devices


def merge_macos_capture_devices(max_index: int) -> list[CaptureDevice]:
    listed = list_macos_video_devices()
    probe_limit = min(max(0, max_index), max(0, len(listed) - 1))
    probed = [item for item in probe_avfoundation_indices(probe_limit) if item.available]
    merged: list[CaptureDevice] = []
    for index, item in enumerate(listed):
        source = probed[index].source if index < len(probed) else ""
        width = probed[index].width if index < len(probed) else 0
        height = probed[index].height if index < len(probed) else 0
        fps = probed[index].fps if index < len(probed) else 0.0
        available = index < len(probed)
        merged.append(
            CaptureDevice(
                name=item.name,
                model=item.model,
                unique_id=item.unique_id,
                source=source,
                width=width,
                height=height,
                fps=fps,
                available=available,
                kind="video",
            )
        )
    return merged


# ---------------------------------------------------------------------------
# Windows (DirectShow) device enumeration
# ---------------------------------------------------------------------------

def list_windows_video_devices() -> list[CaptureDevice]:
    """Enumerate video capture devices on Windows via DirectShow."""
    if sys.platform != "win32":
        return []
    try:
        import cv2
    except ModuleNotFoundError:
        return []

    devices: list[CaptureDevice] = []
    for index in range(10):
        cap = cv2.VideoCapture(index, cv2.CAP_DSHOW)
        if not cap.isOpened():
            cap.release()
            continue
        width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
        height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
        cap.release()
        devices.append(
            CaptureDevice(
                name=f"DirectShow {index}",
                model="",
                unique_id=f"dshow:{index}",
                source=f"dshow:{index}",
                width=width,
                height=height,
                fps=fps,
                available=True,
                kind="video",
            )
        )
    return devices


def probe_dshow_indices(max_index: int) -> list[CaptureDevice]:
    """Probe DirectShow device indices up to *max_index* and return available ones."""
    if sys.platform != "win32":
        return []
    try:
        import cv2
    except ModuleNotFoundError:
        return []

    devices: list[CaptureDevice] = []
    for index in range(max(0, max_index) + 1):
        cap = cv2.VideoCapture(index, cv2.CAP_DSHOW)
        opened = cap.isOpened()
        width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0) if opened else 0
        height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0) if opened else 0
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0) if opened else 0.0
        cap.release()
        devices.append(
            CaptureDevice(
                name=f"DirectShow {index}",
                source=f"dshow:{index}",
                width=width,
                height=height,
                fps=fps,
                available=opened,
                kind="video",
            )
        )
    return devices


def merge_windows_capture_devices(max_index: int) -> list[CaptureDevice]:
    """Merge Windows DirectShow device list with probed results."""
    probed = [d for d in probe_dshow_indices(max_index) if d.available]
    return probed


# ---------------------------------------------------------------------------
# Platform-agnostic dispatcher
# ---------------------------------------------------------------------------

def list_capture_devices(max_index: int = 8) -> list[CaptureDevice]:
    """Return capture devices for the current platform."""
    if sys.platform == "darwin":
        return merge_macos_capture_devices(max_index)
    elif sys.platform == "win32":
        return merge_windows_capture_devices(max_index)
    return []
