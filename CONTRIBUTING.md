# Contributing to VideoStream

A useful report starts with a short, reproducible example. Report a missed mask, an extra mask or an export issue using [the issue form](https://github.com/CumquatLin/videostream-oss/issues/new/choose). English and Chinese reports are welcome.

## Reproduce a problem safely

1. Try the bundled `samples/input.mp4` or generate a new clip with fictional text. Describe a failure by frame index, expected region and observed result.
2. Include your OS, Python version, OCR backend, relevant settings and the smallest command that reproduces it. State whether the input is a file, camera or stream.
3. Remove names, account details, device identifiers, access tokens and stream URLs. Do not attach private footage, raw OCR logs or complete local profiles. Check screenshots for background content.

## Run the model-free tests

Use a separate virtual environment for the headless OpenCV dependency. From the repository root, with Python 3.11 or 3.12 active, run these commands.

```bash
python -m pip install -r requirements-test.txt
python -m unittest discover -s tests -v
```

The optional Qt widget test runs when `VSD_RUN_QT_WIDGET_TESTS=1`. Set `QT_QPA_PLATFORM=offscreen` on headless hosts. CI runs both Python versions on Linux and builds the native demo on Linux and Windows. The video round trip uses simulated OCR detections and a real encoder. It checks all 50 frames without downloading OCR weights or opening the camera.

For the native smoke test, use CMake 3.16 or newer and a C++17 compiler.

```bash
cmake -S . -B build -DBUILD_TESTING=ON
cmake --build build --config Release
cd build
ctest -C Release --output-on-failure
```

The default C++ processors simulate the pipeline. This test checks that the console receives frames. To exercise real OCR, switch back to the full environment from the [quickstart](README.md#run-the-sample) and run the CLI followed by `scripts/verify_sample.py`.

## Submit a change

Keep the patch focused. Include a regression test, the commands you ran and any untested hardware or operating systems. When changing masking behavior, show both the region to hide and a nearby region to preserve. Only include examples you can publish.
