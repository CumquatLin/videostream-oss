# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for VSD Desktop application.

Usage:
    pyinstaller vsd_desktop.spec --clean --noconfirm
"""

import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs, collect_submodules, copy_metadata

block_cipher = None

PROJECT_ROOT = Path(SPECPATH).parent


def _collect_optional(package: str) -> tuple[list[tuple[str, str]], list[tuple[str, str]], list[str]]:
    try:
        return (
            collect_data_files(package, include_py_files=True),
            collect_dynamic_libs(package),
            collect_submodules(package),
        )
    except Exception:
        return ([], [], [])


# ---------- Collect data files ----------
datas = [
    (str(PROJECT_ROOT / "config"), "config"),
    (str(PROJECT_ROOT / "samples"), "samples"),
]

for package_name in ("paddlex", "opencv-contrib-python", "sentencepiece"):
    try:
        datas += copy_metadata(package_name)
    except Exception:
        pass

model_cache = PROJECT_ROOT / ".model-cache"
if model_cache.exists():
    datas.append((str(model_cache), ".model-cache"))

paddle_home = Path.home() / ".paddleocr"
if paddle_home.exists():
    datas.append((str(paddle_home), ".paddleocr"))

binaries: list[tuple[str, str]] = []
hiddenimports = [
    "vsd_oss",
    "vsd_oss.config",
    "vsd_oss.pipeline",
    "vsd_oss.ocr_engine",
    "vsd_oss.pii",
    "vsd_oss.masking",
    "vsd_oss.tracking",
    "vsd_oss.ffmpeg_io",
    "vsd_oss.llm_arbiter",
    "vsd_oss.capture_devices",
    "vsd_oss.desktop_app",
    "vsd_oss.models",
    "presidio_analyzer",
    "presidio_analyzer.nlp_engine",
    "norfair",
    "cv2",
    "numpy",
    "PIL",
    "PIL._tkinter_finder",
    "logging",
    "logging.handlers",
    "queue",
    "threading",
    "json",
]

for package_name in ("paddleocr", "paddle", "paddlenlp", "cnocr", "cnstd", "sentencepiece"):
    package_datas, package_binaries, package_hiddenimports = _collect_optional(package_name)
    datas.extend(package_datas)
    # Filter out torch binaries
    binaries.extend([(src, dst) for src, dst in package_binaries if 'torch' not in src.lower()])
    # Filter out torch hidden imports
    hiddenimports.extend([imp for imp in package_hiddenimports if not imp.startswith('torch')])

package_datas, package_binaries, package_hiddenimports = _collect_optional("paddlex")
datas.extend(package_datas)
binaries.extend([(src, dst) for src, dst in package_binaries if 'torch' not in src.lower()])
hiddenimports.extend([imp for imp in package_hiddenimports if not imp.startswith('torch')])

paddlex_home = Path.home() / ".paddlex"
if paddlex_home.exists():
    datas.append((str(paddlex_home), ".paddlex"))

hiddenimports = sorted(set(hiddenimports))

# ---------- Analysis ----------
a = Analysis(
    [str(PROJECT_ROOT / "scripts" / "run_desktop_app.py")],
    pathex=[str(PROJECT_ROOT / "python")],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[str(PROJECT_ROOT / "scripts" / "pyinstaller_hooks")],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "tkinter",
        "matplotlib",
        "scipy",
        "IPython",
        "jupyter",
        "notebook",
        "pytest",
        "onnx",
        "onnx.reference",
        "torch",
        "torchvision",
        "torchaudio",
    ],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="VSD视频隐私遮盖系统",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(PROJECT_ROOT / "scripts" / "vsd_icon.ico") if (PROJECT_ROOT / "scripts" / "vsd_icon.ico").exists() else None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name="VSD视频隐私遮盖系统",
)
