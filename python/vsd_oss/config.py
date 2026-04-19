from __future__ import annotations

import json
from dataclasses import field
from pathlib import Path
from typing import Any

from .dataclass_compat import dataclass


@dataclass(slots=True)
class InputConfig:
    source: str = "samples/input.mp4"
    reconnect_max_attempts: int = 5
    reconnect_delay_seconds: float = 2.0


@dataclass(slots=True)
class OutputConfig:
    target: str = "output/masked.mp4"
    codec: str = "libx264"
    preset: str = "veryfast"
    crf: int = 23
    stream_url: str = ""
    stream_bitrate: str = "4M"
    stream_gop: int = 50


@dataclass(slots=True)
class OcrConfig:
    backend: str = "paddle"
    lang: str = "ch"
    det: bool = True
    rec: bool = True
    cls: bool = False
    use_angle_cls: bool = False
    threshold: float = 0.5
    detection_model_name: str = "PP-OCRv5_mobile_det"
    recognition_model_name: str = "PP-OCRv5_mobile_rec"
    max_side_len: int = 512
    process_every_n_frames: int = 8
    full_frame_interval: int = 6
    roi_padding: int = 24
    roi_merge_gap: int = 16
    roi_min_size: int = 32
    max_roi_count: int = 4
    max_roi_area_ratio: float = 0.45
    adaptive_interval_factor: float = 1.2
    adaptive_interval_max_frames: int = 24
    device: str = "auto"
    fallback_to_cpu: bool = True
    warmup: bool = True
    low_res_enhancement_enabled: bool = False
    low_res_trigger_max_side: int = 720
    low_res_upscale_factor: float = 3.0
    low_res_preprocess_variants: list[str] = field(default_factory=lambda: ["original", "clahe", "sharpen"])
    heavy_detection_model_name: str = "PP-OCRv5_server_det"
    heavy_recognition_model_name: str = "PP-OCRv5_server_rec"
    heavy_max_side_len: int = 1536
    heavy_retry_enabled: bool = False
    heavy_retry_max_pixels: int = 180000
    heavy_retry_variants: list[str] = field(default_factory=lambda: ["clahe"])
    focus_region_names: list[str] = field(default_factory=lambda: ["upper_text", "center_card", "lower_map"])
    cnocr_rec_model_name: str = "densenet_lite_136-gru"
    cnocr_det_model_name: str = "ch_PP-OCRv5_det"
    cnocr_context: str = "cpu"
    cnocr_rec_root: str = ".model-cache/cnocr"
    cnocr_det_root: str = ".model-cache/cnstd"


@dataclass(slots=True)
class RealtimeConfig:
    enabled: bool = True
    pace_to_input_fps: bool = True
    drop_frames_when_behind: bool = True
    output_delay_frames: int = 0
    max_lag_frames: float = 3.0
    ocr_lag_threshold_frames: float = 1.5
    max_drop_batch: int = 3
    capture_queue_size: int = 6
    ocr_queue_size: int = 2
    ocr_result_queue_size: int = 4
    output_queue_size: int = 6


@dataclass(slots=True)
class PrivacyConfig:
    mode: str = "rules"
    name_detection_mode: str = "high_speed"
    custom_mask_terms_enabled: bool = True
    enforce_cloud_in_high_security: bool = False
    sticky_mask_enabled: bool = True
    sticky_mask_frames: int = 90
    sticky_mask_padding: int = 10
    sticky_mask_right_expand: int = 180
    sticky_mask_min_score: float = 0.55
    sticky_mask_entities: list[str] = field(
        default_factory=lambda: ["PERSON", "PHONE_NUMBER", "ID_CARD", "ADDRESS", "CUSTOM_ID", "CUSTOM_TEXT"]
    )
    enable_presidio: bool = True
    enabled_entities: list[str] = field(
        default_factory=lambda: [
            "PERSON",
            "PHONE_NUMBER",
            "ID_CARD",
            "ADDRESS",
            "CUSTOM_ID",
            "CUSTOM_TEXT",
        ]
    )
    custom_keywords: list[str] = field(default_factory=lambda: ["姓名", "住址", "地址", "身份证号", "手机号"])
    custom_mask_terms: list[str] = field(default_factory=list)
    default_threshold: float = 0.0
    entity_thresholds: dict[str, float] = field(default_factory=dict)


@dataclass(slots=True)
class LlmConfig:
    enabled: bool = False
    provider: str = "ollama"
    model: str = "qwen3:4b"
    endpoint: str = "http://127.0.0.1:11434/api/chat"
    api_key: str = ""
    api_key_header: str = "Authorization"
    api_key_prefix: str = "Bearer "
    timeout_seconds: float = 20.0
    think: bool = False
    stream: bool = False
    warmup: bool = True
    num_predict: int = 80
    temperature: float = 0.0
    max_context_items: int = 2
    max_text_length: int = 32
    cache_size: int = 512
    allow_promotion_without_rule: bool = False
    max_reviews_per_frame: int = 2
    combined_fast_threshold: float = 0.9
    security_review_all_texts: bool = False
    review_entities: list[str] = field(default_factory=lambda: ["PERSON", "ADDRESS", "CUSTOM_TEXT"])


@dataclass(slots=True)
class TrackerConfig:
    enabled: bool = True
    backend: str = "norfair"
    distance_threshold: float = 30.0
    hit_counter_max: int = 8
    initialization_delay: int = 1
    ttl_frames: int = 6
    smoothing_alpha: float = 0.0
    min_hits_before_output: int = 0


@dataclass(slots=True)
class MaskConfig:
    default_style: str = "solid"
    default_padding: int = 8
    default_min_width: int = 0
    default_min_height: int = 0
    replacement_text: str = ""
    replacement_text_enabled: bool = True
    replacement_text_candidates: list[str] = field(default_factory=list)
    replacement_text_strategy: str = "cycle"
    replacement_text_entities: list[str] = field(default_factory=list)
    replacement_text_scale: float = 0.8
    replacement_text_thickness: int = 2
    entity_styles: dict[str, str] = field(
        default_factory=lambda: {
            "PERSON": "mosaic",
            "PHONE_NUMBER": "solid",
            "ID_CARD": "solid",
            "ADDRESS": "blur",
            "CUSTOM_ID": "solid",
            "CUSTOM_TEXT": "mosaic",
        }
    )
    entity_padding: dict[str, int] = field(default_factory=dict)
    entity_min_widths: dict[str, int] = field(default_factory=dict)
    entity_min_heights: dict[str, int] = field(default_factory=dict)
    forced_mask_regions: list[list[int]] = field(default_factory=list)
    forced_mask_style: str = "solid"


@dataclass(slots=True)
class PipelineConfig:
    input: InputConfig = field(default_factory=InputConfig)
    output: OutputConfig = field(default_factory=OutputConfig)
    ocr: OcrConfig = field(default_factory=OcrConfig)
    realtime: RealtimeConfig = field(default_factory=RealtimeConfig)
    privacy: PrivacyConfig = field(default_factory=PrivacyConfig)
    llm: LlmConfig = field(default_factory=LlmConfig)
    tracker: TrackerConfig = field(default_factory=TrackerConfig)
    mask: MaskConfig = field(default_factory=MaskConfig)
    debug: bool = False
    config_watch_enabled: bool = False
    config_watch_interval_frames: int = 100


def _merge_dict(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    result = dict(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = _merge_dict(result[key], value)
        else:
            result[key] = value
    return result


def load_config(path: str | Path) -> PipelineConfig:
    config_path = Path(path)
    raw = json.loads(config_path.read_text(encoding="utf-8"))
    data = _merge_dict(
        {
            "input": {},
            "output": {},
            "ocr": {},
            "realtime": {},
            "privacy": {},
            "llm": {},
            "tracker": {},
            "mask": {},
            "debug": False,
            "config_watch_enabled": False,
            "config_watch_interval_frames": 100,
        },
        raw,
    )
    return PipelineConfig(
        input=InputConfig(**data["input"]),
        output=OutputConfig(**data["output"]),
        ocr=OcrConfig(**data["ocr"]),
        realtime=RealtimeConfig(**data["realtime"]),
        privacy=PrivacyConfig(**data["privacy"]),
        llm=LlmConfig(**data["llm"]),
        tracker=TrackerConfig(**data["tracker"]),
        mask=MaskConfig(**data["mask"]),
        debug=bool(data.get("debug", False)),
        config_watch_enabled=bool(data.get("config_watch_enabled", False)),
        config_watch_interval_frames=max(1, int(data.get("config_watch_interval_frames", 100))),
    )
