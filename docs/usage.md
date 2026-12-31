# 使用指南

## 本地处理

从仓库根目录运行命令。安装步骤见 [中文说明](../README.zh-CN.md)。先用合成样片验证，再换成有权处理的输入。

```bash
python scripts/run_oss_pipeline.py --config config/open_source_pipeline.json --input samples/input.mp4 --output output/example.mp4 --no-preview
```

想自定义参数时，将配置复制为 `config/demo.local.json`，改好后使用 `--config config/demo.local.json` 指定它。Git 会忽略以 `.local.json` 结尾的本地配置。不要把凭据写进受版本控制的文件。

| 配置字段 | 用途 |
| --- | --- |
| `ocr.process_every_n_frames` | 设为 1 可让离线模式每帧识别，处理会变慢 |
| `ocr.full_frame_interval` | 设为 1 时每轮识别都检查全画面 |
| `realtime.enabled` | 关闭时等待采样帧的 OCR 结果。实时模式可能丢帧或沿用较早的跟踪框 |
| `privacy.custom_mask_terms` | 追加需要遮盖的文本列表 |
| `mask.entity_styles` | 按类型设置 `solid`、`mosaic` 或 `blur`。建议用实心块覆盖敏感文字 |
| `mask.forced_mask_regions` | 始终覆盖的矩形数组，坐标依次是左、上、右、下，单位为输入画面的像素 |
| `output.target` | 本地文件或 RTMP、RTSP 输出地址。用新文件名，已有文件可能被覆盖 |

要验证固定区域，可把样片的 `mask.forced_mask_regions` 改为 `[[80, 140, 490, 230]]`，并把 `mask.forced_mask_style` 设为 `solid`。换分辨率后需要重新量取坐标。

## 实时预览与推流

摄像头或采集卡需要系统授权。下面的命令仅预览，按 Q 或 Esc 退出。

```bash
python scripts/run_oss_pipeline.py --input camera:0 --preview-only
```

Windows 可用 `dshow:0` 或 `window:标题`，macOS 可用 `avfoundation:0`。设备编号取决于系统。用 `python scripts/list_capture_devices.py` 枚举时，系统可能会打开设备进行探测。命令行传入本地采集源或网络流会开启实时处理。

以下示例要求本机有接收推流的服务。测试时只用合成样片。

```bash
python scripts/run_oss_pipeline.py --input samples/input.mp4 --output rtmp://127.0.0.1/live/demo --no-preview
```

实时处理不会等待每一帧都完成 OCR。先检查延时、漏遮与掉帧，再决定是否适合具体场景。第三方库和终端历史可能记录文件路径或流地址，请勿把带密钥的地址放在命令行或共享日志中。

## 识别后端

默认配置采用 PaddleOCR 3 的移动端模型。可通过 `python scripts/check_oss_env.py` 检查模块与 FFmpeg。其他配置为可选示例，运行前先检查输入、输出与设备字段。

- 使用 CnOCR 前安装 `requirements-cnocr.txt`，并选择 `config/location_video_cnocr.json`。首次使用需要下载模型。
- 默认分类模式为 `rules`。本地运行 Ollama 并准备好模型后，可以尝试 `--mode combined --llm-model qwen3:4b`。复核时会发送候选文本和附近的 OCR 文本。
- 使用自建服务时，接口应兼容 Ollama 的聊天请求和响应格式。按需传入 `--llm-endpoint`，需要凭据时可用 `--cloud-api-key-env VSD_LLM_KEY` 从环境变量读取。只连接有权接收这些内容的服务。

## 构建与验证

```bash
python -m unittest discover -s tests -v
cmake -S . -B build
cmake --build build --config Release
```

在 macOS 或 Linux 上运行 `./build/vsd_demo_console`。Windows 多配置构建一般运行 `.\build\Release\vsd_demo_console.exe`。设置环境变量 `VSD_RUN_QT_WIDGET_TESTS=1` 可启用可选的 Qt 窗口测试，无显示器时可同时设置 `QT_QPA_PLATFORM=offscreen`。

C++ 控制台默认读取 [config/default.json](../config/default.json) 并运行模拟处理器。输出帧数只说明接口与回调可运行。可以在配置 CMake 时启用以下选项。

- `-DVSD_ENABLE_FFMPEG=ON` 需要 pkg-config 以及 libavformat、libavcodec、libswscale 和 libavutil 开发包。
- `-DVSD_ENABLE_PYTHON_BRIDGE=ON` 需要安装 pybind11，使用 `python -m pybind11 --cmakedir` 获取 `pybind11_DIR`。实际运行还需设置 `processing.enable_python_bridge`、Python 模块路径和 OCR 环境。

Windows 打包脚本位于 [build_windows.bat](../build_windows.bat)。仅在干净的工作目录里构建，打包前检查公开配置、依赖和分发许可。模型缓存与个人配置不随示例发布。
