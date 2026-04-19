"""PyQt6 / PyQt5 桌面应用 - 视频隐私遮盖系统 (VSD Desktop)

提供图形界面来配置和运行视频隐私遮盖管线。
优先使用 PyQt6，若不可用则回退到 PyQt5。
"""

from __future__ import annotations

import queue
import sys
import threading
from datetime import datetime
from pathlib import Path
from typing import Any

# ---------------------------------------------------------------------------
# PyQt6 / PyQt5 兼容导入
# ---------------------------------------------------------------------------
try:
    from PyQt6.QtCore import (
        QCoreApplication,
        QTimer,
        Qt,
        pyqtSignal,
    )
    from PyQt6.QtGui import QAction, QFont, QImage, QPixmap
    from PyQt6.QtWidgets import (
        QAbstractSpinBox,
        QApplication,
        QButtonGroup,
        QCheckBox,
        QComboBox,
        QFileDialog,
        QFrame,
        QGroupBox,
        QHBoxLayout,
        QHeaderView,
        QLabel,
        QLineEdit,
        QMainWindow,
        QMessageBox,
        QPlainTextEdit,
        QPushButton,
        QRadioButton,
        QScrollArea,
        QSizePolicy,
        QSpinBox,
        QStatusBar,
        QToolButton,
        QVBoxLayout,
        QWidget,
    )
    _QT_VERSION = 6
except ImportError:
    from PyQt5.QtCore import (
        QCoreApplication,
        QTimer,
        Qt,
        pyqtSignal,
    )
    from PyQt5.QtGui import QFont, QImage, QPixmap
    from PyQt5.QtWidgets import (
        QAbstractSpinBox,
        QApplication,
        QButtonGroup,
        QCheckBox,
        QComboBox,
        QFileDialog,
        QFrame,
        QGroupBox,
        QHBoxLayout,
        QHeaderView,
        QLabel,
        QLineEdit,
        QMainWindow,
        QMessageBox,
        QPlainTextEdit,
        QPushButton,
        QRadioButton,
        QScrollArea,
        QSizePolicy,
        QSpinBox,
        QStatusBar,
        QToolButton,
        QVBoxLayout,
        QWidget,
    )
    _QT_VERSION = 5

from .capture_devices import choose_default_capture_source, list_capture_devices
from .config import PipelineConfig, load_config
from .pipeline import VideoPrivacyPipeline

# ---------------------------------------------------------------------------
# 路径常量
# ---------------------------------------------------------------------------
APP_ROOT = Path(__file__).resolve().parents[2]
BUNDLE_ROOT = Path(getattr(sys, "_MEIPASS", APP_ROOT))
EXECUTABLE_ROOT = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else APP_ROOT


def _resource_search_roots() -> list[Path]:
    """Return likely roots for bundled resources in dev and PyInstaller layouts."""
    roots = [
        APP_ROOT,
        BUNDLE_ROOT,
        EXECUTABLE_ROOT,
        APP_ROOT / "_internal",
        BUNDLE_ROOT / "_internal",
        EXECUTABLE_ROOT / "_internal",
    ]
    deduped: list[Path] = []
    seen: set[str] = set()
    for root in roots:
        key = str(root)
        if key in seen:
            continue
        seen.add(key)
        deduped.append(root)
    return deduped


def _resolve_resource_dir(name: str) -> Path:
    """Resolve a bundled resource directory for dev and PyInstaller runs."""
    candidates = [root / name for root in _resource_search_roots()]
    for candidate in candidates:
        if candidate.exists():
            return candidate
    return candidates[0]


def _resolve_resource_file(*parts: str) -> Path:
    """Resolve a bundled resource file for dev and PyInstaller runs."""
    relative = Path(*parts)
    candidates = [root / relative for root in _resource_search_roots()]
    for candidate in candidates:
        if candidate.exists():
            return candidate
    return candidates[0]


ROOT = APP_ROOT
CONFIG_DIR = _resolve_resource_dir("config")
DEFAULT_CONFIG = _resolve_resource_file("config", "open_source_pipeline.json")
DEFAULT_LIVE_OUTPUT = ROOT / "output" / "live_capture_masked.mp4"
MAX_LOG_BLOCKS = 300
MAX_EVENTS_PER_POLL = 40
PREVIEW_FRAME_INTERVAL = 3
MASK_STYLE_OPTIONS: list[tuple[str, str]] = [
    ("mosaic", "马赛克"),
    ("blur", "模糊"),
    ("solid", "实心遮挡"),
]


def _set_mask_style_combo(combo: QComboBox, style: str) -> None:
    normalized = (style or "").strip().lower()
    index = combo.findData(normalized)
    if index < 0:
        index = combo.findData("mosaic")
    if index >= 0:
        combo.setCurrentIndex(index)


def _populate_mask_style_combo(combo: QComboBox, current_style: str) -> None:
    combo.clear()
    for value, label in MASK_STYLE_OPTIONS:
        combo.addItem(label, value)
    _set_mask_style_combo(combo, current_style)


def _current_mask_style(combo: QComboBox, fallback: str = "mosaic") -> str:
    value = combo.currentData()
    if isinstance(value, str) and value.strip():
        return value.strip().lower()
    return fallback

# ---------------------------------------------------------------------------
# 平台字体
# ---------------------------------------------------------------------------
if sys.platform == "win32":
    _FONT_FAMILY = "Microsoft YaHei UI"
elif sys.platform == "darwin":
    _FONT_FAMILY = "PingFang SC"
else:
    _FONT_FAMILY = "Noto Sans CJK SC"

_MONO_FONT = "Menlo" if sys.platform == "darwin" else ("Consolas" if sys.platform == "win32" else "Monospace")

# ---------------------------------------------------------------------------
# 深色主题 QSS
# ---------------------------------------------------------------------------
DARK_QSS = f"""
/* ---- 全局 ---- */
QMainWindow, QWidget {{
    background-color: #1e1e2e;
    color: #e0e0e0;
    font-family: "{_FONT_FAMILY}", sans-serif;
    font-size: 13px;
}}

/* ---- 滚动条 ---- */
QScrollArea {{
    border: none;
    background: transparent;
}}
QScrollBar:vertical {{
    background: #1e1e2e;
    width: 8px;
    border: none;
}}
QScrollBar::handle:vertical {{
    background: #4a4a5e;
    border-radius: 4px;
    min-height: 30px;
}}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0px;
}}
QScrollBar:horizontal {{
    background: #1e1e2e;
    height: 8px;
    border: none;
}}
QScrollBar::handle:horizontal {{
    background: #4a4a5e;
    border-radius: 4px;
    min-width: 30px;
}}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{
    width: 0px;
}}

/* ---- 分组面板 ---- */
QGroupBox {{
    border: 1px solid #3a3a50;
    border-radius: 8px;
    margin-top: 14px;
    padding: 14px 10px 10px 10px;
    font-weight: bold;
    font-size: 13px;
    color: #c0c0d0;
    background-color: #2a2a3c;
}}
QGroupBox::title {{
    subcontrol-origin: margin;
    subcontrol-position: top left;
    left: 12px;
    padding: 0 6px;
    color: #c0c0d0;
}}

/* ---- 输入框 ---- */
QLineEdit, QSpinBox {{
    background-color: #363650;
    border: 1px solid #4a4a5e;
    border-radius: 4px;
    padding: 6px 10px;
    color: #e0e0e0;
    font-size: 13px;
    min-height: 22px;
}}
QLineEdit:focus, QSpinBox:focus {{
    border-color: #7c3aed;
}}
QLineEdit:disabled, QSpinBox:disabled {{
    background-color: #2a2a3c;
    color: #666680;
}}

/* ---- 下拉框 ---- */
QComboBox {{
    background-color: #363650;
    border: 1px solid #4a4a5e;
    border-radius: 4px;
    padding: 6px 10px;
    color: #e0e0e0;
    font-size: 13px;
    min-height: 22px;
}}
QComboBox:focus {{
    border-color: #7c3aed;
}}
QComboBox::drop-down {{
    border: none;
    width: 24px;
}}
QComboBox::down-arrow {{
    image: none;
    border-left: 5px solid transparent;
    border-right: 5px solid transparent;
    border-top: 6px solid #8888a0;
    margin-right: 6px;
}}
QComboBox QAbstractItemView {{
    background-color: #2a2a3c;
    border: 1px solid #4a4a5e;
    color: #e0e0e0;
    selection-background-color: #7c3aed;
    selection-color: #ffffff;
    outline: none;
}}

/* ---- 按钮 ---- */
QPushButton {{
    background-color: #363650;
    border: 1px solid #4a4a5e;
    border-radius: 6px;
    padding: 7px 16px;
    color: #e0e0e0;
    font-size: 13px;
    font-weight: bold;
}}
QPushButton:hover {{
    background-color: #42425a;
    border-color: #7c3aed;
}}
QPushButton:pressed {{
    background-color: #2a2a3c;
}}
QPushButton:disabled {{
    background-color: #2a2a3c;
    color: #555570;
    border-color: #333348;
}}

/* ---- 开始按钮（绿色） ---- */
QPushButton#startButton {{
    background-color: #22c55e;
    border: none;
    border-radius: 8px;
    padding: 12px 24px;
    color: #ffffff;
    font-size: 15px;
    font-weight: bold;
}}
QPushButton#startButton:hover {{
    background-color: #16a34a;
}}
QPushButton#startButton:pressed {{
    background-color: #15803d;
}}
QPushButton#startButton:disabled {{
    background-color: #1a3a28;
    color: #4a7a5a;
}}

/* ---- 停止按钮（红色） ---- */
QPushButton#stopButton {{
    background-color: #ef4444;
    border: none;
    border-radius: 8px;
    padding: 12px 24px;
    color: #ffffff;
    font-size: 15px;
    font-weight: bold;
}}
QPushButton#stopButton:hover {{
    background-color: #dc2626;
}}
QPushButton#stopButton:pressed {{
    background-color: #b91c1c;
}}
QPushButton#stopButton:disabled {{
    background-color: #3a1a1a;
    color: #7a4a4a;
}}

/* ---- 清空日志按钮（灰色小号） ---- */
QPushButton#clearLogButton {{
    background-color: #363650;
    border: 1px solid #4a4a5e;
    border-radius: 4px;
    padding: 5px 12px;
    color: #8888a0;
    font-size: 12px;
    font-weight: normal;
}}
QPushButton#clearLogButton:hover {{
    background-color: #42425a;
    color: #e0e0e0;
}}

/* ---- 浏览按钮 ---- */
QPushButton#browseButton {{
    background-color: #7c3aed;
    border: none;
    border-radius: 4px;
    padding: 6px 14px;
    color: #ffffff;
    font-size: 12px;
    font-weight: bold;
}}
QPushButton#browseButton:hover {{
    background-color: #6d28d9;
}}
QPushButton#browseButton:pressed {{
    background-color: #5b21b6;
}}

/* ---- 单选按钮 ---- */
QRadioButton {{
    color: #e0e0e0;
    font-size: 13px;
    spacing: 8px;
}}
QRadioButton::indicator {{
    width: 16px;
    height: 16px;
    border-radius: 8px;
    border: 2px solid #4a4a5e;
    background-color: #1e1e2e;
}}
QRadioButton::indicator:checked {{
    border-color: #7c3aed;
    background-color: #7c3aed;
}}
QRadioButton::indicator:checked::after {{
    /* inner dot */
}}

/* ---- 复选框 ---- */
QCheckBox {{
    color: #e0e0e0;
    font-size: 13px;
    spacing: 8px;
}}
QCheckBox::indicator {{
    width: 16px;
    height: 16px;
    border-radius: 4px;
    border: 2px solid #4a4a5e;
    background-color: #1e1e2e;
}}
QCheckBox::indicator:checked {{
    border-color: #7c3aed;
    background-color: #7c3aed;
}}

/* ---- 纯文本编辑框 ---- */
QPlainTextEdit {{
    background-color: #1a1a2a;
    border: 1px solid #3a3a50;
    border-radius: 4px;
    color: #e0e0e0;
    font-family: "{_MONO_FONT}", monospace;
    font-size: 12px;
    padding: 6px;
}}

/* ---- 工具按钮（折叠箭头） ---- */
QToolButton {{
    background-color: transparent;
    border: none;
    border-radius: 4px;
    padding: 4px 8px;
    color: #c0c0d0;
    font-size: 13px;
    font-weight: bold;
    text-align: left;
}}
QToolButton:hover {{
    background-color: #363650;
}}

/* ---- 标签 ---- */
QLabel {{
    color: #e0e0e0;
    font-size: 13px;
    background: transparent;
}}
QLabel#subtitleLabel {{
    color: #8888a0;
    font-size: 12px;
}}
QLabel#deviceInfoLabel {{
    color: #8888a0;
    font-size: 11px;
}}
QLabel#statusLabel {{
    color: #8888a0;
    font-size: 12px;
}}
QLabel#previewLabel {{
    background-color: #000000;
    border: 1px solid #3a3a50;
    border-radius: 6px;
}}

/* ---- 状态栏 ---- */
QStatusBar {{
    background-color: #16162a;
    color: #8888a0;
    font-size: 12px;
    border-top: 1px solid #2a2a3c;
}}

/* ---- SpinBox 上下箭头 ---- */
QSpinBox::up-button, QSpinBox::down-button {{
    background-color: #363650;
    border: none;
    width: 18px;
}}
QSpinBox::up-button:hover, QSpinBox::down-button:hover {{
    background-color: #42425a;
}}
QSpinBox::up-arrow {{
    border-left: 4px solid transparent;
    border-right: 4px solid transparent;
    border-bottom: 5px solid #8888a0;
}}
QSpinBox::down-arrow {{
    border-left: 4px solid transparent;
    border-right: 4px solid transparent;
    border-top: 5px solid #8888a0;
}}
"""


# ---------------------------------------------------------------------------
# 可折叠分组面板
# ---------------------------------------------------------------------------
class CollapsibleGroupBox(QWidget):
    """可折叠的分组面板，标题栏带箭头指示。"""

    def __init__(self, title: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._collapsed = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # 标题行
        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        header.setSpacing(6)

        self._arrow_label = QLabel("\u25bc")
        self._arrow_label.setFixedWidth(16)
        self._arrow_label.setStyleSheet("color: #8888a0; font-size: 12px; background: transparent;")

        self._toggle_btn = QToolButton()
        self._toggle_btn.setText(title)
        self._toggle_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self._toggle_btn.setStyleSheet(
            "QToolButton { color: #c0c0d0; font-size: 13px; font-weight: bold; "
            "background: transparent; border: none; padding: 6px 4px; text-align: left; }"
            "QToolButton:hover { background-color: #363650; border-radius: 4px; }"
        )
        self._toggle_btn.clicked.connect(self._toggle)

        header.addWidget(self._arrow_label)
        header.addWidget(self._toggle_btn)
        header.addStretch()

        # 分隔线
        separator = QFrame()
        separator.setFrameShape(QFrame.Shape.HLine)
        separator.setStyleSheet("background-color: #3a3a50; max-height: 1px;")
        separator.setFixedHeight(1)

        # 内容区域
        self._content = QWidget()
        self._content_layout = QVBoxLayout(self._content)
        self._content_layout.setContentsMargins(0, 8, 0, 4)
        self._content_layout.setSpacing(6)

        layout.addLayout(header)
        layout.addWidget(separator)
        layout.addWidget(self._content)

        # 外层容器样式
        self.setStyleSheet(
            "QWidget#contentWrapper { background-color: #2a2a3c; border: 1px solid #3a3a50; "
            "border-radius: 8px; }"
        )
        self.setObjectName("contentWrapper")

    def _toggle(self) -> None:
        self._collapsed = not self._collapsed
        self._content.setVisible(not self._collapsed)
        self._arrow_label.setText("\u25b6" if self._collapsed else "\u25bc")

    def content_layout(self) -> QVBoxLayout:
        return self._content_layout


# ---------------------------------------------------------------------------
# 状态指示灯
# ---------------------------------------------------------------------------
class StatusIndicator(QWidget):
    """带颜色圆点的状态指示器。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        self._dot = QLabel()
        self._dot.setFixedSize(12, 12)
        self._dot.setStyleSheet(
            "background-color: #666680; border-radius: 6px; border: none;"
        )

        self._text = QLabel("就绪")
        self._text.setStyleSheet("color: #8888a0; font-size: 13px; font-weight: bold; background: transparent;")

        layout.addWidget(self._dot)
        layout.addWidget(self._text)
        layout.addStretch()

    def set_status(self, status: str, color: str) -> None:
        self._text.setText(status)
        self._dot.setStyleSheet(
            f"background-color: {color}; border-radius: 6px; border: none;"
        )

    def start_blink(self, color: str = "#22c55e") -> None:
        """开始闪烁（处理中状态）。"""
        self._blink_visible = True
        self._blink_color = color
        self._blink_timer = QTimer(self)
        self._blink_timer.timeout.connect(self._do_blink)
        self._blink_timer.start(500)

    def stop_blink(self) -> None:
        """停止闪烁。"""
        if hasattr(self, "_blink_timer"):
            self._blink_timer.stop()
            self._blink_timer.deleteLater()

    def _do_blink(self) -> None:
        self._blink_visible = not self._blink_visible
        if self._blink_visible:
            self._dot.setStyleSheet(
                f"background-color: {self._blink_color}; border-radius: 6px; border: none;"
            )
        else:
            self._dot.setStyleSheet(
                "background-color: #1e1e2e; border-radius: 6px; border: 2px solid #444460; border: none;"
            )


# ---------------------------------------------------------------------------
# 主窗口
# ---------------------------------------------------------------------------
class DesktopApp(QMainWindow):
    """视频隐私遮盖系统 - PyQt6 桌面应用。"""

    # 用于从工作线程安全更新 UI 的信号
    _sig_log = pyqtSignal(str)
    _sig_preview = pyqtSignal(object, int)
    _sig_done = pyqtSignal(str)
    _sig_error = pyqtSignal(str)
    _sig_frame_stats = pyqtSignal(object)

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("视频隐私遮盖系统 - VSD Desktop")
        self.setGeometry(80, 80, 1400, 880)
        self.setMinimumSize(1200, 760)

        # 工作线程状态
        self._event_queue: queue.Queue[tuple[str, Any]] = queue.Queue()
        self._worker: threading.Thread | None = None
        self._pipeline: VideoPrivacyPipeline | None = None
        self._cancel_event = threading.Event()
        self._preview_pixmap: QPixmap | None = None
        self._capture_device_options: list[tuple[str, str]] = []
        self._device_scan_worker: threading.Thread | None = None
        self._last_preview_frame_index = -1

        # 统计
        self._frame_count = 0
        self._pii_count = 0
        self._tracked_count = 0

        # 构建 UI
        self._build_ui()

        # 连接信号
        self._sig_log.connect(self._on_log_signal)
        self._sig_preview.connect(self._on_preview_signal)
        self._sig_done.connect(self._on_done_signal)
        self._sig_error.connect(self._on_error_signal)
        self._sig_frame_stats.connect(self._on_frame_stats_signal)

        # 事件轮询定时器
        self._poll_timer = QTimer(self)
        self._poll_timer.timeout.connect(self._poll_events)
        self._poll_timer.start(50)

        # 初始扫描设备
        QTimer.singleShot(200, self._scan_devices)

    # -----------------------------------------------------------------------
    # UI 构建
    # -----------------------------------------------------------------------
    def _build_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        main_layout = QHBoxLayout(central)
        main_layout.setContentsMargins(8, 8, 8, 8)
        main_layout.setSpacing(8)

        # ---- 左侧控制面板（固定宽度，可滚动） ----
        left_scroll = QScrollArea()
        left_scroll.setWidgetResizable(True)
        left_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        left_scroll.setFixedWidth(436)
        left_scroll.setStyleSheet("QScrollArea { border: none; background: transparent; }")

        left_container = QWidget()
        left_layout = QVBoxLayout(left_container)
        left_layout.setContentsMargins(8, 8, 8, 8)
        left_layout.setSpacing(8)

        # a) 标题区域
        title_label = QLabel("视频隐私遮盖系统")
        title_label.setStyleSheet(
            "font-size: 20px; font-weight: bold; color: #e0e0e0; background: transparent;"
        )
        left_layout.addWidget(title_label)

        subtitle_label = QLabel("VSD Desktop")
        subtitle_label.setObjectName("subtitleLabel")
        subtitle_label.setStyleSheet(
            "font-size: 13px; color: #7c3aed; font-weight: bold; background: transparent;"
        )
        left_layout.addWidget(subtitle_label)

        # 分隔线
        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet("background-color: #3a3a50; max-height: 1px;")
        sep.setFixedHeight(1)
        left_layout.addWidget(sep)

        # b) 输入源分组
        self._build_input_source_group(left_layout)

        # c) 识别设置分组
        self._build_recognition_group(left_layout)

        # d) 输出设置分组
        self._build_output_group(left_layout)

        # e) 脱敏配置分组
        self._build_privacy_group(left_layout)

        # f) 操作按钮
        self._build_action_buttons(left_layout)

        # g) 运行日志
        self._build_log_area(left_layout)

        left_layout.addStretch()
        left_scroll.setWidget(left_container)
        main_layout.addWidget(left_scroll)

        # ---- 右侧预览区域 ----
        right_container = QWidget()
        right_layout = QVBoxLayout(right_container)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(6)

        # 顶部状态栏
        self._build_status_bar(right_layout)

        # 中间预览区域
        self._build_preview_area(right_layout)

        # 底部信息栏
        self._build_info_bar(right_layout)

        main_layout.addWidget(right_container, stretch=1)

        # 底部状态栏
        self.statusBar().showMessage("就绪")

    def _build_input_source_group(self, parent_layout: QVBoxLayout) -> None:
        group = CollapsibleGroupBox("输入源")
        cl = group.content_layout()

        # 视频文件选择
        file_row = QHBoxLayout()
        file_row.setSpacing(6)
        file_label = QLabel("视频文件:")
        file_label.setFixedWidth(70)
        self.input_edit = QLineEdit()
        self.input_edit.setPlaceholderText("选择视频文件路径，或输入 window:窗口标题?size=1280x720&fps=30")
        browse_input_btn = QPushButton("浏览")
        browse_input_btn.setObjectName("browseButton")
        browse_input_btn.setFixedWidth(60)
        browse_input_btn.clicked.connect(self._choose_input)
        file_row.addWidget(file_label)
        file_row.addWidget(self.input_edit, stretch=1)
        file_row.addWidget(browse_input_btn)
        cl.addLayout(file_row)

        # 实时设备
        device_row = QHBoxLayout()
        device_row.setSpacing(6)
        device_label = QLabel("实时设备:")
        device_label.setFixedWidth(70)
        self.device_combo = QComboBox()
        self.device_combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.device_combo.currentIndexChanged.connect(self._apply_selected_device)
        scan_btn = QPushButton("扫描")
        scan_btn.setObjectName("browseButton")
        scan_btn.setFixedWidth(60)
        scan_btn.clicked.connect(self._scan_devices)
        device_row.addWidget(device_label)
        device_row.addWidget(self.device_combo, stretch=1)
        device_row.addWidget(scan_btn)
        cl.addLayout(device_row)

        # 设备信息
        self.device_info_label = QLabel("")
        self.device_info_label.setObjectName("deviceInfoLabel")
        cl.addWidget(self.device_info_label)

        parent_layout.addWidget(group)

    def _build_recognition_group(self, parent_layout: QVBoxLayout) -> None:
        group = CollapsibleGroupBox("识别设置")
        cl = group.content_layout()

        # 识别模式 - 卡片式单选按钮
        mode_label = QLabel("识别模式:")
        mode_label.setFixedWidth(70)
        mode_row = QHBoxLayout()
        mode_row.setSpacing(8)
        mode_row.addWidget(mode_label)

        self.mode_rules_rb = QRadioButton("Rules (快速规则)")
        self.mode_combined_rb = QRadioButton("Combined (规则+LLM)")
        self.mode_llm_rb = QRadioButton("LLM (语义分析)")
        self.mode_rules_rb.setChecked(True)

        self._mode_button_group = QButtonGroup(self)
        self._mode_button_group.addButton(self.mode_rules_rb, 0)
        self._mode_button_group.addButton(self.mode_combined_rb, 1)
        self._mode_button_group.addButton(self.mode_llm_rb, 2)

        # 样式化为卡片
        card_style = (
            "QRadioButton {{ background-color: #363650; border: 2px solid #4a4a5e; "
            "border-radius: 6px; padding: 8px 16px; font-weight: bold; color: #e0e0e0; }}"
            "QRadioButton:checked {{ border-color: #7c3aed; background-color: #3d2a6e; color: #ffffff; }}"
            "QRadioButton:hover {{ border-color: #7c3aed; }}"
        )
        self.mode_rules_rb.setStyleSheet(card_style)
        self.mode_combined_rb.setStyleSheet(card_style)
        self.mode_llm_rb.setStyleSheet(card_style)
        self.mode_rules_rb.toggled.connect(self._handle_mode_change)
        self.mode_combined_rb.toggled.connect(self._handle_mode_change)
        self.mode_llm_rb.toggled.connect(self._handle_mode_change)

        mode_row.addWidget(self.mode_rules_rb)
        mode_row.addWidget(self.mode_combined_rb)
        mode_row.addWidget(self.mode_llm_rb)
        mode_row.addStretch()
        cl.addLayout(mode_row)

        # LLM 模型
        llm_model_row = QHBoxLayout()
        llm_model_row.setSpacing(6)
        llm_model_label = QLabel("LLM 模型:")
        llm_model_label.setFixedWidth(70)
        self.llm_model_edit = QLineEdit("qwen3:4b")
        self.llm_model_edit.setPlaceholderText("例如 qwen3:4b")
        llm_model_row.addWidget(llm_model_label)
        llm_model_row.addWidget(self.llm_model_edit, stretch=1)
        cl.addLayout(llm_model_row)

        # LLM 地址
        llm_addr_row = QHBoxLayout()
        llm_addr_row.setSpacing(6)
        llm_addr_label = QLabel("LLM 地址:")
        llm_addr_label.setFixedWidth(70)
        self.llm_endpoint_edit = QLineEdit("http://127.0.0.1:11434/api/chat")
        self.llm_endpoint_edit.setPlaceholderText("Ollama API 地址")
        llm_addr_row.addWidget(llm_addr_label)
        llm_addr_row.addWidget(self.llm_endpoint_edit, stretch=1)
        cl.addLayout(llm_addr_row)

        # LLM thinking
        self.llm_think_cb = QCheckBox("LLM 开启 thinking（更慢但更准确）")
        cl.addWidget(self.llm_think_cb)

        parent_layout.addWidget(group)

    def _build_output_group(self, parent_layout: QVBoxLayout) -> None:
        group = CollapsibleGroupBox("输出设置")
        cl = group.content_layout()

        # 输出文件
        output_row = QHBoxLayout()
        output_row.setSpacing(6)
        output_label = QLabel("输出文件:")
        output_label.setFixedWidth(70)
        self.output_edit = QLineEdit()
        self.output_edit.setPlaceholderText("选择输出视频路径...")
        browse_output_btn = QPushButton("浏览")
        browse_output_btn.setObjectName("browseButton")
        browse_output_btn.setFixedWidth(60)
        browse_output_btn.clicked.connect(self._choose_output)
        output_row.addWidget(output_label)
        output_row.addWidget(self.output_edit, stretch=1)
        output_row.addWidget(browse_output_btn)
        cl.addLayout(output_row)

        # 推流地址
        stream_row = QHBoxLayout()
        stream_row.setSpacing(6)
        stream_label = QLabel("推流地址:")
        stream_label.setFixedWidth(70)
        self.stream_url_edit = QLineEdit()
        self.stream_url_edit.setPlaceholderText("rtmp://server/live/stream 或 rtsp://...")
        stream_row.addWidget(stream_label)
        stream_row.addWidget(self.stream_url_edit, stretch=1)
        cl.addLayout(stream_row)

        # 实时预览开关
        self.live_preview_cb = QCheckBox("实时源优先本地预览（输出可选）")
        self.live_preview_cb.setChecked(True)
        cl.addWidget(self.live_preview_cb)
        self.realtime_debug_cb = QCheckBox("实时调试模式（打印 OCR 文本与命中结果）")
        self.realtime_debug_cb.setChecked(False)
        cl.addWidget(self.realtime_debug_cb)

        # 输出延时帧
        delay_row = QHBoxLayout()
        delay_row.setSpacing(6)
        delay_label = QLabel("输出延时帧:")
        delay_label.setFixedWidth(70)
        self.output_delay_spin = QSpinBox()
        self.output_delay_spin.setRange(0, 300)
        self.output_delay_spin.setSingleStep(1)
        self.output_delay_spin.setValue(6)
        self.output_delay_spin.setFixedWidth(100)
        delay_hint = QLabel("（实时流推荐 0-3 帧）")
        delay_hint.setStyleSheet("color: #8888a0; font-size: 11px; background: transparent;")
        delay_row.addWidget(delay_label)
        delay_row.addWidget(self.output_delay_spin)
        delay_row.addWidget(delay_hint)
        delay_row.addStretch()
        cl.addLayout(delay_row)

        parent_layout.addWidget(group)

    def _build_privacy_group(self, parent_layout: QVBoxLayout) -> None:
        group = CollapsibleGroupBox("脱敏配置")
        cl = group.content_layout()

        # 脱敏类别
        entity_label = QLabel("脱敏类别:")
        entity_label.setStyleSheet("font-weight: bold; background: transparent;")
        cl.addWidget(entity_label)

        entity_grid = QHBoxLayout()
        entity_grid.setSpacing(12)
        self.enable_person_cb = QCheckBox("姓名/人名")
        self.enable_person_cb.setChecked(True)
        self.enable_address_cb = QCheckBox("地点信息")
        self.enable_address_cb.setChecked(True)
        self.enable_phone_cb = QCheckBox("手机号")
        self.enable_phone_cb.setChecked(True)
        self.enable_id_cb = QCheckBox("身份证号")
        self.enable_id_cb.setChecked(True)
        entity_grid.addWidget(self.enable_person_cb)
        entity_grid.addWidget(self.enable_address_cb)
        entity_grid.addWidget(self.enable_phone_cb)
        entity_grid.addWidget(self.enable_id_cb)
        entity_grid.addStretch()
        cl.addLayout(entity_grid)
        mask_style_row = QHBoxLayout()
        mask_style_row.setSpacing(6)
        mask_style_label = QLabel("识别区域样式:")
        mask_style_label.setFixedWidth(90)
        self.mask_style_combo = QComboBox()
        _populate_mask_style_combo(self.mask_style_combo, "mosaic")
        mask_style_row.addWidget(mask_style_label)
        mask_style_row.addWidget(self.mask_style_combo, stretch=1)
        cl.addLayout(mask_style_row)

        # 自定义打码词
        custom_label = QLabel("自定义打码词（逗号或换行分隔）:")
        custom_label.setStyleSheet("font-weight: bold; background: transparent; margin-top: 4px;")
        cl.addWidget(custom_label)
        self.custom_terms_edit = QPlainTextEdit()
        self.custom_terms_edit.setPlaceholderText("输入自定义打码词，例如：姓名, 住址, 地址")
        self.custom_terms_edit.setFixedHeight(72)
        cl.addWidget(self.custom_terms_edit)

        forced_label = QLabel("固定打码区域（每行 x1,y1,x2,y2）:")
        forced_label.setStyleSheet("font-weight: bold; background: transparent; margin-top: 4px;")
        cl.addWidget(forced_label)
        self.forced_regions_edit = QPlainTextEdit()
        self.forced_regions_edit.setPlaceholderText("例如：\n10,20,160,80\n220,40,360,120")
        self.forced_regions_edit.setFixedHeight(72)
        cl.addWidget(self.forced_regions_edit)
        forced_style_row = QHBoxLayout()
        forced_style_row.setSpacing(6)
        forced_style_label = QLabel("固定区域样式:")
        forced_style_label.setFixedWidth(90)
        self.forced_mask_style_combo = QComboBox()
        _populate_mask_style_combo(self.forced_mask_style_combo, "solid")
        forced_style_row.addWidget(forced_style_label)
        forced_style_row.addWidget(self.forced_mask_style_combo, stretch=1)
        cl.addLayout(forced_style_row)

        # 基础配置文件
        config_row = QHBoxLayout()
        config_row.setSpacing(6)
        config_label = QLabel("基础配置:")
        config_label.setFixedWidth(70)
        self.config_edit = QLineEdit(str(DEFAULT_CONFIG))
        browse_config_btn = QPushButton("浏览")
        browse_config_btn.setObjectName("browseButton")
        browse_config_btn.setFixedWidth(60)
        browse_config_btn.clicked.connect(self._choose_config)
        config_row.addWidget(config_label)
        config_row.addWidget(self.config_edit, stretch=1)
        config_row.addWidget(browse_config_btn)
        cl.addLayout(config_row)
        self._apply_mask_style_defaults(DEFAULT_CONFIG)

        parent_layout.addWidget(group)

    def _build_action_buttons(self, parent_layout: QVBoxLayout) -> None:
        btn_layout = QHBoxLayout()
        btn_layout.setSpacing(10)

        self.start_button = QPushButton("开始处理")
        self.start_button.setObjectName("startButton")
        self.start_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.start_button.clicked.connect(self._start_processing)

        self.stop_button = QPushButton("停止")
        self.stop_button.setObjectName("stopButton")
        self.stop_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.stop_button.setEnabled(False)
        self.stop_button.clicked.connect(self._stop_processing)

        self.clear_log_button = QPushButton("清空日志")
        self.clear_log_button.setObjectName("clearLogButton")
        self.clear_log_button.setFixedWidth(80)
        self.clear_log_button.clicked.connect(self._clear_logs)

        self.reload_config_button = QPushButton("Reload Config")
        self.reload_config_button.setFixedWidth(110)
        self.reload_config_button.clicked.connect(self._reload_runtime_config)

        btn_layout.addWidget(self.start_button, stretch=1)
        btn_layout.addWidget(self.stop_button, stretch=1)
        btn_layout.addWidget(self.reload_config_button)
        btn_layout.addWidget(self.clear_log_button)

        parent_layout.addLayout(btn_layout)

    def _build_log_area(self, parent_layout: QVBoxLayout) -> None:
        log_label = QLabel("运行日志")
        log_label.setStyleSheet("font-weight: bold; color: #c0c0d0; background: transparent; margin-top: 4px;")
        parent_layout.addWidget(log_label)

        self.log_edit = QPlainTextEdit()
        self.log_edit.setReadOnly(True)
        self.log_edit.setMaximumHeight(200)
        self.log_edit.setMaximumBlockCount(MAX_LOG_BLOCKS)
        self.log_edit.setPlaceholderText("日志将在此处显示...")
        parent_layout.addWidget(self.log_edit)

    def _build_status_bar(self, parent_layout: QVBoxLayout) -> None:
        status_frame = QFrame()
        status_frame.setStyleSheet(
            "QFrame { background-color: #2a2a3c; border: 1px solid #3a3a50; border-radius: 6px; }"
        )
        status_layout = QHBoxLayout(status_frame)
        status_layout.setContentsMargins(12, 8, 12, 8)
        status_layout.setSpacing(16)

        self._status_indicator = StatusIndicator()
        status_layout.addWidget(self._status_indicator)

        self._frame_count_label = QLabel("帧: 0")
        self._frame_count_label.setStyleSheet(
            "color: #8888a0; font-size: 12px; background: transparent; font-family: 'Consolas', 'Menlo', monospace;"
        )
        status_layout.addWidget(self._frame_count_label)

        self._pii_count_label = QLabel("检测: 0")
        self._pii_count_label.setStyleSheet(
            "color: #8888a0; font-size: 12px; background: transparent; font-family: 'Consolas', 'Menlo', monospace;"
        )
        status_layout.addWidget(self._pii_count_label)

        self._tracked_count_label = QLabel("追踪: 0")
        self._tracked_count_label.setStyleSheet(
            "color: #8888a0; font-size: 12px; background: transparent; font-family: 'Consolas', 'Menlo', monospace;"
        )
        status_layout.addWidget(self._tracked_count_label)

        parent_layout.addWidget(status_frame)

    def _build_preview_area(self, parent_layout: QVBoxLayout) -> None:
        self.preview_label = QLabel("预览将在处理开始后显示")
        self.preview_label.setObjectName("previewLabel")
        self.preview_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview_label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.preview_label.setMinimumSize(400, 300)
        self.preview_label.setStyleSheet(
            "QLabel#previewLabel { background-color: #0a0a14; border: 1px solid #3a3a50; "
            "border-radius: 6px; color: #555570; font-size: 14px; }"
        )
        parent_layout.addWidget(self.preview_label, stretch=1)

    def _build_info_bar(self, parent_layout: QVBoxLayout) -> None:
        info_frame = QFrame()
        info_frame.setStyleSheet(
            "QFrame { background-color: #2a2a3c; border: 1px solid #3a3a50; border-radius: 6px; }"
        )
        info_layout = QHBoxLayout(info_frame)
        info_layout.setContentsMargins(12, 6, 12, 6)
        info_layout.setSpacing(20)

        self._info_source_label = QLabel("输入源: -")
        self._info_source_label.setStyleSheet(
            "color: #8888a0; font-size: 11px; background: transparent;"
        )
        self._info_output_label = QLabel("输出: -")
        self._info_output_label.setStyleSheet(
            "color: #8888a0; font-size: 11px; background: transparent;"
        )
        self._info_mode_label = QLabel("模式: rules")
        self._info_mode_label.setStyleSheet(
            "color: #8888a0; font-size: 11px; background: transparent;"
        )

        info_layout.addWidget(self._info_source_label)
        info_layout.addWidget(self._info_output_label)
        info_layout.addWidget(self._info_mode_label)
        info_layout.addStretch()

        parent_layout.addWidget(info_frame)

    # -----------------------------------------------------------------------
    # 文件选择
    # -----------------------------------------------------------------------
    def _choose_input(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "选择输入视频",
            "",
            "视频文件 (*.mp4 *.mov *.avi *.mkv *.flv);;所有文件 (*)",
        )
        if path:
            self.input_edit.setText(path)
            self.device_combo.setCurrentIndex(-1)
            if not self.output_edit.text().strip():
                stem = Path(path).stem
                self.output_edit.setText(str(Path(path).with_name(f"{stem}_masked.mp4")))

    def _choose_output(self) -> None:
        path, _ = QFileDialog.getSaveFileName(
            self,
            "选择输出视频",
            "",
            "MP4 视频 (*.mp4);;所有文件 (*)",
        )
        if path:
            self.output_edit.setText(path)

    def _choose_config(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "选择基础配置",
            str(CONFIG_DIR),
            "JSON 配置 (*.json);;所有文件 (*)",
        )
        if path:
            self.config_edit.setText(path)
            self._apply_mask_style_defaults(path)

    # -----------------------------------------------------------------------
    # 设备扫描
    # -----------------------------------------------------------------------
    def _scan_devices(self) -> None:
        if self._device_scan_worker is not None and self._device_scan_worker.is_alive():
            return

        self._append_log("姝ｅ湪鎵弿瀹炴椂璁惧...")

        def worker() -> None:
            try:
                devices = list_capture_devices(8)
                self._event_queue.put(("devices_scanned", devices))
            except Exception as exc:
                self._event_queue.put(("devices_scan_error", str(exc)))

        self._device_scan_worker = threading.Thread(target=worker, daemon=True)
        self._device_scan_worker.start()
        return

        try:
            devices = list_capture_devices(8)
        except Exception as exc:
            self._append_log(f"扫描实时设备失败: {exc}")
            return

        options: list[tuple[str, str]] = []
        for item in devices:
            if not item.source:
                continue
            size = f"{item.width}x{item.height}" if item.width and item.height else "未知分辨率"
            fps = f"{item.fps:.2f}fps" if item.fps else "未知帧率"
            label = f"{item.name} [{item.source}] {size} {fps}"
            options.append((label, item.source))

        self._capture_device_options = options
        self.device_combo.blockSignals(True)
        self.device_combo.clear()
        for label, _ in options:
            self.device_combo.addItem(label)
        self.device_combo.blockSignals(False)

        if options:
            current_source = self.input_edit.text().strip()
            selected_source = ""
            if _is_live_capture_source(current_source) and any(source == current_source for _, source in options):
                selected_source = current_source
            else:
                selected_source = choose_default_capture_source(devices) or options[0][1]
            selected_index = next(
                (index for index, (_, source) in enumerate(options) if source == selected_source),
                0,
            )
            self.device_combo.setCurrentIndex(selected_index)
            self._apply_selected_device(selected_index)

        self._append_log(f"已扫描到 {len(options)} 个可用实时视频设备")

    def _apply_scanned_devices(self, devices: list[Any]) -> None:
        options: list[tuple[str, str]] = []
        for item in devices:
            if not item.source:
                continue
            size = f"{item.width}x{item.height}" if item.width and item.height else "鏈煡鍒嗚鲸鐜?"
            fps = f"{item.fps:.2f}fps" if item.fps else "鏈煡甯х巼"
            label = f"{item.name} [{item.source}] {size} {fps}"
            options.append((label, item.source))

        self._capture_device_options = options
        self.device_combo.blockSignals(True)
        self.device_combo.clear()
        for label, _ in options:
            self.device_combo.addItem(label)
        self.device_combo.blockSignals(False)

        if options:
            current_source = self.input_edit.text().strip()
            selected_source = ""
            if _is_live_capture_source(current_source) and any(source == current_source for _, source in options):
                selected_source = current_source
            else:
                selected_source = choose_default_capture_source(devices) or options[0][1]
            selected_index = next(
                (index for index, (_, source) in enumerate(options) if source == selected_source),
                0,
            )
            self.device_combo.setCurrentIndex(selected_index)
            self._apply_selected_device(selected_index)

        self._append_log(f"宸叉壂鎻忓埌 {len(options)} 涓彲鐢ㄥ疄鏃惰棰戣澶?")

    def _apply_selected_device(self, index: int) -> None:
        if index < 0 or index >= len(self._capture_device_options):
            return
        label, source = self._capture_device_options[index]
        self.input_edit.setText(source)
        if not self.output_edit.text().strip():
            self.output_edit.setText(str(DEFAULT_LIVE_OUTPUT))
        self._append_log(f"已选择实时源: {source}")

        # 更新设备信息
        try:
            devices = list_capture_devices(8)
            for dev in devices:
                if dev.source == source:
                    size = f"{dev.width}x{dev.height}" if dev.width and dev.height else "未知分辨率"
                    fps = f"{dev.fps:.2f}fps" if dev.fps else "未知帧率"
                    self.device_info_label.setText(f"分辨率: {size}  |  帧率: {fps}")
                    return
        except Exception:
            pass
        self.device_info_label.setText("")

    # -----------------------------------------------------------------------
    # 构建运行时配置（与原版逻辑完全一致）
    # -----------------------------------------------------------------------
    def _build_runtime_config(self) -> PipelineConfig:
        config = load_config(self.config_edit.text())
        config.input.source = self.input_edit.text()
        config.output.target = self.output_edit.text()
        config.output.stream_url = self.stream_url_edit.text().strip()

        if (
            _is_live_capture_source(config.input.source)
            and not config.output.target
            and not config.output.stream_url
            and not self.live_preview_cb.isChecked()
        ):
            config.output.target = str(DEFAULT_LIVE_OUTPUT)
            self.output_edit.setText(config.output.target)
        elif config.output.target:
            config.output.crf = min(config.output.crf, 18)

        config.realtime.output_delay_frames = max(0, int(self.output_delay_spin.value()))
        if _is_live_capture_source(config.input.source) and config.realtime.output_delay_frames == 0:
            config.realtime.output_delay_frames = 6
        config.debug = self.realtime_debug_cb.isChecked()
        if _is_live_capture_source(config.input.source):
            # Keep live OCR responsive, but avoid over-throttling recognition quality.
            is_gpu_device = str(config.ocr.device).strip().lower().startswith("gpu")
            config.ocr.max_side_len = min(config.ocr.max_side_len, 960 if is_gpu_device else 768)
            config.ocr.process_every_n_frames = min(max(2, config.ocr.process_every_n_frames), 4 if is_gpu_device else 6)
            config.ocr.full_frame_interval = min(max(2, config.ocr.full_frame_interval), 3 if is_gpu_device else 4)
            config.ocr.low_res_enhancement_enabled = True
            config.ocr.heavy_retry_enabled = bool(config.ocr.heavy_retry_enabled or is_gpu_device)
            config.ocr.adaptive_interval_factor = min(max(1.0, config.ocr.adaptive_interval_factor), 1.15 if is_gpu_device else 1.25)
            config.realtime.pace_to_input_fps = False
            config.realtime.max_lag_frames = min(max(config.realtime.max_lag_frames, 1.5), 3.0)
            config.realtime.ocr_lag_threshold_frames = min(max(config.realtime.ocr_lag_threshold_frames, 0.8), 2.0)
            config.realtime.max_drop_batch = min(max(config.realtime.max_drop_batch, 3), 6)
            config.tracker.ttl_frames = min(max(config.tracker.ttl_frames, 8), 14)

        # 识别模式
        config.privacy.mode = self._current_mode()
        config.llm.enabled = config.privacy.mode in {"llm", "combined"}
        config.llm.model = self.llm_model_edit.text().strip() or "qwen3:4b"
        config.llm.endpoint = self.llm_endpoint_edit.text().strip() or "http://127.0.0.1:11434/api/chat"
        config.llm.think = self.llm_think_cb.isChecked()

        if config.privacy.mode in {"llm", "combined"}:
            config.llm.allow_promotion_without_rule = False
            config.llm.max_reviews_per_frame = 2

        # 脱敏类别
        enabled_entities: list[str] = []
        if self.enable_person_cb.isChecked():
            enabled_entities.append("PERSON")
        if self.enable_address_cb.isChecked():
            enabled_entities.append("ADDRESS")
        if self.enable_phone_cb.isChecked():
            enabled_entities.append("PHONE_NUMBER")
        if self.enable_id_cb.isChecked():
            enabled_entities.append("ID_CARD")

        custom_mask_terms = self._parse_custom_terms()
        if custom_mask_terms:
            enabled_entities.append("CUSTOM_TEXT")

        config.privacy.enabled_entities = enabled_entities
        config.privacy.custom_mask_terms = custom_mask_terms
        config.mask.replacement_text = ""
        config.mask.replacement_text_entities = []
        config.mask.forced_mask_regions = self._parse_forced_mask_regions()
        selected_mask_style = _current_mask_style(self.mask_style_combo, fallback=config.mask.default_style)
        config.mask.default_style = selected_mask_style
        config.mask.forced_mask_style = _current_mask_style(
            self.forced_mask_style_combo,
            fallback=config.mask.forced_mask_style or selected_mask_style,
        )

        for entity in enabled_entities:
            config.mask.entity_styles[entity] = selected_mask_style

        config.mask.entity_padding.setdefault("PERSON", 12)
        config.mask.entity_min_widths.setdefault("PERSON", 72)
        config.mask.entity_min_heights.setdefault("PERSON", 26)
        config.mask.entity_padding.setdefault("CUSTOM_TEXT", 12)
        config.mask.entity_min_widths.setdefault("CUSTOM_TEXT", 60)
        config.mask.entity_min_heights.setdefault("CUSTOM_TEXT", 24)

        return config

    def _current_mode(self) -> str:
        if self.mode_llm_rb.isChecked():
            return "llm"
        if self.mode_combined_rb.isChecked():
            return "combined"
        return "rules"

    def _parse_custom_terms(self) -> list[str]:
        raw = self.custom_terms_edit.toPlainText().strip()
        if not raw:
            return []
        terms: list[str] = []
        for line in raw.splitlines():
            for chunk in line.replace("\uff0c", ",").split(","):
                term = chunk.strip()
                if term and term not in terms:
                    terms.append(term)
        return terms

    def _parse_forced_mask_regions(self) -> list[list[int]]:
        raw = self.forced_regions_edit.toPlainText().strip()
        if not raw:
            return []
        regions: list[list[int]] = []
        for line in raw.splitlines():
            chunks = [item.strip() for item in line.replace("\uff0c", ",").split(",") if item.strip()]
            if len(chunks) != 4:
                continue
            try:
                region = [int(value) for value in chunks]
            except ValueError:
                continue
            regions.append(region)
        return regions

    def _apply_mask_style_defaults(self, config_path: str | Path) -> None:
        try:
            config = load_config(str(config_path))
        except Exception:
            return
        _set_mask_style_combo(self.mask_style_combo, config.mask.default_style)
        _set_mask_style_combo(self.forced_mask_style_combo, config.mask.forced_mask_style or config.mask.default_style)

    def _handle_mode_change(self, checked: bool) -> None:
        if not checked:
            return
        self._update_info_mode_label()
        pipeline = self._pipeline
        if pipeline is None or self._worker is None or not self._worker.is_alive():
            return
        mode = self._current_mode()
        try:
            pipeline.switch_mode(mode)
        except Exception as exc:
            self._append_log(f"切换模式失败: {exc}")
            return
        self._append_log(f"mode switched to {mode}")

    def _reload_runtime_config(self) -> None:
        config_path = self.config_edit.text().strip()
        if not config_path:
            QMessageBox.warning(self, "缺少配置", "请先选择基础配置文件。")
            return
        pipeline = self._pipeline
        if pipeline is None or self._worker is None or not self._worker.is_alive():
            QMessageBox.information(self, "未运行", "当前没有运行中的任务可热重载。")
            return
        try:
            pipeline.reload_config(config_path)
        except Exception as exc:
            self._append_log(f"重新加载配置失败: {exc}")
            QMessageBox.critical(self, "重新加载配置失败", str(exc))
            return
        self._append_log(f"config reloaded from {config_path}")

    # -----------------------------------------------------------------------
    # 开始 / 停止处理
    # -----------------------------------------------------------------------
    def _start_processing(self) -> None:
        if self._worker is not None and self._worker.is_alive():
            QMessageBox.information(self, "处理中", "当前已有处理任务正在运行。")
            return

        if not self.input_edit.text().strip():
            QMessageBox.warning(self, "缺少输入", "请先选择输入视频。")
            return

        input_source = self.input_edit.text().strip()
        output_target = self.output_edit.text().strip()
        stream_url = self.stream_url_edit.text().strip()
        if not output_target and not stream_url and not self.live_preview_cb.isChecked():
            QMessageBox.warning(
                self, "缺少输出",
                "文件输入请先选择输出视频路径或填写推流地址；实时源可以只做本地预览。",
            )
            return

        if not Path(self.config_edit.text()).exists():
            QMessageBox.warning(self, "缺少配置", "基础配置文件不存在。")
            return

        if not any([
            self.enable_person_cb.isChecked(),
            self.enable_address_cb.isChecked(),
            self.enable_phone_cb.isChecked(),
            self.enable_id_cb.isChecked(),
        ]):
            QMessageBox.warning(self, "缺少类别", "至少选择一种脱敏类别。")
            return

        # 重置统计
        self._frame_count = 0
        self._pii_count = 0
        self._tracked_count = 0
        self._last_preview_frame_index = -1
        self._update_stats_labels()

        self._cancel_event = threading.Event()
        self.start_button.setEnabled(False)
        self.stop_button.setEnabled(True)
        self._status_indicator.set_status("处理中...", "#22c55e")
        self._status_indicator.start_blink("#22c55e")
        self.statusBar().showMessage("处理中...")
        self._append_log("开始处理任务")

        self._worker = threading.Thread(target=self._run_pipeline_worker, daemon=True)
        self._worker.start()

    def _stop_processing(self) -> None:
        if self._worker is None or not self._worker.is_alive():
            return
        self._append_log("收到停止请求，正在结束当前任务...")
        self._cancel_event.set()
        self._status_indicator.set_status("停止中...", "#f59e0b")
        self.statusBar().showMessage("停止中...")

    # -----------------------------------------------------------------------
    # 管线工作线程
    # -----------------------------------------------------------------------
    def _run_pipeline_worker(self) -> None:
        try:
            config = self._build_runtime_config()
            pipeline = VideoPrivacyPipeline(config, config_path=self.config_edit.text().strip() or None)
            self._pipeline = pipeline

            self._sig_log.emit(f"输入: {config.input.source}")
            self._sig_log.emit(f"输出: {config.output.target or '预览模式（不写文件）'}")
            if config.output.stream_url:
                self._sig_log.emit(f"推流: {config.output.stream_url}")
            self._sig_log.emit(f"识别模式: {config.privacy.mode}")

            if config.llm.enabled:
                self._sig_log.emit(f"LLM: {config.llm.model} @ {config.llm.endpoint}")
                self._sig_log.emit(
                    f"LLM 实时优化: think={config.llm.think} "
                    f"max_reviews_per_frame={config.llm.max_reviews_per_frame} "
                    f"allow_promotion_without_rule={config.llm.allow_promotion_without_rule}"
                )

            self._sig_log.emit(f"启用类别: {', '.join(config.privacy.enabled_entities)}")
            if config.privacy.custom_mask_terms:
                self._sig_log.emit(f"自定义打码词: {', '.join(config.privacy.custom_mask_terms)}")
            self._sig_log.emit(f"输出延时帧: {config.realtime.output_delay_frames}")

            if config.debug:
                self._sig_log.emit("实时调试模式已开启：将打印 OCR 文本与敏感命中结果")

            def on_frame(stats: Any) -> None:
                self._event_queue.put(("frame_stats", stats))

            def on_preview(frame: Any, stats: Any) -> None:
                if stats.frame_index - self._last_preview_frame_index < PREVIEW_FRAME_INTERVAL:
                    return
                if self._event_queue.qsize() > MAX_EVENTS_PER_POLL:
                    return
                self._last_preview_frame_index = stats.frame_index
                self._event_queue.put(("preview", (frame, stats.frame_index)))

            def on_log(message: str) -> None:
                self._event_queue.put(("log", message))

            pipeline.run(
                on_frame=on_frame,
                on_preview=on_preview,
                on_log=on_log,
                cancel_event=self._cancel_event,
            )

            status = "已停止" if self._cancel_event.is_set() else "处理完成"
            self._event_queue.put(("done", status))
        except Exception as exc:
            self._event_queue.put(("error", str(exc)))
        finally:
            self._pipeline = None

    # -----------------------------------------------------------------------
    # 事件轮询（主线程安全更新 UI）
    # -----------------------------------------------------------------------
    def _poll_events(self) -> None:
        processed = 0
        latest_preview: tuple[Any, int] | None = None
        try:
            while processed < MAX_EVENTS_PER_POLL:
                kind, payload = self._event_queue.get_nowait()
                processed += 1
                if kind == "log":
                    self._sig_log.emit(str(payload))
                elif kind == "preview":
                    latest_preview = payload
                elif kind == "done":
                    self._sig_done.emit(str(payload))
                elif kind == "error":
                    self._sig_error.emit(str(payload))
                elif kind == "frame_stats":
                    self._sig_frame_stats.emit(payload)
                elif kind == "devices_scanned":
                    self._device_scan_worker = None
                    self._apply_scanned_devices(payload)
                elif kind == "devices_scan_error":
                    self._device_scan_worker = None
                    self._append_log(f"鎵弿瀹炴椂璁惧澶辫触: {payload}")
        except queue.Empty:
            pass
        if latest_preview is not None:
            frame, frame_index = latest_preview
            self._sig_preview.emit(frame, frame_index)

    # -----------------------------------------------------------------------
    # 信号槽处理
    # -----------------------------------------------------------------------
    def _on_log_signal(self, message: str) -> None:
        self._append_log(message)

    def _on_preview_signal(self, frame: Any, frame_index: int) -> None:
        self._update_preview(frame, frame_index)

    def _on_done_signal(self, status: str) -> None:
        self._status_indicator.stop_blink()
        self._pipeline = None
        if "完成" in status:
            self._status_indicator.set_status("处理完成", "#3b82f6")
        else:
            self._status_indicator.set_status(status, "#f59e0b")
        self.start_button.setEnabled(True)
        self.stop_button.setEnabled(False)
        self._append_log(status)
        self.statusBar().showMessage(status)

    def _on_error_signal(self, error_msg: str) -> None:
        self._status_indicator.stop_blink()
        self._pipeline = None
        self._status_indicator.set_status("处理失败", "#ef4444")
        self.start_button.setEnabled(True)
        self.stop_button.setEnabled(False)
        self._append_log(f"错误: {error_msg}")
        self.statusBar().showMessage("处理失败")
        QMessageBox.critical(self, "处理失败", error_msg)

    def _on_frame_stats_signal(self, stats: Any) -> None:
        self._frame_count = stats.frame_index
        self._pii_count = stats.pii_detection_count
        self._tracked_count = stats.tracked_detection_count
        self._update_stats_labels()

        if stats.frame_index % 30 == 0:
            self._append_log(
                f"frame={stats.frame_index} pii={stats.pii_detection_count} "
                f"tracked={stats.tracked_detection_count} "
                f"lag_ms={stats.lag_ms:.1f} mode={stats.ocr_mode}"
            )

    def _update_stats_labels(self) -> None:
        self._frame_count_label.setText(f"帧: {self._frame_count}")
        self._pii_count_label.setText(f"检测: {self._pii_count}")
        self._tracked_count_label.setText(f"追踪: {self._tracked_count}")

    # -----------------------------------------------------------------------
    # 预览帧更新
    # -----------------------------------------------------------------------
    def _update_preview(self, frame: Any, frame_index: int) -> None:
        import cv2

        # BGR -> RGB
        preview = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        height, width = preview.shape[:2]

        # 自适应缩放到预览区域大小（保持宽高比）
        label_size = self.preview_label.size()
        max_width = max(1, label_size.width() - 4)
        max_height = max(1, label_size.height() - 4)

        scale = min(max_width / max(1, width), max_height / max(1, height))
        scale = min(scale, 2.0)

        if abs(scale - 1.0) > 0.02:
            interpolation = cv2.INTER_LANCZOS4 if scale > 1.0 else cv2.INTER_AREA
            new_w = int(width * scale)
            new_h = int(height * scale)
            if new_w > 0 and new_h > 0:
                preview = cv2.resize(preview, (new_w, new_h), interpolation=interpolation)

        h, w, ch = preview.shape
        bytes_per_line = ch * w
        if _QT_VERSION == 6:
            q_image = QImage(preview.data, w, h, bytes_per_line, QImage.Format.Format_RGB888)
        else:
            q_image = QImage(preview.data, w, h, bytes_per_line, QImage.Format_RGB888)

        pixmap = QPixmap.fromImage(q_image)
        self._preview_pixmap = pixmap  # 防止被 GC 回收
        self.preview_label.setPixmap(pixmap)
        self.preview_label.setText("")
        self._status_indicator.set_status(f"处理中... 帧 {frame_index}", "#22c55e")

        # 更新底部信息栏
        self._info_source_label.setText(f"输入源: {self.input_edit.text().strip()}")
        output_text = self.output_edit.text().strip() or "预览模式"
        stream_text = self.stream_url_edit.text().strip()
        if stream_text:
            output_text += f" + 推流"
        self._info_output_label.setText(f"输出: {output_text}")
        self._update_info_mode_label()

    # -----------------------------------------------------------------------
    # 日志
    # -----------------------------------------------------------------------
    def _append_log(self, message: str) -> None:
        timestamp = datetime.now().strftime("%H:%M:%S")
        self.log_edit.appendPlainText(f"[{timestamp}] {message}")
        # 自动滚动到底部
        scrollbar = self.log_edit.verticalScrollBar()
        scrollbar.setValue(scrollbar.maximum())

    def _clear_logs(self) -> None:
        self.log_edit.clear()

    def _update_info_mode_label(self) -> None:
        if hasattr(self, "_info_mode_label"):
            self._info_mode_label.setText(f"模式: {self._current_mode()}")


# ---------------------------------------------------------------------------
# 模块级入口
# ---------------------------------------------------------------------------
def run_desktop_app(smoke_ocr: bool = False) -> None:
    """启动桌面应用。

    Args:
        smoke_ocr: If True, run a non-interactive OCR smoke test and exit.
    """
    app = QApplication.instance()
    if app is None:
        app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setStyleSheet(DARK_QSS)

    if smoke_ocr:
        _run_smoke_ocr_test(app)
    else:
        window = DesktopApp()
        window.show()
        sys.exit(app.exec())


def _is_live_capture_source(source: str) -> bool:
    """判断输入源是否为实时采集源。"""
    normalized = source.strip().lower()
    return normalized.startswith(("avfoundation:", "camera:", "dshow:", "window:", "screen:", "gdigrab:"))


def _run_smoke_ocr_test(app: QApplication) -> None:
    """Run a non-interactive OCR smoke test from inside the packaged bundle.

    This validates that the PyInstaller bundle can load OCR engines and models correctly.
    Exits with code 0 on success, 1 on failure.
    """
    try:
        from .config import load_config
        from .ocr_engine import PaddleOcrEngine

        config_path = _resolve_resource_file("config", "open_source_pipeline.json")

        if not config_path.exists():
            print(f"[SMOKE FAIL] Config not found: {config_path}", file=sys.stderr)
            sys.exit(1)

        config = load_config(str(config_path))
        engine = PaddleOcrEngine(config.ocr)
        engine.prepare()

        print(f"[SMOKE OK] backend={config.ocr.backend} device={engine.resolved_device}")
        sys.exit(0)
    except Exception as exc:
        print(f"[SMOKE FAIL] {exc}", file=sys.stderr)
        import traceback
        traceback.print_exc()
        sys.exit(1)
