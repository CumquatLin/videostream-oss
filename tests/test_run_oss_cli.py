import importlib.util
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
        self.assertFalse(MODULE._is_live_capture_source("samples/input.mp4"))
        self.assertFalse(MODULE._is_live_capture_source("rtsp://127.0.0.1/live"))


class DesktopSourceTests(unittest.TestCase):
    def test_desktop_live_capture_source_detection(self) -> None:
        try:
            from python.vsd_oss.desktop_app import _is_live_capture_source
        except ImportError:
            self.skipTest("PyQt6/PyQt5 not installed in this environment")

        self.assertTrue(_is_live_capture_source("avfoundation:2"))
        self.assertTrue(_is_live_capture_source("camera:1"))
        self.assertTrue(_is_live_capture_source("dshow:0"))
        self.assertFalse(_is_live_capture_source("/tmp/input.mp4"))

    def test_desktop_imports_plain_text_edit(self) -> None:
        try:
            from python.vsd_oss import desktop_app
        except ImportError:
            self.skipTest("PyQt6/PyQt5 not installed in this environment")

        self.assertTrue(hasattr(desktop_app, "QPlainTextEdit"))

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
        )

        try:
            with patch.object(desktop_app, "list_capture_devices", return_value=[fake_device]):
                window._scan_devices()
            self.assertEqual(window.input_edit.text(), "avfoundation:0")
        finally:
            window.close()
            app.quit()


if __name__ == "__main__":
    unittest.main()
