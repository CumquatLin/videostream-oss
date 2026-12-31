import importlib.util
import os
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
MODULE_PATH = ROOT / "scripts" / "run_oss_pipeline.py"
SPEC = importlib.util.spec_from_file_location("run_oss_pipeline", MODULE_PATH)
assert SPEC is not None and SPEC.loader is not None
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


class RunOssCliTests(unittest.TestCase):
    def test_live_capture_source_detection(self) -> None:
        self.assertTrue(MODULE._is_live_capture_source("avfoundation:1"))
        self.assertTrue(MODULE._is_live_capture_source("camera:0"))
        self.assertTrue(MODULE._is_live_capture_source("window:OBS"))
        self.assertTrue(MODULE._is_live_capture_source("screen:desktop"))
        self.assertFalse(MODULE._is_live_capture_source("samples/input.mp4"))
        self.assertFalse(MODULE._is_live_capture_source("rtsp://127.0.0.1/live"))

    def test_preview_only_enables_preview_for_file_source(self) -> None:
        args = SimpleNamespace(preview=False, preview_only=True, no_preview=False)
        self.assertTrue(MODULE._resolve_preview_enabled(args, "samples/input.mp4"))

    def test_no_preview_overrides_preview_only(self) -> None:
        args = SimpleNamespace(preview=True, preview_only=True, no_preview=True)
        self.assertFalse(MODULE._resolve_preview_enabled(args, "samples/input.mp4"))

    def test_preview_only_clears_output_targets(self) -> None:
        from python.vsd_oss.config import PipelineConfig

        config = PipelineConfig()
        config.input.source = "samples/input.mp4"
        config.output.target = "output/masked.mp4"
        config.output.stream_url = "rtsp://127.0.0.1/live"
        config.realtime.pace_to_input_fps = False
        config.realtime.drop_frames_when_behind = True
        config.ocr.max_side_len = 960
        config.ocr.threshold = 0.45
        config.ocr.adaptive_interval_max_frames = 40
        config.tracker.ttl_frames = 10

        args = SimpleNamespace(
            input=None,
            output=None,
            disable_presidio=False,
            mode=None,
            llm_model=None,
            llm_endpoint=None,
            llm_think=False,
            preview_only=True,
            strict_realtime=False,
        )
        MODULE._apply_runtime_overrides(config, args)

        self.assertEqual(config.output.target, "")
        self.assertEqual(config.output.stream_url, "")
        self.assertTrue(config.realtime.enabled)
        self.assertTrue(config.realtime.pace_to_input_fps)
        self.assertFalse(config.realtime.drop_frames_when_behind)
        self.assertLessEqual(config.ocr.max_side_len, 640)
        self.assertLessEqual(config.ocr.threshold, 0.35)
        self.assertLessEqual(config.ocr.adaptive_interval_max_frames, 20)
        self.assertGreaterEqual(config.tracker.ttl_frames, 45)

    def test_strict_realtime_tunes_ocr_for_recall(self) -> None:
        from python.vsd_oss.config import PipelineConfig

        config = PipelineConfig()
        config.ocr.process_every_n_frames = 4
        config.ocr.full_frame_interval = 3
        config.ocr.adaptive_interval_max_frames = 20
        config.ocr.threshold = 0.5
        config.ocr.max_side_len = 960
        config.ocr.low_res_enhancement_enabled = False
        config.ocr.low_res_trigger_max_side = 1080

        args = SimpleNamespace(
            input=None,
            output=None,
            disable_presidio=False,
            mode=None,
            llm_model=None,
            llm_endpoint=None,
            llm_think=False,
            preview_only=False,
            strict_realtime=True,
        )
        MODULE._apply_runtime_overrides(config, args)

        self.assertEqual(config.ocr.process_every_n_frames, 1)
        self.assertEqual(config.ocr.full_frame_interval, 1)
        self.assertEqual(config.ocr.adaptive_interval_max_frames, 3)
        self.assertLessEqual(config.ocr.threshold, 0.35)
        self.assertGreaterEqual(config.ocr.max_side_len, 1280)
        self.assertTrue(config.ocr.low_res_enhancement_enabled)
        self.assertGreaterEqual(config.ocr.low_res_trigger_max_side, 2160)
        self.assertTrue(config.realtime.enabled)
        self.assertTrue(config.realtime.pace_to_input_fps)
        self.assertFalse(config.realtime.drop_frames_when_behind)

    def test_superpower_high_speed_profile_switches_to_rule_name_mode(self) -> None:
        from python.vsd_oss.config import PipelineConfig

        config = PipelineConfig()
        args = SimpleNamespace(
            input=None,
            output=None,
            disable_presidio=False,
            mode=None,
            superpower_mode="high_speed",
            llm_model=None,
            llm_endpoint=None,
            cloud_api_key=None,
            cloud_api_key_header="Authorization",
            custom_mask_terms=None,
            enable_custom_mask_terms=False,
            disable_custom_mask_terms=False,
            mask_replacement_texts=None,
            enable_mask_replacement=False,
            disable_mask_replacement=False,
            llm_think=False,
            preview_only=False,
            strict_realtime=False,
        )
        MODULE._apply_runtime_overrides(config, args)

        self.assertEqual(config.privacy.mode, "rules")
        self.assertEqual(config.privacy.name_detection_mode, "high_speed")
        self.assertFalse(config.llm.enabled)

    def test_superpower_high_security_profile_enables_cloud_review(self) -> None:
        from python.vsd_oss.config import PipelineConfig

        config = PipelineConfig()
        args = SimpleNamespace(
            input=None,
            output=None,
            disable_presidio=False,
            mode=None,
            superpower_mode="high_security",
            llm_model=None,
            llm_endpoint=None,
            cloud_api_key="token-123",
            cloud_api_key_header="X-API-Key",
            custom_mask_terms=None,
            enable_custom_mask_terms=False,
            disable_custom_mask_terms=False,
            mask_replacement_texts=None,
            enable_mask_replacement=False,
            disable_mask_replacement=False,
            llm_think=False,
            preview_only=False,
            strict_realtime=False,
        )
        MODULE._apply_runtime_overrides(config, args)

        self.assertEqual(config.privacy.mode, "combined")
        self.assertEqual(config.privacy.name_detection_mode, "high_security")
        self.assertTrue(config.llm.enabled)
        self.assertTrue(config.llm.security_review_all_texts)
        self.assertEqual(config.llm.api_key, "token-123")
        self.assertEqual(config.llm.api_key_header, "X-API-Key")

    def test_custom_mask_and_replacement_inputs_accept_multiple_values(self) -> None:
        from python.vsd_oss.config import PipelineConfig

        config = PipelineConfig()
        args = SimpleNamespace(
            input=None,
            output=None,
            disable_presidio=False,
            mode=None,
            superpower_mode=None,
            llm_model=None,
            llm_endpoint=None,
            cloud_api_key=None,
            cloud_api_key_header="Authorization",
            custom_mask_terms="内部编号A,项目代号B\n测试词C",
            enable_custom_mask_terms=True,
            disable_custom_mask_terms=False,
            mask_replacement_texts="***,###,XXX",
            enable_mask_replacement=False,
            disable_mask_replacement=False,
            llm_think=False,
            preview_only=False,
            strict_realtime=False,
        )
        MODULE._apply_runtime_overrides(config, args)

        self.assertEqual(config.privacy.custom_mask_terms, ["内部编号A", "项目代号B", "测试词C"])
        self.assertTrue(config.privacy.custom_mask_terms_enabled)
        self.assertEqual(config.mask.replacement_text_candidates, ["***", "###", "XXX"])
        self.assertTrue(config.mask.replacement_text_enabled)


class DesktopSourceTests(unittest.TestCase):
    def test_desktop_live_capture_source_detection(self) -> None:
        try:
            from python.vsd_oss.desktop_app import _is_live_capture_source
        except ImportError:
            self.skipTest("PyQt6/PyQt5 not installed in this environment")

        self.assertTrue(_is_live_capture_source("avfoundation:2"))
        self.assertTrue(_is_live_capture_source("camera:1"))
        self.assertTrue(_is_live_capture_source("dshow:0"))
        self.assertTrue(_is_live_capture_source("window:OBS"))
        self.assertFalse(_is_live_capture_source("/tmp/input.mp4"))

    def test_desktop_imports_plain_text_edit(self) -> None:
        try:
            from python.vsd_oss import desktop_app
        except ImportError:
            self.skipTest("PyQt6/PyQt5 not installed in this environment")

        self.assertTrue(hasattr(desktop_app, "QPlainTextEdit"))

    @unittest.skipUnless(
        os.environ.get("VSD_RUN_QT_WIDGET_TESTS") == "1",
        "Qt widget runtime is unavailable in this environment; set VSD_RUN_QT_WIDGET_TESTS=1 to run.",
    )
    def test_desktop_scan_devices_applies_first_device(self) -> None:
        try:
            from python.vsd_oss import desktop_app
        except ImportError:
            self.skipTest("PyQt6/PyQt5 not installed in this environment")

        app = desktop_app.QApplication.instance() or desktop_app.QApplication([])
        window = desktop_app.DesktopApp()
        fake_device = SimpleNamespace(
            name="Camera",
            source="avfoundation:0",
            width=1280,
            height=720,
            fps=30.0,
            available=True,
            model="",
            unique_id="camera-0",
            manufacturer="",
        )

        try:
            with patch.object(desktop_app, "list_capture_devices", return_value=[fake_device]):
                window._apply_scanned_devices([fake_device])
            self.assertEqual(window.input_edit.text(), "avfoundation:0")
        finally:
            window.close()
            app.quit()


if __name__ == "__main__":
    unittest.main()
