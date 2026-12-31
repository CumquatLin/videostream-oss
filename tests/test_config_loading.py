import json
import tempfile
import unittest
from pathlib import Path

from python.vsd_oss.config import load_config


class ConfigLoadingTests(unittest.TestCase):
    def test_load_config_reads_gpu_and_queue_settings(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            path = Path(tmp_dir) / "config.json"
            path.write_text(
                json.dumps(
                    {
                        "ocr": {
                            "backend": "cnocr",
                            "device": "gpu:0",
                            "fallback_to_cpu": False,
                            "warmup": False,
                            "low_res_enhancement_enabled": True,
                            "low_res_trigger_max_side": 640,
                            "low_res_upscale_factor": 4.0,
                            "low_res_preprocess_variants": ["original", "clahe"],
                            "heavy_retry_enabled": True,
                            "heavy_retry_max_pixels": 120000,
                            "heavy_retry_variants": ["clahe"],
                            "focus_region_names": ["upper_text"],
                            "cnocr_rec_root": ".cache/cnocr",
                            "cnocr_det_root": ".cache/cnstd",
                        },
                        "realtime": {
                            "pace_to_input_fps": False,
                            "output_delay_frames": 12,
                            "capture_queue_size": 3,
                            "ocr_queue_size": 1,
                            "ocr_result_queue_size": 2,
                            "output_queue_size": 5,
                        },
                        "mask": {
                            "replacement_text": "***",
                            "replacement_text_enabled": True,
                            "replacement_text_candidates": ["***", "###"],
                            "replacement_text_strategy": "cycle",
                            "replacement_text_entities": ["ADDRESS"],
                        },
                        "privacy": {
                            "custom_mask_terms": ["新增", "内部稿"],
                            "custom_mask_terms_enabled": False,
                            "name_detection_mode": "high_security",
                            "sticky_mask_enabled": True,
                            "sticky_mask_frames": 180,
                            "sticky_mask_padding": 12,
                            "sticky_mask_right_expand": 260,
                            "sticky_mask_min_score": 0.45,
                        },
                        "llm": {
                            "api_key": "token",
                            "api_key_header": "X-API-Key",
                            "api_key_prefix": "",
                            "security_review_all_texts": True,
                        },
                    }
                ),
                encoding="utf-8",
            )

            config = load_config(path)

        self.assertEqual(config.ocr.backend, "cnocr")
        self.assertEqual(config.ocr.device, "gpu:0")
        self.assertFalse(config.ocr.fallback_to_cpu)
        self.assertFalse(config.ocr.warmup)
        self.assertTrue(config.ocr.low_res_enhancement_enabled)
        self.assertEqual(config.ocr.low_res_trigger_max_side, 640)
        self.assertEqual(config.ocr.low_res_upscale_factor, 4.0)
        self.assertEqual(config.ocr.low_res_preprocess_variants, ["original", "clahe"])
        self.assertTrue(config.ocr.heavy_retry_enabled)
        self.assertEqual(config.ocr.heavy_retry_max_pixels, 120000)
        self.assertEqual(config.ocr.heavy_retry_variants, ["clahe"])
        self.assertEqual(config.ocr.focus_region_names, ["upper_text"])
        self.assertEqual(config.ocr.cnocr_rec_root, ".cache/cnocr")
        self.assertEqual(config.ocr.cnocr_det_root, ".cache/cnstd")
        self.assertFalse(config.realtime.pace_to_input_fps)
        self.assertEqual(config.realtime.output_delay_frames, 12)
        self.assertEqual(config.realtime.capture_queue_size, 3)
        self.assertEqual(config.realtime.ocr_queue_size, 1)
        self.assertEqual(config.realtime.ocr_result_queue_size, 2)
        self.assertEqual(config.realtime.output_queue_size, 5)
        self.assertEqual(config.mask.replacement_text, "***")
        self.assertTrue(config.mask.replacement_text_enabled)
        self.assertEqual(config.mask.replacement_text_candidates, ["***", "###"])
        self.assertEqual(config.mask.replacement_text_strategy, "cycle")
        self.assertEqual(config.mask.replacement_text_entities, ["ADDRESS"])
        self.assertEqual(config.privacy.custom_mask_terms, ["新增", "内部稿"])
        self.assertFalse(config.privacy.custom_mask_terms_enabled)
        self.assertEqual(config.privacy.name_detection_mode, "high_security")
        self.assertTrue(config.privacy.sticky_mask_enabled)
        self.assertEqual(config.privacy.sticky_mask_frames, 180)
        self.assertEqual(config.privacy.sticky_mask_padding, 12)
        self.assertEqual(config.privacy.sticky_mask_right_expand, 260)
        self.assertEqual(config.privacy.sticky_mask_min_score, 0.45)
        self.assertEqual(config.llm.api_key, "token")
        self.assertEqual(config.llm.api_key_header, "X-API-Key")
        self.assertEqual(config.llm.api_key_prefix, "")
        self.assertTrue(config.llm.security_review_all_texts)

    def test_load_config_reads_hardening_fields(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            path = Path(tmp_dir) / "config.json"
            path.write_text(
                json.dumps(
                    {
                        "input": {
                            "reconnect_max_attempts": 7,
                            "reconnect_delay_seconds": 1.5,
                        },
                        "llm": {
                            "combined_fast_threshold": 0.92,
                        },
                        "mask": {
                            "forced_mask_regions": [[1, 2, 30, 40], [10, 20, 50, 60]],
                            "forced_mask_style": "blur",
                        },
                        "config_watch_enabled": True,
                        "config_watch_interval_frames": 17,
                    }
                ),
                encoding="utf-8",
            )

            config = load_config(path)

        self.assertEqual(config.input.reconnect_max_attempts, 7)
        self.assertEqual(config.input.reconnect_delay_seconds, 1.5)
        self.assertEqual(config.llm.combined_fast_threshold, 0.92)
        self.assertEqual(config.mask.forced_mask_regions, [[1, 2, 30, 40], [10, 20, 50, 60]])
        self.assertEqual(config.mask.forced_mask_style, "blur")
        self.assertTrue(config.config_watch_enabled)
        self.assertEqual(config.config_watch_interval_frames, 17)


if __name__ == "__main__":
    unittest.main()
