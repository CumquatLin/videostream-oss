import unittest

from pathlib import Path

from python.vsd_oss.ocr_engine import _resolve_model_root, build_preprocessed_variants, resolve_ocr_device

try:
    import numpy as np
except Exception:
    np = None


class _FakeCuda:
    def __init__(self, count: int) -> None:
        self._count = count

    def device_count(self) -> int:
        return self._count


class _FakeDevice:
    def __init__(self, compiled_with_cuda: bool, count: int) -> None:
        self._compiled_with_cuda = compiled_with_cuda
        self.cuda = _FakeCuda(count)

    def is_compiled_with_cuda(self) -> bool:
        return self._compiled_with_cuda


class _FakePaddle:
    def __init__(self, compiled_with_cuda: bool, count: int) -> None:
        self.device = _FakeDevice(compiled_with_cuda, count)


class OcrEngineTests(unittest.TestCase):
    def test_resolve_device_prefers_gpu_in_auto_mode(self) -> None:
        paddle = _FakePaddle(compiled_with_cuda=True, count=1)
        self.assertEqual(resolve_ocr_device("auto", fallback_to_cpu=True, paddle_module=paddle), "gpu:0")

    def test_resolve_device_falls_back_to_cpu_when_gpu_unavailable(self) -> None:
        paddle = _FakePaddle(compiled_with_cuda=False, count=0)
        self.assertEqual(resolve_ocr_device("gpu:0", fallback_to_cpu=True, paddle_module=paddle), "cpu")

    def test_resolve_device_raises_when_gpu_required_but_unavailable(self) -> None:
        paddle = _FakePaddle(compiled_with_cuda=False, count=0)
        with self.assertRaises(RuntimeError):
            resolve_ocr_device("gpu:0", fallback_to_cpu=False, paddle_module=paddle)

    def test_build_preprocessed_variants_includes_requested_modes(self) -> None:
        if np is None:
            self.skipTest("numpy is not available in the current environment")
        frame = np.full((20, 10, 3), 200, dtype=np.uint8)
        variants = build_preprocessed_variants(frame, upscale_factor=3.0, variants=["clahe", "otsu"])
        self.assertEqual([name for name, _, _ in variants], ["original", "clahe", "otsu"])
        self.assertEqual(variants[0][1].shape[:2], (60, 30))
        self.assertEqual(variants[0][2], 3.0)

    def test_resolve_model_root_makes_relative_paths_workspace_local(self) -> None:
        resolved = _resolve_model_root(".model-cache/cnocr")
        self.assertEqual(resolved, Path.cwd() / ".model-cache" / "cnocr")
        self.assertIsInstance(resolved, Path)


if __name__ == "__main__":
    unittest.main()
