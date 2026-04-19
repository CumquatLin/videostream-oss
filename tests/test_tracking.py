import unittest

from python.vsd_oss.config import TrackerConfig
from python.vsd_oss.models import Detection
from python.vsd_oss.tracking import TrackingManager


class TrackingTests(unittest.TestCase):
    def test_norfair_backend_accepts_detection_points(self) -> None:
        config = TrackerConfig(enabled=True, backend="norfair", distance_threshold=24.0, hit_counter_max=8, initialization_delay=1, ttl_frames=10)
        tracker = TrackingManager(config)
        detection = Detection(
            entity_type="ADDRESS",
            score=0.9,
            bbox=(10, 20, 100, 120),
            text="请前往签到地点",
            metadata={},
        )
        tracked = tracker.update([detection])
        self.assertEqual(len(tracked), 1)
        self.assertEqual(tracked[0].entity_type, "ADDRESS")

    def test_min_hits_before_output_delays_new_track(self) -> None:
        config = TrackerConfig(enabled=True, backend="distance", distance_threshold=24.0, ttl_frames=10, min_hits_before_output=2)
        tracker = TrackingManager(config)
        detection = Detection(
            entity_type="ADDRESS",
            score=0.9,
            bbox=(10, 20, 100, 120),
            text="请前往签到地点",
            metadata={},
        )

        first = tracker.update([detection])
        second = tracker.update([detection])

        self.assertEqual(first, [])
        self.assertEqual(len(second), 1)
        self.assertEqual(second[0].metadata["track_hits"], 2)

    def test_smoothing_alpha_blends_bbox_and_keeps_track_during_gap(self) -> None:
        config = TrackerConfig(enabled=True, backend="distance", distance_threshold=40.0, ttl_frames=2, smoothing_alpha=0.5)
        tracker = TrackingManager(config)
        first_detection = Detection(
            entity_type="ADDRESS",
            score=0.9,
            bbox=(0, 0, 10, 10),
            text="地址一",
            metadata={},
        )
        second_detection = Detection(
            entity_type="ADDRESS",
            score=0.95,
            bbox=(10, 10, 20, 20),
            text="地址一",
            metadata={},
        )

        tracker.update([first_detection])
        smoothed = tracker.update([second_detection])
        retained = tracker.update([])

        self.assertEqual(smoothed[0].bbox, (5, 5, 15, 15))
        self.assertEqual(retained[0].bbox, (5, 5, 15, 15))

    def test_tick_keeps_track_visible_while_consuming_ttl(self) -> None:
        config = TrackerConfig(enabled=True, backend="distance", distance_threshold=24.0, ttl_frames=2)
        tracker = TrackingManager(config)
        detection = Detection(
            entity_type="PERSON",
            score=0.92,
            bbox=(20, 20, 80, 60),
            text="张三",
            metadata={},
        )

        tracker.update([detection])
        first_gap = tracker.tick()
        second_gap = tracker.tick()

        self.assertEqual(len(first_gap), 1)
        self.assertEqual(first_gap[0].bbox, detection.bbox)
        self.assertEqual(len(second_gap), 1)
        self.assertEqual(second_gap[0].bbox, detection.bbox)
        self.assertEqual(tracker.tick(), [])


if __name__ == "__main__":
    unittest.main()
