# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for VSD Desktop application.

Usage:
    pyinstaller vsd_desktop.spec --clean --noconfirm
"""

import sys
from pathlib import Path

block_cipher = None

PROJECT_ROOT = Path(SPECPATH).parent

# ---------- Collect data files ----------
datas = [
    # Config files
    (str(PROJECT_ROOT / "config"), "config"),
    # Sample video
    (str(PROJECT_ROOT / "samples"), "samples"),
]

model_cache = PROJECT_ROOT / ".model-cache"
if model_cache.exists():
    datas.append((str(model_cache), ".model-cache"))

# ---------- Collect hidden imports ----------
# PyInstaller cannot detect dynamic imports in vsd_oss modules
hiddenimports = [
    # vsd_oss package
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
    # PaddleOCR internals
    "paddleocr",
    "paddle",
    "paddle.fluid",
    "paddle.dataset",
    "paddlenlp",
    # CnOCR internals
    "cnocr",
    "cnstd",
    # Presidio
    "presidio_analyzer",
    "presidio_analyzer.nlp_engine",
    # Norfair
    "norfair",
    # Image / Video
    "cv2",
    "numpy",
    "PIL",
    "PIL._tkinter_finder",
    # Logging
    "logging",
    "logging.handlers",
    # Threading / Queue
    "queue",
    "threading",
    # JSON
    "json",
]

# ---------- Analysis ----------
a = Analysis(
    [str(PROJECT_ROOT / "scripts" / "run_desktop_app.py")],
    pathex=[str(PROJECT_ROOT / "python")],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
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
    console=False,       # GUI application, no console window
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
