"""Small deterministic checks for safe defaults and delayed OCR."""
import json
from pathlib import Path
import time
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit

import numpy as np

from python.vsd_oss.config import load_config
from python.vsd_oss.models import TextRegion
from python.vsd_oss.pii import LlmReviewEvent
from python.vsd_oss.pipeline import VideoPrivacyPipeline, _format_llm_review_message

ROOT = Path(__file__).resolve().parents[1]


class PublicPipelineTests(unittest.TestCase):
    def test_shipped_profiles_use_the_local_fixture_and_no_external_services(self):
        for profile in (ROOT / "config").glob("*.json"):
            with self.subTest(profile=profile.name):
                data = json.loads(profile.read_text(encoding="utf-8"))
                source = data["input"].get("source") or data["input"]["url"]
                self.assertEqual(Path(source), Path("samples/input.mp4"))
                self.assertFalse(data["output"].get("stream_url"))
                self.assertFalse(data.get("debug"))
                llm = data.get("llm", {})
                self.assertFalse(llm.get("api_key"))
                if llm.get("endpoint"):
                    self.assertIn(urlsplit(llm["endpoint"]).hostname, ("localhost", "127.0.0.1", "::1"))
                if profile.name != "default.json":
                    load_config(profile)

    def make_pipeline(self, realtime=False):
        config = load_config(ROOT / "config" / "open_source_pipeline.json")
        config.input.source = str(ROOT / "samples" / "input.mp4")
        config.output.target = ""
        config.ocr.warmup = False
        config.ocr.process_every_n_frames = 1
        config.realtime.enabled = realtime
        config.realtime.pace_to_input_fps = False
        config.realtime.drop_frames_when_behind = False
        config.realtime.ocr_result_queue_size = 1
        config.debug = True
        return VideoPrivacyPipeline(config)

    def test_first_frame_waits_for_ocr_even_when_the_clip_is_only_one_frame(self):
        for realtime in (True, False):
            with self.subTest(realtime=realtime):
                pipeline = self.make_pipeline(realtime)
                seen = []
                logs = []

                def recognize(*args, **kwargs):
                    time.sleep(0.03)
                    return [TextRegion(text="VSD123456", score=1.0, bbox=(85, 146, 480, 223))]

                with patch.object(pipeline._ocr, "recognize", side_effect=recognize):
                    pipeline.run(max_frames=1, on_preview=lambda frame, stats: seen.append((frame, stats)),
                                 on_log=logs.append)
                self.assertEqual(len(seen), 1)
                frame, stats = seen[0]
                self.assertGreater(stats.pii_detection_count, 0)
                self.assertFalse(np.any(frame[160:205, 100:470]))
                self.assertTrue(np.any(frame[:30]))
                self.assertNotIn("VSD123456", "\n".join(logs))

    def test_offline_samples_wait_for_the_result_of_the_matching_frame(self):
        pipeline = self.make_pipeline()
        outputs = []
        with patch.object(pipeline._ocr, "recognize", side_effect=[
            [], [TextRegion(text="VSD123456", score=1.0, bbox=(85, 146, 480, 223))], []
        ]) as ocr:
            pipeline.run(max_frames=3, on_preview=lambda f, stats: outputs.append(f[160:205, 100:470]))
        self.assertEqual(ocr.call_count, 3)
        self.assertEqual(len(outputs), 3)
        self.assertTrue(np.any(outputs[0]))
        self.assertFalse(np.any(outputs[1]))

    def test_ocr_error_cannot_flush_raw_frames(self):
        pipeline = self.make_pipeline()
        emitted = []
        with patch.object(pipeline._ocr, "recognize", side_effect=RuntimeError("ocr failed")):
            with self.assertRaisesRegex(RuntimeError, "ocr failed"):
                pipeline.run(max_frames=2, on_frame=emitted.append)
        self.assertEqual(emitted, [])

    def test_review_log_omits_labels_from_the_input_and_model_explanations(self):
        event = LlmReviewEvent(mode="combined", text="PRIVATE-TEXT", candidate_entity="PERSON",
                               outcome="decision", reason="PRIVATE-DETAIL")
        self.assertNotIn("PRIVATE", _format_llm_review_message(0, event))


if __name__ == "__main__":
    unittest.main()
