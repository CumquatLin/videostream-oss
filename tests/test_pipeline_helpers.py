import unittest
import queue
from unittest import mock

from python.vsd_oss.models import Detection, OcrResult
from python.vsd_oss.pipeline import (
    _STOP,
    _build_low_res_focus_rois,
    _expand_bbox,
    _merge_bboxes,
    _open_video_capture,
    _parse_capture_source,
    _put_latest,
    _resolve_auto_capture_source,
    _select_render_state,
)


class PipelineHelperTests(unittest.TestCase):
    def test_expand_bbox_clamps_to_frame(self) -> None:
        self.assertEqual(_expand_bbox((10, 10, 20, 20), 16, 30, 30), (0, 0, 30, 30))

    def test_merge_bboxes_merges_close_regions(self) -> None:
        boxes = [(10, 10, 40, 40), (48, 12, 80, 42), (160, 160, 180, 180)]
        merged = _merge_bboxes(boxes, gap=10)
        self.assertEqual(merged, [(10, 10, 80, 42), (160, 160, 180, 180)])

    def test_put_latest_prefers_newest_item_when_queue_is_full(self) -> None:
        target = queue.Queue(maxsize=2)
        target.put_nowait("old-1")
        target.put_nowait("old-2")
        dropped = _put_latest(target, "newest")
        self.assertEqual(dropped, 1)
        self.assertEqual(target.get_nowait(), "old-2")
        self.assertEqual(target.get_nowait(), "newest")

    def test_put_latest_never_drops_stop_sentinel(self) -> None:
        target = queue.Queue(maxsize=1)
        target.put_nowait(_STOP)
        with self.assertRaises(RuntimeError):
            _put_latest(target, "newest")

    def test_build_low_res_focus_rois_returns_requested_regions(self) -> None:
        rois = _build_low_res_focus_rois(
            frame_width=224,
            frame_height=480,
            region_names=["upper_text", "lower_map"],
            enabled=True,
        )
        # upper_text: (0, 0, 224, 216)  — top 45%
        # lower_map:  (0, 192, 224, 480) — bottom 60%
        self.assertEqual(rois, [(0, 0, 224, 216), (0, 192, 224, 480)])

    def test_build_low_res_focus_rois_respects_enabled_flag(self) -> None:
        self.assertEqual(_build_low_res_focus_rois(224, 480, ["upper_text"], enabled=False), [])

    def test_select_render_state_uses_latest_result_not_after_frame(self) -> None:
        history = [
            (
                10,
                [Detection(entity_type="ADDRESS", score=0.9, bbox=(1, 2, 3, 4), text="a")],
                OcrResult(frame_index=10, detections=[], ocr_region_count=1, pii_detection_count=1, ocr_mode="full", ocr_elapsed_ms=10.0),
            ),
            (
                20,
                [Detection(entity_type="ADDRESS", score=0.9, bbox=(5, 6, 7, 8), text="b")],
                OcrResult(frame_index=20, detections=[], ocr_region_count=1, pii_detection_count=1, ocr_mode="roi", ocr_elapsed_ms=10.0),
            ),
        ]
        detections, result = _select_render_state(18, history)
        self.assertEqual([item.text for item in detections], ["a"])
        self.assertIsNotNone(result)
        self.assertEqual(result.frame_index, 10)

    def test_parse_capture_source_supports_avfoundation(self) -> None:
        self.assertEqual(_parse_capture_source("avfoundation:1"), ("avfoundation", "1"))

    def test_parse_capture_source_supports_dshow(self) -> None:
        self.assertEqual(_parse_capture_source("dshow:0"), ("dshow", "0"))

    def test_parse_capture_source_dshow_with_spaces(self) -> None:
        self.assertEqual(_parse_capture_source("  dshow: 2  "), ("dshow", "2"))

    def test_parse_capture_source_leaves_normal_paths_unchanged(self) -> None:
        self.assertEqual(_parse_capture_source("samples/input.mp4"), (None, "samples/input.mp4"))

    @mock.patch("python.vsd_oss.pipeline.choose_default_capture_source", return_value="dshow:3")
    @mock.patch("python.vsd_oss.pipeline.list_capture_devices", return_value=["dummy"])
    def test_resolve_auto_capture_source_returns_selected_source(self, mock_list_devices, mock_choose_default) -> None:
        self.assertEqual(_resolve_auto_capture_source(), "dshow:3")
        mock_list_devices.assert_called_once_with(15)
        mock_choose_default.assert_called_once_with(["dummy"])

    @mock.patch("python.vsd_oss.pipeline._resolve_auto_capture_source", return_value="dshow:2")
    def test_open_video_capture_auto_reuses_resolved_backend(self, _mock_resolve) -> None:
        class _FakeCapture:
            pass

        class _FakeCv2:
            CAP_DSHOW = 700
            CAP_MSMF = 1400
            CAP_AVFOUNDATION = 1200

            def __init__(self) -> None:
                self.calls: list[tuple[int | str, int | None]] = []

            def VideoCapture(self, source, backend=None):
                self.calls.append((source, backend))
                return _FakeCapture()

        fake_cv2 = _FakeCv2()
        with mock.patch.dict("sys.modules", {"cv2": fake_cv2}):
            capture, desc = _open_video_capture("camera:auto")
        self.assertIsInstance(capture, _FakeCapture)
        self.assertEqual(fake_cv2.calls, [(2, fake_cv2.CAP_DSHOW)])
        self.assertIn("dshow:2", desc)


if __name__ == "__main__":
    unittest.main()
