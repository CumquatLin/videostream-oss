from __future__ import annotations

from dataclasses import replace
import os
from pathlib import Path
import shutil
import site
import sysconfig
from typing import Any

from .config import OcrConfig
from .models import BBox, TextRegion

_WINDOWS_DLL_DIR_HANDLES: list[Any] = []


class PaddleOcrEngine:
    def __init__(self, config: OcrConfig) -> None:
        self._config = config
        self._ocr: Any | None = None
        self._heavy_ocr: Any | None = None
        self._cnocr: Any | None = None
        self._resolved_device = "cpu"
        self._heavy_resolved_device = "cpu"

    def _ensure_engine(self, heavy: bool = False) -> Any:
        if self._config.backend == "cnocr":
            return self._ensure_cnocr_engine()

        current = self._heavy_ocr if heavy else self._ocr
        if current is not None:
            return current

        _prepare_runtime_env()

        try:
            from paddleocr import PaddleOCR
        except ModuleNotFoundError as exc:
            raise RuntimeError(
                "PaddleOCR is not installed. Install requirements from requirements-oss.txt first."
            ) from exc

        try:
            import paddle
        except ModuleNotFoundError:
            paddle = None

        resolved_device = resolve_ocr_device(
            self._config.device,
            fallback_to_cpu=self._config.fallback_to_cpu,
            paddle_module=paddle,
        )

        engine_config = self._config
        if heavy:
            engine_config = replace(
                self._config,
                detection_model_name=self._config.heavy_detection_model_name,
                recognition_model_name=self._config.heavy_recognition_model_name,
                max_side_len=self._config.heavy_max_side_len,
            )

        ocr = PaddleOCR(
            lang=engine_config.lang,
            text_detection_model_name=engine_config.detection_model_name,
            text_recognition_model_name=engine_config.recognition_model_name,
            use_doc_orientation_classify=engine_config.use_angle_cls,
            use_doc_unwarping=False,
            use_textline_orientation=False,
            text_det_limit_side_len=engine_config.max_side_len,
            device=resolved_device,
        )
        if heavy:
            self._heavy_ocr = ocr
            self._heavy_resolved_device = resolved_device
        else:
            self._ocr = ocr
            self._resolved_device = resolved_device
        return ocr

    def _ensure_cnocr_engine(self) -> Any:
        if self._cnocr is not None:
            return self._cnocr

        _prepare_runtime_env()
        try:
            from cnocr import CnOcr
        except ModuleNotFoundError as exc:
            raise RuntimeError(
                "CnOCR is not installed. Install the optional OCR extras in the project venv with "
                "`python -m pip install -r requirements-cnocr.txt` before using backend='cnocr'."
            ) from exc

        rec_root = _resolve_model_root(self._config.cnocr_rec_root)
        det_root = _resolve_model_root(self._config.cnocr_det_root)
        rec_root.mkdir(parents=True, exist_ok=True)
        det_root.mkdir(parents=True, exist_ok=True)
        self._cnocr = CnOcr(
            rec_model_name=self._config.cnocr_rec_model_name,
            det_model_name=self._config.cnocr_det_model_name,
            context=self._config.cnocr_context,
            rec_root=str(rec_root),
            det_root=str(det_root),
        )
        self._resolved_device = self._config.cnocr_context
        return self._cnocr

    def prepare(self) -> None:
        engine = self._ensure_engine()
        if self._config.backend == "cnocr":
            return
        try:
            import numpy as np
        except ModuleNotFoundError:
            return
        warmup_frame = np.zeros((32, 32, 3), dtype=np.uint8)
        try:
            self._recognize_image(warmup_frame, offset=(0, 0), engine=engine)
        except Exception:
            return

    @property
    def resolved_device(self) -> str:
        return self._resolved_device

    def recognize(self, frame: Any, roi_bboxes: list[BBox] | None = None) -> list[TextRegion]:
        if roi_bboxes:
            return self._recognize_rois(frame, roi_bboxes)
        return self._recognize_with_fallbacks(frame, offset=(0, 0))

    def _recognize_rois(self, frame: Any, roi_bboxes: list[BBox]) -> list[TextRegion]:
        regions: list[TextRegion] = []
        frame_height, frame_width = frame.shape[:2]
        for bbox in roi_bboxes:
            x1, y1, x2, y2 = _clamp_bbox(bbox, frame_width, frame_height)
            if x2 - x1 < self._config.roi_min_size or y2 - y1 < self._config.roi_min_size:
                continue
            crop = frame[y1:y2, x1:x2]
            if crop.size == 0:
                continue
            regions.extend(self._recognize_with_fallbacks(crop, offset=(x1, y1)))
        return regions

    def _recognize_with_fallbacks(self, frame: Any, offset: tuple[int, int]) -> list[TextRegion]:
        variants = [("default", frame, 1.0)]
        if self._should_use_low_res_enhancement(frame):
            variants = build_preprocessed_variants(
                frame,
                upscale_factor=self._config.low_res_upscale_factor,
                variants=self._config.low_res_preprocess_variants,
            )

        # Collect results from ALL variants and merge (deduplicate by bbox proximity).
        # This avoids missing detections that only appear in specific preprocessing.
        all_regions: list[TextRegion] = []
        seen_bboxes: set[tuple[int, int, int, int]] = set()
        for _, variant_frame, input_scale in variants:
            regions = self._recognize_image(variant_frame, offset=offset, input_scale=input_scale, heavy=False)
            for r in regions:
                # Round bbox to reduce floating-point duplicates
                rounded = (round(r.bbox[0]), round(r.bbox[1]), round(r.bbox[2]), round(r.bbox[3]))
                if rounded not in seen_bboxes:
                    seen_bboxes.add(rounded)
                    all_regions.append(r)
        if all_regions:
            return all_regions

        if self._config.backend == "cnocr":
            return []

        if self._can_use_heavy_retry(frame):
            heavy_variants = self._select_heavy_retry_variants(variants)
            for _, variant_frame, input_scale in heavy_variants:
                try:
                    regions = self._recognize_image(variant_frame, offset=offset, input_scale=input_scale, heavy=True)
                except Exception:
                    return []
                if regions:
                    return regions
        return []

    def _recognize_image(
        self,
        frame: Any,
        offset: tuple[int, int],
        input_scale: float = 1.0,
        heavy: bool = False,
        engine: Any | None = None,
    ) -> list[TextRegion]:
        if self._config.backend == "cnocr":
            return self._recognize_image_cnocr(frame, offset=offset, input_scale=input_scale, engine=engine)
        return self._recognize_image_paddle(frame, offset=offset, input_scale=input_scale, heavy=heavy, engine=engine)

    def _recognize_image_paddle(
        self,
        frame: Any,
        offset: tuple[int, int],
        input_scale: float = 1.0,
        heavy: bool = False,
        engine: Any | None = None,
    ) -> list[TextRegion]:
        engine_config = self._config if not heavy else replace(self._config, max_side_len=self._config.heavy_max_side_len)
        ocr = engine or self._ensure_engine(heavy=heavy)
        scaled_frame, scale = self._resize_for_ocr(frame, target_max_side=engine_config.max_side_len)
        if hasattr(ocr, "ocr"):
            results = ocr.ocr(scaled_frame)
        else:
            results = ocr.predict(scaled_frame)
        regions: list[TextRegion] = []
        if not results:
            return regions

        if isinstance(results, list) and results and isinstance(results[0], dict):
            for item in results:
                regions.extend(
                    self._parse_paddle_v3_result_item(
                        item,
                        offset=offset,
                        scale=scale,
                        input_scale=input_scale,
                    )
                )
            return regions

        first_level = results[0] if isinstance(results, list) and results else []
        for line in first_level or []:
            if not line or len(line) != 2:
                continue
            points, text_info = line
            if not text_info or len(text_info) < 2:
                continue
            text, score = text_info[0], float(text_info[1])
            if score < self._config.threshold:
                continue
            bbox = self._points_to_bbox(points, offset=offset, scale=scale, input_scale=input_scale)
            regions.append(TextRegion(text=str(text), score=score, bbox=bbox))
        return regions

    def _parse_paddle_v3_result_item(
        self,
        item: dict[str, Any],
        offset: tuple[int, int],
        scale: float,
        input_scale: float,
    ) -> list[TextRegion]:
        texts = list(item.get("rec_texts") or [])
        scores = list(item.get("rec_scores") or [])
        polys = item.get("rec_polys") or item.get("dt_polys") or item.get("rec_boxes") or []
        count = min(len(texts), len(scores), len(polys))
        regions: list[TextRegion] = []
        for index in range(count):
            text = str(texts[index] or "")
            score = float(scores[index] or 0.0)
            if not text or score < self._config.threshold:
                continue
            bbox = self._points_to_bbox(polys[index], offset=offset, scale=scale, input_scale=input_scale)
            regions.append(TextRegion(text=text, score=score, bbox=bbox))
        return regions

    def _points_to_bbox(
        self,
        points: Any,
        offset: tuple[int, int],
        scale: float,
        input_scale: float,
    ) -> BBox:
        xs: list[int] = []
        ys: list[int] = []
        for point in points:
            x = point[0] if isinstance(point, (list, tuple)) else point[0]
            y = point[1] if isinstance(point, (list, tuple)) else point[1]
            xs.append(int((float(x) / scale) / input_scale) + offset[0])
            ys.append(int((float(y) / scale) / input_scale) + offset[1])
        return (min(xs), min(ys), max(xs), max(ys))

    def _recognize_image_cnocr(
        self,
        frame: Any,
        offset: tuple[int, int],
        input_scale: float = 1.0,
        engine: Any | None = None,
    ) -> list[TextRegion]:
        ocr = engine or self._ensure_cnocr_engine()
        results = ocr.ocr(frame)
        regions: list[TextRegion] = []
        for item in results or []:
            text = str(item.get("text") or "")
            score = float(item.get("score") or 0.0)
            if not text or score < self._config.threshold:
                continue
            position = item.get("position")
            if position is not None and len(position) >= 4:
                xs = [int(point[0] / input_scale) + offset[0] for point in position]
                ys = [int(point[1] / input_scale) + offset[1] for point in position]
                bbox = (min(xs), min(ys), max(xs), max(ys))
            else:
                height, width = frame.shape[:2]
                bbox = (offset[0], offset[1], offset[0] + int(width / input_scale), offset[1] + int(height / input_scale))
            regions.append(TextRegion(text=text, score=score, bbox=bbox))
        return regions

    def _resize_for_ocr(self, frame: Any, target_max_side: int | None = None) -> tuple[Any, float]:
        try:
            import cv2
        except ModuleNotFoundError:
            return frame, 1.0
        height, width = frame.shape[:2]
        max_side = max(height, width)
        target = max(1, target_max_side or self._config.max_side_len)
        if max_side <= target:
            return frame, 1.0
        scale = target / float(max_side)
        resized = cv2.resize(frame, (int(width * scale), int(height * scale)), interpolation=cv2.INTER_LINEAR)
        return resized, scale

    def _should_use_low_res_enhancement(self, frame: Any) -> bool:
        if not self._config.low_res_enhancement_enabled:
            return False
        height, width = frame.shape[:2]
        return max(height, width) <= self._config.low_res_trigger_max_side

    def _can_use_heavy_retry(self, frame: Any) -> bool:
        if not self._config.heavy_retry_enabled or not self._should_use_low_res_enhancement(frame):
            return False
        height, width = frame.shape[:2]
        return (height * width) <= self._config.heavy_retry_max_pixels

    def _select_heavy_retry_variants(self, variants: list[tuple[str, Any, float]]) -> list[tuple[str, Any, float]]:
        preferred = {name.lower() for name in self._config.heavy_retry_variants}
        selected = [variant for variant in variants if variant[0].lower() in preferred]
        return selected or variants[:1]


def _prepare_runtime_env() -> None:
    os.environ.setdefault("PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK", "True")
    if os.name == "nt":
        os.environ.setdefault("MPLCONFIGDIR", str(_resolve_runtime_root() / ".mplconfig"))
        os.environ.setdefault("PADDLE_PDX_ENABLE_MKLDNN_BYDEFAULT", "False")
        _add_windows_nvidia_dll_dirs()
    else:
        os.environ.setdefault("MPLCONFIGDIR", "/tmp/vsd_mpl_cache")

    runtime_root = _resolve_runtime_root()
    bundled_paddle_home = runtime_root / ".paddleocr"
    bundled_paddlex_home = runtime_root / ".paddlex"
    if os.name == "nt":
        cache_root = _resolve_windows_cache_root()
        paddlex_home = cache_root / ".paddlex"
        paddle_home = cache_root / ".paddleocr"
        _seed_runtime_cache(paddlex_home, [bundled_paddlex_home, Path.home() / ".paddlex"])
        _seed_runtime_cache(paddle_home, [bundled_paddle_home, Path.home() / ".paddleocr"])
        os.environ.setdefault("PADDLE_PDX_CACHE_HOME", str(paddlex_home))
        os.environ.setdefault("PADDLE_HOME", str(paddle_home))
        os.environ.setdefault("PADDLEOCR_HOME", str(paddle_home))
    else:
        if bundled_paddle_home.exists():
            os.environ.setdefault("PADDLE_HOME", str(bundled_paddle_home))
            os.environ.setdefault("PADDLEOCR_HOME", str(bundled_paddle_home))
        if bundled_paddlex_home.exists():
            os.environ.setdefault("PADDLE_PDX_CACHE_HOME", str(bundled_paddlex_home))


def _add_windows_nvidia_dll_dirs() -> None:
    if os.name != "nt":
        return
    candidate_roots: list[Path] = []
    try:
        candidate_roots.extend(Path(item) for item in site.getsitepackages())
    except Exception:
        pass
    try:
        purelib = sysconfig.get_paths().get("purelib")
        if purelib:
            candidate_roots.append(Path(purelib))
    except Exception:
        pass

    dll_dirs: list[Path] = []
    seen: set[str] = set()
    for root in candidate_roots:
        nvidia_root = root / "nvidia"
        if not nvidia_root.exists():
            continue
        for dll_path in nvidia_root.rglob("*.dll"):
            dll_dir = dll_path.parent
            key = str(dll_dir).casefold()
            if key in seen:
                continue
            seen.add(key)
            dll_dirs.append(dll_dir)

    if not dll_dirs:
        return
    path_parts = os.environ.get("PATH", "").split(os.pathsep)
    existing = {part.casefold() for part in path_parts if part}
    prepend_parts: list[str] = []
    for dll_dir in dll_dirs:
        dll_dir_text = str(dll_dir)
        if dll_dir_text.casefold() not in existing:
            prepend_parts.append(dll_dir_text)
        try:
            handle = os.add_dll_directory(dll_dir_text)
        except (AttributeError, FileNotFoundError, OSError):
            continue
        _WINDOWS_DLL_DIR_HANDLES.append(handle)
    if prepend_parts:
        os.environ["PATH"] = os.pathsep.join(prepend_parts + path_parts)


def _resolve_runtime_root() -> Path:
    bundle_dir = getattr(__import__("sys"), "_MEIPASS", None)
    if bundle_dir:
        return Path(bundle_dir)
    return Path.cwd()


def _resolve_windows_cache_root() -> Path:
    public_dir = os.environ.get("PUBLIC")
    base = Path(public_dir) if public_dir else Path("C:/Users/Public")
    if any(ord(ch) > 127 for ch in str(base)):
        base = Path(os.environ.get("SystemDrive", "C:")) / "VSDCache"
        return base
    return base / "VSDCache"


def _seed_runtime_cache(target: Path, candidates: list[Path]) -> None:
    target.mkdir(parents=True, exist_ok=True)
    if any(target.iterdir()):
        return
    for candidate in candidates:
        if not candidate.exists():
            continue
        try:
            shutil.copytree(candidate, target, dirs_exist_ok=True)
            return
        except Exception:
            continue


def _resolve_model_root(raw_path: str) -> Path:
    path = Path(raw_path)
    if path.is_absolute():
        return path
    return Path.cwd() / path


def _clamp_bbox(bbox: BBox, width: int, height: int) -> BBox:
    x1, y1, x2, y2 = bbox
    return (
        max(0, min(width, x1)),
        max(0, min(height, y1)),
        max(0, min(width, x2)),
        max(0, min(height, y2)),
    )


def resolve_ocr_device(requested_device: str, fallback_to_cpu: bool, paddle_module: Any | None) -> str:
    requested = (requested_device or "auto").strip().lower()
    if requested in {"", "auto"}:
        if _gpu_is_available(paddle_module):
            return "gpu:0"
        return "cpu"
    if requested.startswith("cpu"):
        return "cpu"
    if requested.startswith("gpu"):
        if _gpu_is_available(paddle_module):
            return requested
        if fallback_to_cpu:
            return "cpu"
        raise RuntimeError(f"requested OCR device '{requested_device}' is unavailable in the current Paddle runtime")
    if fallback_to_cpu:
        return "cpu"
    raise RuntimeError(f"unsupported OCR device setting: {requested_device}")


def _gpu_is_available(paddle_module: Any | None) -> bool:
    if paddle_module is None:
        return False
    try:
        return bool(paddle_module.device.is_compiled_with_cuda() and paddle_module.device.cuda.device_count() > 0)
    except Exception:
        return False


def build_preprocessed_variants(frame: Any, upscale_factor: float, variants: list[str]) -> list[tuple[str, Any, float]]:
    try:
        import cv2
    except ModuleNotFoundError:
        return [("original", frame, 1.0)]

    requested = variants or ["original"]
    requested = _normalize_variant_names(requested)
    if "original" not in requested:
        requested.insert(0, "original")

    output: list[tuple[str, Any, float]] = []
    upscaled = frame
    effective_scale = 1.0
    if upscale_factor > 1.0:
        upscaled = cv2.resize(frame, None, fx=upscale_factor, fy=upscale_factor, interpolation=cv2.INTER_CUBIC)
        effective_scale = float(upscale_factor)

    gray = cv2.cvtColor(upscaled, cv2.COLOR_BGR2GRAY)
    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8)).apply(gray)
    sharpened = cv2.addWeighted(gray, 1.7, cv2.GaussianBlur(gray, (0, 0), 1.2), -0.7, 0)
    _, otsu = cv2.threshold(sharpened, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    images = {
        "original": (upscaled, effective_scale),
        "gray": (cv2.cvtColor(gray, cv2.COLOR_GRAY2BGR), effective_scale),
        "clahe": (cv2.cvtColor(clahe, cv2.COLOR_GRAY2BGR), effective_scale),
        "sharpen": (cv2.cvtColor(sharpened, cv2.COLOR_GRAY2BGR), effective_scale),
        "otsu": (cv2.cvtColor(otsu, cv2.COLOR_GRAY2BGR), effective_scale),
    }
    for name in requested:
        image = images.get(name)
        if image is not None:
            output.append((name, image[0], image[1]))
    return output or [("original", frame, 1.0)]


def _normalize_variant_names(variants: list[str]) -> list[str]:
    seen: set[str] = set()
    output: list[str] = []
    for variant in variants:
        name = (variant or "").strip().lower()
        if not name or name in seen:
            continue
        seen.add(name)
        output.append(name)
    return output
