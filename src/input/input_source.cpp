#include "input/input_source.h"

#include <algorithm>
#include <memory>
#include <string>

#include "input/file_decoder.h"
#include "input/rtsp_decoder.h"

namespace vsd::input {

namespace {

class StubInputSourceBase : public InputSource {
public:
    StubInputSourceBase(InputType input_type, std::string target)
        : input_type_(input_type),
          target_(std::move(target)),
          opened_(false),
          frame_index_(0) {}

    bool Open(std::string* out_error) override {
        opened_ = true;
        if (out_error != nullptr) {
            out_error->clear();
        }
        return true;
    }

    void Close() override {
        opened_ = false;
    }

    const char* name() const override {
        return InputTypeToString(input_type_);
    }

    std::string Describe() const override {
        return std::string(name()) + " stub source (" + target_ + ")";
    }

    bool ReadFrame(const EngineConfig& config, FrameData* out_frame) override {
        if (!opened_ || out_frame == nullptr) {
            return false;
        }

        out_frame->frame_index = frame_index_;
        out_frame->width = config.pipeline.width;
        out_frame->height = config.pipeline.height;
        out_frame->stride = config.pipeline.width * 3;
        out_frame->pts = static_cast<long long>(frame_index_) * config.pipeline.frame_interval_ms;
        out_frame->duration_ms = config.pipeline.frame_interval_ms;
        out_frame->pixels.resize(static_cast<std::size_t>(out_frame->stride) * static_cast<std::size_t>(out_frame->height));

        for (int y = 0; y < out_frame->height; ++y) {
            for (int x = 0; x < out_frame->width; ++x) {
                const std::size_t offset =
                    static_cast<std::size_t>(y) * static_cast<std::size_t>(out_frame->stride) + static_cast<std::size_t>(x) * 3U;
                const int moving_band = (x + frame_index_ * 8) % 255;
                const int vertical_band = (y * 255) / std::max(out_frame->height, 1);
                out_frame->pixels[offset] = static_cast<unsigned char>(moving_band);
                out_frame->pixels[offset + 1] = static_cast<unsigned char>(vertical_band);
                out_frame->pixels[offset + 2] = static_cast<unsigned char>((frame_index_ * 17) % 255);
            }
        }

        ++frame_index_;
        return true;
    }

private:
    InputType input_type_;
    std::string target_;
    bool opened_;
    int frame_index_;
};

class FileInputSource final : public InputSource {
public:
    explicit FileInputSource(const EngineConfig& config)
        : path_(config.input.url.empty() ? "local file path not set" : config.input.url),
          decoder_(CreateFileDecoder(path_)),
          opened_(false),
          frame_index_(0) {}

    bool Open(std::string* out_error) override {
        if (decoder_ == nullptr) {
            if (out_error != nullptr) {
                *out_error = "file decoder is null";
            }
            return false;
        }

        opened_ = decoder_->Open(out_error);
        frame_index_ = 0;
        return opened_;
    }

    void Close() override {
        opened_ = false;
        if (decoder_ != nullptr) {
            decoder_->Close();
        }
    }

    const char* name() const override {
        return InputTypeToString(InputType::kFile);
    }

    std::string Describe() const override {
        if (decoder_ == nullptr) {
            return "file source (decoder unavailable)";
        }
        return std::string("file source via ") + decoder_->Describe();
    }

    bool ReadFrame(const EngineConfig& config, FrameData* out_frame) override {
        if (!opened_ || decoder_ == nullptr || out_frame == nullptr) {
            return false;
        }

        const bool ok = decoder_->ReadFrame(config, frame_index_, out_frame);
        if (ok) {
            ++frame_index_;
        }
        return ok;
    }

private:
    std::string path_;
    std::unique_ptr<FileDecoder> decoder_;
    bool opened_;
    int frame_index_;
};

class RtspInputSource final : public InputSource {
public:
    explicit RtspInputSource(const EngineConfig& config)
        : input_config_(config.input),
          decoder_(CreateRtspDecoder(config.input)),
          opened_(false),
          frame_index_(0) {}

    bool Open(std::string* out_error) override {
        if (decoder_ == nullptr) {
            if (out_error != nullptr) {
                *out_error = "rtsp decoder is null";
            }
            return false;
        }

        opened_ = decoder_->Open(out_error);
        frame_index_ = 0;
        return opened_;
    }

    void Close() override {
        opened_ = false;
        if (decoder_ != nullptr) {
            decoder_->Close();
        }
    }

    const char* name() const override {
        return InputTypeToString(InputType::kRtsp);
    }

    std::string Describe() const override {
        if (decoder_ == nullptr) {
            return "rtsp source (decoder unavailable)";
        }
        return std::string("rtsp source via ") + decoder_->Describe();
    }

    bool ReadFrame(const EngineConfig& config, FrameData* out_frame) override {
        if (!opened_ || decoder_ == nullptr || out_frame == nullptr) {
            return false;
        }

        const bool ok = decoder_->ReadFrame(config, frame_index_, out_frame);
        if (ok) {
            ++frame_index_;
        }
        return ok;
    }

private:
    InputConfig input_config_;
    std::unique_ptr<RtspDecoder> decoder_;
    bool opened_;
    int frame_index_;
};

class CaptureInputSource final : public StubInputSourceBase {
public:
    explicit CaptureInputSource(const EngineConfig& config)
        : StubInputSourceBase(InputType::kCapture, config.input.url.empty() ? "capture device id not set" : config.input.url) {}
};

}  // namespace

std::shared_ptr<InputSource> CreateInputSource(const EngineConfig& config) {
    switch (config.input.type) {
        case InputType::kCapture:
            return std::make_shared<CaptureInputSource>(config);
        case InputType::kRtsp:
            return std::make_shared<RtspInputSource>(config);
        case InputType::kFile:
            return std::make_shared<FileInputSource>(config);
    }

    return nullptr;
}

}  // namespace vsd::input
