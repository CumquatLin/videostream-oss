# VideoStream

[简体中文](README.zh-CN.md) · [Release notes](CHANGELOG.md) · [Contributing](CONTRIBUTING.md) · [MIT](LICENSE) · [![CI](https://github.com/CumquatLin/videostream-oss/actions/workflows/ci.yml/badge.svg)](https://github.com/CumquatLin/videostream-oss/actions/workflows/ci.yml)

VideoStream masks sensitive text in screen recordings and live video. It runs PaddleOCR locally, applies rules for Chinese names, addresses, phone numbers, ID numbers and custom identifiers, and tracks the regions between OCR passes. The default configuration needs no API key.

## See the result

| Synthetic input | Local OCR and solid masking |
| --- | --- |
| ![A test card displaying the fictional identifier VSD123456 and a progress bar](docs/media/before.png) | ![A black rectangle covers the identifier and the nearby heading. The progress bar remains visible.](docs/media/after.png) |

Both frames are from 1.12 seconds into the same [two-second clip](samples/input.mp4). The mask also covers the nearby heading because the pipeline groups text and adds padding. The progress bar stays visible. [Download the masked example](https://github.com/CumquatLin/videostream-oss/releases/download/v0.1.0/videostream-v0.1.0-masked.mp4).

## Run the sample

Use Python 3.11 or 3.12. Install an FFmpeg build with libx264, or use the bundled executable provided by `imageio-ffmpeg` if your system has no FFmpeg on the search path. The first OCR run may download model weights.

```bash
git clone https://github.com/CumquatLin/videostream-oss.git
cd videostream-oss
python -m venv .venv
```

Activate the environment with `source .venv/bin/activate` on macOS or Linux, or `.\.venv\Scripts\Activate.ps1` in Windows PowerShell. Use `python3` to create the environment if needed.

```bash
python -m pip install -r requirements-paddle-cpu.txt -r requirements-oss.txt
python scripts/run_oss_pipeline.py --input samples/input.mp4 --output output/masked.mp4 --no-preview
python scripts/verify_sample.py output/masked.mp4
```

The verifier checks all 50 frames at 640 × 360 and 25 fps. It rejects a visible ID, a missing frame, or a damaged background or progress bar. It is specific to this synthetic fixture. Inspect your own footage before sharing it.

## Choose a workflow

| Task | How to start |
| --- | --- |
| Export a file | Run the [CLI](scripts/run_oss_pipeline.py) with `--input` and a fresh `--output` path. Existing outputs may be replaced. |
| Hide additional words | Add `--custom-mask-terms "Project Alpha,Internal"`. Keep confidential terms in a local profile out of shell history. |
| Use the desktop app | Run `python scripts/run_desktop_app.py --source`. The Qt interface currently uses Chinese labels. |
| Preview a camera | Run `python scripts/run_oss_pipeline.py --input camera:0 --preview-only`. Press Q or Esc to exit. |
| Embed the library | Start with the [C API](include/vsd_api.h) and [C++ example](samples/demo_console/main.cpp). The default C++ demo uses simulated processors. |

Copy [the default profile](config/open_source_pipeline.json) to `config/demo.local.json` and pass `--config config/demo.local.json` to try changes. Git ignores local profiles.

- **Short-lived content** — File exports wait for OCR on sampled frames. The default stride is four frames. Set `ocr.process_every_n_frames` and `ocr.full_frame_interval` to 1 for a full pass on every frame in offline mode.
- **Fixed areas** — Use `mask.forced_mask_regions` with pixel coordinates in left, top, right, bottom order. For the sample ID, use `[[80, 140, 490, 230]]` and set `mask.forced_mask_style` to `solid`.
- **Live feeds** — The pipeline can drop frames or reuse a previous mask to limit latency. Check latency and coverage with synthetic data before using a camera, RTSP input or RTMP output.

## Privacy and limits

Exports are silent. The tool detects text and does not provide face or voice anonymization. OCR can miss small, blurred or rapidly changing text. Solid fills provide the most predictable coverage for known regions.

Local rules are the default. Optional LLM review sends candidate text and nearby OCR context to the configured endpoint. Only enable it for a service allowed to receive that content. Keep real recordings, tokens, stream URLs and OCR logs out of issues and pull requests.

## Development

For tests without model downloads, install `requirements-test.txt` in a **separate** virtual environment. It uses headless OpenCV. See [CONTRIBUTING.md](CONTRIBUTING.md) for the CI matrix, local test commands and guidance on sharing reproducible examples.

The first public snapshot was published on December 31, 2026. The 16 commits labeled `[pre-public import]` preserve development work from April 11–19, 2026 (UTC+8). Personal metadata, private documents, and original media were removed. Historical packaging workflows are inactive. Use the current branch or a published release to build.

## License

The source code is available under the [MIT License](LICENSE). Third-party libraries, model weights and codecs have their own terms. This release includes source code and synthetic samples. It does not include model weights or application binaries.
