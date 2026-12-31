# Changelog

## v0.1.0 — 2026-12-31

First public release of VideoStream.

### Included

- Local text masking with PaddleOCR, configurable rules, temporal tracking and fixed regions.
- A Python CLI, Qt desktop app and C++17 integration example with a C API.
- A silent synthetic input and a frame-by-frame verification script for the exported result.
- English and Chinese guides, an issue template, and CI for Python 3.11, Python 3.12 and native callbacks.

### Export safeguards

- The first frame and offline sampled frames wait for their OCR results.
- Local paths pointing to the input, including hard links, are rejected as output destinations.
- FFmpeg pipes are closed after use. A failed finalization reports an error.

### Limitations

- Fast changes and OCR errors can cause missed or extra masks. Inspect the exported file before sharing it. Audio is omitted.
- The default C++ build uses simulated processors. The model-backed Python path and the C++ callback example have separate tests.
- This source release does not include installers, OCR model weights or a guarantee of real-time performance.
