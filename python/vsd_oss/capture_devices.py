from __future__ import annotations

import json
import re
import subprocess
import sys
from dataclasses import dataclass


@dataclass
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


def _import_cv2_or_raise() -> object:
    try:
        import cv2
    except ModuleNotFoundError as exc:
        raise RuntimeError(
            "opencv-python is not installed. Install dependencies from requirements-oss.txt first."
        ) from exc
    return cv2


def _parse_source_index(source: str) -> int:
    _, _, raw_index = source.partition(":")
    try:
        return int(raw_index.strip())
    except ValueError:
        return -1


def _capture_preference_score(device: CaptureDevice) -> tuple[int, int]:
    normalized = " ".join(
        part
        for part in [
            device.name,
            device.model,
            device.unique_id,
            device.manufacturer,
            device.source,
        ]
        if part
    ).lower()
    score = 0
    if any(keyword in normalized for keyword in ("ugreen", "capture", "cam link", "hdmi", "usb video")):
        score += 100
    if any(keyword in normalized for keyword in ("webcam", "integrated", "facetime", "front camera")):
        score -= 50
    return score, _parse_source_index(device.source)


def _list_windows_camera_names() -> list[str]:
    if sys.platform != "win32":
        return []
    try:
        result = subprocess.run(
            [
                "powershell",
                "-NoProfile",
                "-Command",
                "Get-PnpDevice -PresentOnly -Class Camera | "
                "Select-Object -ExpandProperty FriendlyName | ConvertTo-Json -Compress",
            ],
            check=True,
            capture_output=True,
            text=True,
        )
    except (subprocess.CalledProcessError, FileNotFoundError):
        return []

    payload = result.stdout.strip()
    if not payload:
        return []
    try:
        parsed = json.loads(payload)
    except json.JSONDecodeError:
        return []
    if isinstance(parsed, list):
        return [item for item in parsed if isinstance(item, str)]
    if isinstance(parsed, str):
        return [parsed]
    return []


def _list_windows_dshow_video_names() -> list[str]:
    if sys.platform != "win32":
        return []
    try:
        result = subprocess.run(
            [
                "ffmpeg",
                "-hide_banner",
                "-list_devices",
                "true",
                "-f",
                "dshow",
                "-i",
                "dummy",
            ],
            check=False,
            capture_output=True,
            text=True,
        )
    except (FileNotFoundError, OSError):
        return []

    output = "\n".join(part for part in [result.stdout, result.stderr] if part)
    devices: list[str] = []
    inside_video_section = False
    for line in output.splitlines():
        if "DirectShow video devices" in line:
            inside_video_section = True
            continue
        if inside_video_section and "DirectShow audio devices" in line:
            break
        if not inside_video_section:
            continue
        match = re.search(r'"([^"]+)"', line)
        if match:
            devices.append(match.group(1).strip())
    return devices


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
# Windows camera enumeration
# ---------------------------------------------------------------------------

def _probe_windows_video_devices(
    max_index: int,
    api_preference: int,
    source_prefix: str,
    device_names: list[str],
    fallback_label: str,
) -> list[CaptureDevice]:
    cv2 = _import_cv2_or_raise()
    devices: list[CaptureDevice] = []
    for index in range(max(0, max_index) + 1):
        cap = cv2.VideoCapture(index, api_preference)
        opened = cap.isOpened()
        if not opened:
            cap.release()
            continue
        width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
        height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
        cap.release()
        devices.append(
            CaptureDevice(
                name=device_names[index] if index < len(device_names) else f"{fallback_label} {index}",
                model="",
                unique_id=f"{source_prefix}:{index}",
                source=f"{source_prefix}:{index}",
                width=width,
                height=height,
                fps=fps,
                available=True,
                kind="video",
            )
        )
    return devices


def list_windows_video_devices(max_index: int = 8) -> list[CaptureDevice]:
    """Enumerate Windows video devices using the same backend we open later."""
    if sys.platform != "win32":
        return []
    cv2 = _import_cv2_or_raise()
    dshow_devices = _probe_windows_video_devices(
        max_index=max_index,
        api_preference=cv2.CAP_DSHOW,
        source_prefix="dshow",
        device_names=_list_windows_dshow_video_names(),
        fallback_label="DirectShow Device",
    )
    if dshow_devices:
        return dshow_devices
    return _probe_windows_video_devices(
        max_index=max_index,
        api_preference=cv2.CAP_MSMF,
        source_prefix="camera",
        device_names=_list_windows_camera_names(),
        fallback_label="Camera",
    )


def probe_windows_camera_indices(max_index: int) -> list[CaptureDevice]:
    """Probe Windows camera indices up to *max_index* and return available ones."""
    if sys.platform != "win32":
        return []
    return list_windows_video_devices(max_index=max_index)


def probe_dshow_indices(max_index: int) -> list[CaptureDevice]:
    """Backward-compatible alias used by older tests and helper scripts."""
    return probe_windows_camera_indices(max_index)


def merge_windows_capture_devices(max_index: int) -> list[CaptureDevice]:
    """Merge Windows camera list with probed results."""
    return [device for device in probe_windows_camera_indices(max_index) if device.available]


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


def choose_default_capture_source(devices: list[CaptureDevice]) -> str:
    """Pick the default live source for the current platform."""
    available = [device for device in devices if device.available and device.source]
    if not available:
        return ""
    if sys.platform == "win32":
        dshow_devices = [device for device in available if device.source.startswith("dshow:")]
        if dshow_devices:
            available = dshow_devices
        # On Windows, integrated webcams usually enumerate first and external
        # capture cards later, so prefer the strongest capture-card match and
        # then fall back to the highest available index.
        return max(available, key=_capture_preference_score).source
    return available[0].source
