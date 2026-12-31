from __future__ import annotations

import sys
from dataclasses import dataclass as _dataclass


if sys.version_info >= (3, 10):
    dataclass = _dataclass
else:
    def dataclass(*args, **kwargs):
        kwargs.pop("slots", None)
        return _dataclass(*args, **kwargs)
