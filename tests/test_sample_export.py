"""Decode the actual bundled clip and check that validation catches bad exports."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from python.vsd_oss.config import load_config
from python.vsd_oss.ffmpeg_io import FfmpegRawWriter
from python.vsd_oss.models import TextRegion
from python.vsd_oss.pipeline import VideoPrivacyPipeline
from scripts.verify_sample import ROOT, SAMPLE, verify_sample


class SampleExportTests(unittest.TestCase):
    def test_original_clip_fails_the_mask_check(self):
        with self.assertRaisesRegex(ValueError, "not solid black"):
            verify_sample(SAMPLE)

    def test_input_cannot_be_overwritten_through_a_hard_link(self):
        cfg = load_config(ROOT / "config/open_source_pipeline.json")
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "input.mp4"
            source.write_bytes(b"untouched")
            alias = source.with_name("other.mp4")
            alias.hardlink_to(source)
            cfg.input.source = str(source)
            for output in (source, alias):
                cfg.output.target = str(output)
                with self.assertRaisesRegex(ValueError, "different files"):
                    VideoPrivacyPipeline(cfg).run()
            self.assertEqual(source.read_bytes(), b"untouched")

    def test_failed_encoder_reports_error_and_closes_pipes(self):
        process = Mock()
        process.wait.return_value = 1
        with patch("python.vsd_oss.ffmpeg_io._resolve_ffmpeg_executable", return_value="ffmpeg"), \
             patch("python.vsd_oss.ffmpeg_io.subprocess.Popen", return_value=process), \
             patch.object(FfmpegRawWriter, "_drain_stderr"):
            writer = FfmpegRawWriter("test.mp4", 640, 360, 25, "libx264", "medium", 18)
            with self.assertRaisesRegex(RuntimeError, "failed to finalize"):
                writer.close()
            writer.close()
        process.stdin.close.assert_called_once()
        process.stderr.close.assert_called_once()

    def test_cpu_export_preserves_every_frame_and_masks_the_identifier(self):
        cfg = load_config(ROOT / "config/open_source_pipeline.json")
        cfg.ocr.warmup = False
        cfg.input.source = str(SAMPLE)
        cfg.privacy.sticky_mask_padding = 0
        cfg.privacy.sticky_mask_right_expand = 0
        cfg.mask.default_padding = 0
        # Simulate just the OCR response. Use the real reader, rules, tracker,
        # renderer, video encoder and decoder to check the complete export.
        region = TextRegion(text="VSD123456", score=0.99, bbox=(86, 146, 480, 223))
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "masked.mp4"
            cfg.output.target = str(target)
            pipeline = VideoPrivacyPipeline(cfg)
            with patch.object(pipeline._ocr, "recognize", return_value=[region]) as recognize:
                pipeline.run()
            self.assertEqual(recognize.call_count, 13)
            self.assertEqual(verify_sample(target), 50)
