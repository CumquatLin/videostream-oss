import unittest
from unittest import mock

from python.vsd_oss.capture_devices import CaptureDevice, merge_macos_capture_devices, list_capture_devices


class CaptureDeviceTests(unittest.TestCase):
    @mock.patch("python.vsd_oss.capture_devices.probe_avfoundation_indices")
    @mock.patch("python.vsd_oss.capture_devices.list_macos_video_devices")
    def test_merge_macos_capture_devices_maps_probe_results_by_order(self, mock_list_video, mock_probe) -> None:
        mock_list_video.return_value = [
            CaptureDevice(name="FaceTime"),
            CaptureDevice(name="UGREEN"),
            CaptureDevice(name="XiaoMi Mix"),
        ]
        mock_probe.return_value = [
            CaptureDevice(name="AVFoundation 0", source="avfoundation:0", width=1920, height=1080, fps=30.0, available=True),
            CaptureDevice(name="AVFoundation 1", source="avfoundation:1", width=1920, height=1080, fps=60.0, available=True),
        ]

        merged = merge_macos_capture_devices(4)

        self.assertEqual(merged[0].name, "FaceTime")
        self.assertEqual(merged[0].source, "avfoundation:0")
        self.assertEqual(merged[1].name, "UGREEN")
        self.assertEqual(merged[1].source, "avfoundation:1")
        self.assertEqual(merged[2].name, "XiaoMi Mix")
        self.assertEqual(merged[2].source, "")

    @mock.patch("python.vsd_oss.capture_devices.probe_avfoundation_indices")
    @mock.patch("python.vsd_oss.capture_devices.list_macos_video_devices")
    def test_merge_limits_probe_range_to_listed_devices(self, mock_list_video, mock_probe) -> None:
        mock_list_video.return_value = [
            CaptureDevice(name="FaceTime"),
            CaptureDevice(name="UGREEN"),
            CaptureDevice(name="XiaoMi Mix"),
        ]
        mock_probe.return_value = []

        merge_macos_capture_devices(8)

        mock_probe.assert_called_once_with(2)


class TestWindowsCaptureDevices(unittest.TestCase):
    """Tests for Windows DirectShow device enumeration."""

    def test_list_capture_devices_returns_list_on_any_platform(self) -> None:
        """list_capture_devices should always return a list."""
        for platform, backend in [("darwin", "macos"), ("win32", "windows")]:
            with self.subTest(platform=platform), mock.patch(
                "python.vsd_oss.capture_devices.sys.platform", platform
            ), mock.patch(
                f"python.vsd_oss.capture_devices.merge_{backend}_capture_devices", return_value=[]
            ) as merge:
                self.assertEqual(list_capture_devices(2), [])
                merge.assert_called_once_with(2)

    def test_list_windows_video_devices_returns_empty_on_linux(self) -> None:
        """On Linux, list_windows_video_devices should return empty."""
        from python.vsd_oss.capture_devices import list_windows_video_devices
        with mock.patch("python.vsd_oss.capture_devices.sys.platform", "linux"):
            result = list_windows_video_devices()
        self.assertEqual(result, [])

    def test_probe_dshow_indices_returns_empty_on_linux(self) -> None:
        """On Linux, probe_dshow_indices should return empty."""
        from python.vsd_oss.capture_devices import probe_dshow_indices
        with mock.patch("python.vsd_oss.capture_devices.sys.platform", "linux"):
            result = probe_dshow_indices(4)
        self.assertEqual(result, [])

    def test_merge_windows_capture_devices_returns_list(self) -> None:
        """merge_windows_capture_devices should return a list."""
        from python.vsd_oss.capture_devices import merge_windows_capture_devices
        with mock.patch("python.vsd_oss.capture_devices.list_windows_video_devices", return_value=[]), \
             mock.patch("python.vsd_oss.capture_devices.probe_dshow_indices", return_value=[]):
            result = merge_windows_capture_devices(4)
        self.assertIsInstance(result, list)

    def test_parse_capture_source_dshow(self) -> None:
        """_parse_capture_source should recognize dshow: prefix."""
        from python.vsd_oss.pipeline import _parse_capture_source
        backend, device = _parse_capture_source("dshow:0")
        self.assertEqual(backend, "dshow")
        self.assertEqual(device, "0")


if __name__ == "__main__":
    unittest.main()
