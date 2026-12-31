# VideoStream · 视频隐私遮盖

用 OCR 找到视频中的姓名、电话号码、证件号、地址和自定义编号，再对对应区域做遮盖。可用于整理录屏、检查演示素材，或在本地预览采集卡画面。项目包含 Python 命令行、Qt 桌面端和 C++ 接入示例。

**VideoStream** finds and masks sensitive text in video files and live feeds. The default profile uses local OCR and rules. It ships with a silent synthetic test clip and does not need an API key.

## 跑通第一个样例

使用 Python 3.11 或 3.12。建议先安装支持 libx264 的 FFmpeg。首次执行 PaddleOCR 时可能需要联网下载模型。

```bash
git clone https://github.com/CumquatLin/videostream-oss.git
cd videostream-oss
python -m venv .venv
```

在 macOS 或 Linux 上执行 `source .venv/bin/activate`。在 Windows PowerShell 中执行 `.\.venv\Scripts\Activate.ps1`。如果系统只提供 `python3`，创建虚拟环境时请用 `python3`。

```bash
python -m pip install -r requirements-paddle-cpu.txt -r requirements-oss.txt
python scripts/run_oss_pipeline.py --input samples/input.mp4 --output output/masked.mp4 --no-preview --verbose
```

打开 `output/masked.mp4`，检查白色卡片上的虚构编号 `VSD123456` 是否被遮住。原视频为 640 × 360、25 fps、共 50 帧。可以用 `python scripts/make_sample.py` 重新生成样片。

要指定额外的遮盖词，可以加上 `--custom-mask-terms "内部编号,预览版"`。运行 `python scripts/run_oss_pipeline.py --help` 可查看全部参数。

## 选择入口

| 使用场景 | 入口 | 说明 |
| --- | --- | --- |
| 处理本地文件 | [命令行](scripts/run_oss_pipeline.py) | 默认使用 [本地配置](config/open_source_pipeline.json)，等待被采样帧的识别结果后再输出 |
| 预览屏幕或摄像头 | [桌面端](scripts/run_desktop_app.py) | 运行 `python scripts/run_desktop_app.py --source`，按需扫描设备 |
| 调整检测与遮盖 | [使用指南](docs/usage.md) | 设置采样间隔、固定区域、关键词、推流与可选的模型复核 |
| 集成 C++ | [C 接口](include/vsd_api.h) · [示例](samples/demo_console/main.cpp) | 默认使用模拟处理器验证回调。实际识别请先使用 Python 入口 |

## 数据处理边界

- 默认通过本地 PaddleOCR 和规则处理视频。开启大模型复核后，候选文本与上下文会发送到配置的服务。仓库内的复核示例指向本机 Ollama。
- 默认每 4 帧识别一次，间隔帧使用跟踪结果。快速切换、短暂出现的文字或 OCR 漏识别都可能造成漏遮。已知敏感区域可设置固定遮盖，导出后仍需人工检查。
- 只处理视频画面中的文字。输出为无声视频。人脸、声音和其他非文字信息不在本项目的识别范围内。
- 请仅处理有权使用的素材。不要在公开问题、配置文件或日志中提供真实身份信息、视频流密钥或私有视频。

## 测试与构建

```bash
python -m unittest discover -s tests -v
python scripts/run_desktop_app.py --source --smoke-ocr
cmake -S . -B build
cmake --build build --config Release
```

单元测试使用合成画面和模拟设备。第二条命令会实际初始化 OCR 模型。C++ 构建需要 CMake 3.16 及以上和 C++17 编译器。更多选项见[构建与验证](docs/usage.md#构建与验证)。

## 许可证

本项目的源代码采用 [MIT 许可证](LICENSE)。第三方运行库、模型权重和编解码器分别适用各自的许可条款。本仓库不分发模型权重或打包后的二进制程序。
