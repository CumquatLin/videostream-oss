#!/usr/bin/env python3
from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PYTHON_ROOT = ROOT / "python"
if str(PYTHON_ROOT) not in sys.path:
    sys.path.insert(0, str(PYTHON_ROOT))


def _configure_qt_runtime() -> None:
    """Point Qt to the bundled plugin directories for source runs on Windows."""
    if os.name != "nt":
        return

    plugin_path: str | None = None
    bin_path: str | None = None

    try:
        import PyQt5

        qt_root = Path(PyQt5.__file__).resolve().parent / "Qt5"
        plugin_dir = qt_root / "plugins"
        bin_dir = qt_root / "bin"
        if plugin_dir.exists():
            plugin_path = str(plugin_dir)
        if bin_dir.exists():
            bin_path = str(bin_dir)
    except Exception:
        plugin_path = None

    if plugin_path:
        platform_path = str(Path(plugin_path) / "platforms")
        os.environ["QT_PLUGIN_PATH"] = plugin_path
        os.environ["QT_QPA_PLATFORM_PLUGIN_PATH"] = platform_path
        os.environ.setdefault("QT_QPA_PLATFORM", "windows")

    search_paths: list[str] = []
    if bin_path:
        search_paths.append(bin_path)
    if plugin_path:
        search_paths.append(plugin_path)
        search_paths.append(str(Path(plugin_path) / "platforms"))

    if hasattr(os, "add_dll_directory"):
        for path in search_paths:
            try:
                os.add_dll_directory(path)
            except OSError:
                pass

    current_path = os.environ.get("PATH", "")
    for path in reversed(search_paths):
        if path.lower() not in current_path.lower():
            current_path = f"{path};{current_path}" if current_path else path
    os.environ["PATH"] = current_path


_configure_qt_runtime()


def _packaged_executable() -> Path:
    return ROOT / "dist" / "VSD视频隐私遮盖系统" / "VSD视频隐私遮盖系统.exe"


def _packaged_env() -> dict[str, str]:
    env = os.environ.copy()
    env["PADDLE_PDX_CACHE_HOME"] = str(ROOT / ".vsd-cache" / "vsd-pdx-cache")
    env["PADDLE_HOME"] = str(ROOT / ".vsd-cache" / "vsd-paddleocr-cache")
    env["PADDLEOCR_HOME"] = env["PADDLE_HOME"]
    env["PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK"] = "True"
    env["PADDLE_PDX_ENABLE_MKLDNN_BYDEFAULT"] = "False"
    return env


def _launch_packaged_app(smoke_ocr: bool) -> int:
    exe = _packaged_executable()
    if not exe.exists():
        return 2
    args = [str(exe)]
    if smoke_ocr:
        args.append("--smoke-ocr")
        return subprocess.run(args, cwd=str(exe.parent), env=_packaged_env()).returncode
    subprocess.Popen(args, cwd=str(exe.parent), env=_packaged_env())
    return 0


def _venv_python() -> Path:
    if os.name == "nt":
        return ROOT / ".venv-build" / "Scripts" / "python.exe"
    return ROOT / ".venv-build" / "bin" / "python"


def _should_reexec_into_venv() -> bool:
    venv_python = _venv_python()
    if not venv_python.exists():
        return False
    try:
        return Path(sys.executable).resolve() != venv_python.resolve()
    except Exception:
        return True


def _reexec_into_venv() -> int:
    args = [str(_venv_python()), str(Path(__file__).resolve()), *sys.argv[1:]]
    if "--smoke-ocr" in sys.argv[1:]:
        return subprocess.run(args, cwd=str(ROOT), env=os.environ.copy()).returncode
    subprocess.Popen(args, cwd=str(ROOT), env=os.environ.copy())
    return 0

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="VSD Desktop App")
    parser.add_argument("--smoke-ocr", action="store_true", help="Run OCR smoke test and exit")
    parser.add_argument("--source", action="store_true", help="Force running from the local Python environment")
    args = parser.parse_args()
    if _should_reexec_into_venv():
        sys.exit(_reexec_into_venv())
    if os.name == "nt" and not args.source:
        rc = _launch_packaged_app(smoke_ocr=args.smoke_ocr)
        if rc == 0:
            sys.exit(0)
        if rc != 2:
            sys.exit(rc)
    from vsd_oss.desktop_app import run_desktop_app
    run_desktop_app(smoke_ocr=args.smoke_ocr)
