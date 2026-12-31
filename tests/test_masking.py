import unittest

from python.vsd_oss.config import MaskConfig
from python.vsd_oss.masking import MaskRenderer, expand_bbox
from python.vsd_oss.models import Detection

try:
    import numpy as np
except Exception:
    np = None


class MaskingTests(unittest.TestCase):
    def test_expand_bbox_clamps_to_frame(self) -> None:
        self.assertEqual(expand_bbox((5, 5, 10, 10), 8, 20, 20), (0, 0, 18, 18))

    def test_expand_bbox_enforces_minimum_size(self) -> None:
        self.assertEqual(expand_bbox((10, 10, 20, 20), 0, 100, 100, min_width=40, min_height=30), (0, 0, 40, 30))

    def test_solid_mask_changes_pixels(self) -> None:
        if np is None:
            self.skipTest("numpy is not available in the current environment")
        frame = np.full((20, 20, 3), 255, dtype=np.uint8)
        renderer = MaskRenderer(MaskConfig(default_style="solid", default_padding=0, entity_styles={"PHONE_NUMBER": "solid"}))
        masked = renderer.apply(
            frame,
            [Detection(entity_type="PHONE_NUMBER", score=0.9, bbox=(2, 2, 10, 10), text="13000000000")],
        )
        self.assertTrue((masked[3:9, 3:9] == 0).all())

    def test_replacement_text_renders_overlay(self) -> None:
        if np is None:
            self.skipTest("numpy is not available in the current environment")
        frame = np.full((40, 120, 3), 255, dtype=np.uint8)
        renderer = MaskRenderer(
            MaskConfig(
                default_style="mosaic",
                default_padding=0,
                replacement_text="***",
                replacement_text_entities=["PHONE_NUMBER"],
                entity_styles={"PHONE_NUMBER": "mosaic"},
                entity_min_widths={"PHONE_NUMBER": 80},
                entity_min_heights={"PHONE_NUMBER": 24},
            )
        )
        masked = renderer.apply(
            frame,
            [Detection(entity_type="PHONE_NUMBER", score=0.9, bbox=(10, 10, 30, 20), text="13000000000")],
        )
        self.assertFalse((masked == 255).all())

    def test_replacement_text_candidates_cycle(self) -> None:
        renderer = MaskRenderer(
            MaskConfig(
                replacement_text_enabled=True,
                replacement_text_candidates=["***", "###", "XXX"],
                replacement_text_strategy="cycle",
            )
        )
        first = renderer._resolve_replacement_text(Detection(entity_type="PERSON", score=0.9, bbox=(0, 0, 1, 1), text="张三"))
        second = renderer._resolve_replacement_text(Detection(entity_type="PERSON", score=0.9, bbox=(0, 0, 1, 1), text="李四"))
        self.assertEqual(first, "***")
        self.assertEqual(second, "###")

    def test_person_mask_uses_text_length_min_width(self) -> None:
        if np is None:
            self.skipTest("numpy is not available in the current environment")
        frame = np.full((40, 120, 3), 255, dtype=np.uint8)
        renderer = MaskRenderer(
            MaskConfig(
                default_style="solid",
                default_padding=0,
                entity_styles={"PERSON": "solid"},
            )
        )
        masked = renderer.apply(
            frame,
            [Detection(entity_type="PERSON", score=0.9, bbox=(50, 10, 56, 18), text="张三")],
        )
        self.assertTrue((masked[12:30, 35:71] == 0).any())

    def test_forced_mask_regions_render_even_without_detections(self) -> None:
        if np is None:
            self.skipTest("numpy is not available in the current environment")
        frame = np.full((40, 60, 3), 255, dtype=np.uint8)
        renderer = MaskRenderer(
            MaskConfig(
                default_style="mosaic",
                forced_mask_regions=[[5, 5, 20, 20], [30, 10, 45, 25]],
                forced_mask_style="solid",
            )
        )

        masked = renderer.apply(frame, [])

        self.assertTrue((masked[6:19, 6:19] == 0).all())
        self.assertTrue((masked[11:24, 31:44] == 0).all())


if __name__ == "__main__":
    unittest.main()
