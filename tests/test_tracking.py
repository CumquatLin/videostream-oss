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


if __name__ == "__main__":
    unittest.main()
