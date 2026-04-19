"""Custom PyInstaller hook for PyQt5.QtWidgets on Windows.

PyInstaller's default Qt hook asks Qt for the plugin directory. On this machine
Qt returns a mangled path because Python is installed under a non-ASCII user
directory, which breaks analysis. We sidestep that by collecting the required
plugin DLLs from PyQt5's actual package path.
"""

from pathlib import Path

import PyQt5

hiddenimports = [
    "PyQt5.QtCore",
    "PyQt5.QtGui",
]

binaries = []
datas = []

_qt_root = Path(PyQt5.__file__).resolve().parent / "Qt5"

for _plugin_name in ("platforms", "platformthemes", "styles"):
    _plugin_dir = _qt_root / "plugins" / _plugin_name
    if _plugin_dir.exists():
        binaries.extend(
            (str(_dll), f"PyQt5/Qt5/plugins/{_plugin_name}")
            for _dll in _plugin_dir.glob("*.dll")
        )
