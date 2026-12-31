#include "input/input_source.h"

#include <algorithm>
#include <cmath>
#include <memory>
#include <sstream>
#include <string>

#include "input/file_decoder.h"
#include "input/rtsp_decoder.h"

#if defined(VSD_ENABLE_FFMPEG)
extern "C" {
#include <libavcodec/avcodec.h>
#include <libavformat/avformat.h>
#include <libswscale/swscale.h>
#include <libavutil/error.h>
}
#endif

namespace vsd::input {

namespace {

#if defined(VSD_ENABLE_FFMPEG)
std::string AvErrorToString(int error_code) {
    char buffer[AV_ERROR_MAX_STRING_SIZE] = {};
    av_strerror(error_code, buffer, sizeof(buffer));
    return std::string(buffer);
}

int ResolveDurationMs(const AVStream* stream, const AVFrame* frame, int fallback_ms) {
    if (frame != nullptr && frame->duration > 0) {
        const int duration_ms = static_cast<int>(av_rescale_q(frame->duration, stream->time_base, AVRational{1, 1000}));
        if (duration_ms > 0) {
            return duration_ms;
        }
    }

    const AVRational rate = stream->avg_frame_rate.num > 0 ? stream->avg_frame_rate : stream->r_frame_rate;
    if (rate.num > 0 && rate.den > 0) {
        const double fps = av_q2d(rate);
        if (fps > 0.0) {
            return std::max(1, static_cast<int>(1000.0 / fps + 0.5));
        }
    }

    return fallback_ms;
}

const char* ResolveCaptureInputFormat() {
#if defined(_WIN32)
    return "dshow";
#elif defined(__APPLE__)
    return "avfoundation";
#else
    return nullptr;
#endif
}

std::string BuildCaptureDeviceUrl(const std::string& raw_device) {
#if defined(_WIN32)
    if (raw_device.rfind("video=", 0) == 0) {
        return raw_device;
    }
    return "video=" + raw_device;
#elif defined(__APPLE__)
    if (raw_device.empty()) {
        return "0:none";
    }
    if (raw_device.find(':') != std::string::npos) {
        return raw_device;
    }
    return raw_device + ":none";
#else
    return raw_device;
#endif
}
#endif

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

#if defined(VSD_ENABLE_FFMPEG)
class CaptureInputSource final : public InputSource {
public:
    explicit CaptureInputSource(const EngineConfig& config)
        : device_name_(config.input.url.empty() ? "capture device id not set" : config.input.url),
          device_url_(BuildCaptureDeviceUrl(device_name_)),
          format_context_(nullptr),
          codec_context_(nullptr),
          sws_context_(nullptr),
          packet_(nullptr),
          frame_(nullptr),
          stream_index_(-1),
          fallback_frame_interval_ms_(config.pipeline.frame_interval_ms),
          desired_width_(config.pipeline.width),
          desired_height_(config.pipeline.height),
          frame_index_(0) {}

    ~CaptureInputSource() override {
        Close();
    }

    bool Open(std::string* out_error) override {
        Close();

        const char* format_name = ResolveCaptureInputFormat();
        if (format_name == nullptr) {
            if (out_error != nullptr) {
                *out_error = "capture input is not supported on this platform";
            }
            return false;
        }

        const AVInputFormat* input_format = av_find_input_format(format_name);
        if (input_format == nullptr) {
            if (out_error != nullptr) {
                *out_error = std::string("ffmpeg input format unavailable: ") + format_name;
            }
            return false;
        }

        AVDictionary* options = nullptr;
        if (desired_width_ > 0 && desired_height_ > 0) {
            const std::string video_size = std::to_string(desired_width_) + "x" + std::to_string(desired_height_);
            av_dict_set(&options, "video_size", video_size.c_str(), 0);
        }
        if (fallback_frame_interval_ms_ > 0) {
            const double fps = 1000.0 / static_cast<double>(fallback_frame_interval_ms_);
            const std::string fps_string = std::to_string(std::max(1, static_cast<int>(std::lround(fps))));
            av_dict_set(&options, "framerate", fps_string.c_str(), 0);
        }

        const int rc = avformat_open_input(&format_context_, device_url_.c_str(), input_format, &options);
        av_dict_free(&options);
        if (rc < 0) {
            if (out_error != nullptr) {
                *out_error = "capture avformat_open_input failed: " + AvErrorToString(rc);
            }
            Close();
            return false;
        }

        if (!PrepareCodec(out_error)) {
            Close();
            return false;
        }

        if (out_error != nullptr) {
            out_error->clear();
        }
        frame_index_ = 0;
        return true;
    }

    void Close() override {
        if (packet_ != nullptr) {
            av_packet_free(&packet_);
        }
        if (frame_ != nullptr) {
            av_frame_free(&frame_);
        }
        if (sws_context_ != nullptr) {
            sws_freeContext(sws_context_);
            sws_context_ = nullptr;
        }
        if (codec_context_ != nullptr) {
            avcodec_free_context(&codec_context_);
        }
        if (format_context_ != nullptr) {
            avformat_close_input(&format_context_);
        }
        stream_index_ = -1;
    }

    const char* name() const override {
        return InputTypeToString(InputType::kCapture);
    }

    std::string Describe() const override {
        std::ostringstream stream;
        stream << "capture source via " << ResolveCaptureInputFormat() << " (" << device_name_;
        if (codec_context_ != nullptr) {
            stream << ", codec=" << avcodec_get_name(codec_context_->codec_id)
                   << ", size=" << codec_context_->width << "x" << codec_context_->height;
        }
        stream << ")";
        return stream.str();
    }

    bool ReadFrame(const EngineConfig& config, FrameData* out_frame) override {
        if (codec_context_ == nullptr || format_context_ == nullptr || out_frame == nullptr) {
            return false;
        }

        while (true) {
            const int receive_rc = avcodec_receive_frame(codec_context_, frame_);
            if (receive_rc == 0) {
                const bool converted = ConvertFrame(config, out_frame);
                if (converted) {
                    ++frame_index_;
                }
                return converted;
            }
            if (receive_rc != AVERROR(EAGAIN) && receive_rc != AVERROR_EOF) {
                return false;
            }

            const int read_rc = av_read_frame(format_context_, packet_);
            if (read_rc < 0) {
                return false;
            }
            if (packet_->stream_index != stream_index_) {
                av_packet_unref(packet_);
                continue;
            }

            const int send_rc = avcodec_send_packet(codec_context_, packet_);
            av_packet_unref(packet_);
            if (send_rc < 0) {
                return false;
            }
        }
    }

private:
    bool PrepareCodec(std::string* out_error) {
        int rc = avformat_find_stream_info(format_context_, nullptr);
        if (rc < 0) {
            if (out_error != nullptr) {
                *out_error = "capture avformat_find_stream_info failed: " + AvErrorToString(rc);
            }
            return false;
        }

        rc = av_find_best_stream(format_context_, AVMEDIA_TYPE_VIDEO, -1, -1, nullptr, 0);
        if (rc < 0) {
            if (out_error != nullptr) {
                *out_error = "capture failed to find video stream: " + AvErrorToString(rc);
            }
            return false;
        }
        stream_index_ = rc;

        AVStream* stream = format_context_->streams[stream_index_];
        const AVCodec* codec = avcodec_find_decoder(stream->codecpar->codec_id);
        if (codec == nullptr) {
            if (out_error != nullptr) {
                *out_error = "capture failed to find decoder";
            }
            return false;
        }

        codec_context_ = avcodec_alloc_context3(codec);
        if (codec_context_ == nullptr) {
            if (out_error != nullptr) {
                *out_error = "capture avcodec_alloc_context3 failed";
            }
            return false;
        }

        rc = avcodec_parameters_to_context(codec_context_, stream->codecpar);
        if (rc < 0) {
            if (out_error != nullptr) {
                *out_error = "capture avcodec_parameters_to_context failed: " + AvErrorToString(rc);
            }
            return false;
        }

        rc = avcodec_open2(codec_context_, codec, nullptr);
        if (rc < 0) {
            if (out_error != nullptr) {
                *out_error = "capture avcodec_open2 failed: " + AvErrorToString(rc);
            }
            return false;
        }

        packet_ = av_packet_alloc();
        frame_ = av_frame_alloc();
        if (packet_ == nullptr || frame_ == nullptr) {
            if (out_error != nullptr) {
                *out_error = "capture failed to allocate packet/frame";
            }
            return false;
        }
        return true;
    }

    bool ConvertFrame(const EngineConfig& config, FrameData* out_frame) {
        out_frame->frame_index = frame_index_;
        out_frame->width = config.pipeline.width > 0 ? config.pipeline.width : frame_->width;
        out_frame->height = config.pipeline.height > 0 ? config.pipeline.height : frame_->height;
        out_frame->stride = out_frame->width * 3;
        out_frame->pixels.resize(static_cast<std::size_t>(out_frame->stride) * static_cast<std::size_t>(out_frame->height));

        uint8_t* dest_data[4] = {out_frame->pixels.data(), nullptr, nullptr, nullptr};
        int dest_linesize[4] = {out_frame->stride, 0, 0, 0};

        sws_context_ = sws_getCachedContext(
            sws_context_,
            frame_->width,
            frame_->height,
            static_cast<AVPixelFormat>(frame_->format),
            out_frame->width,
            out_frame->height,
            AV_PIX_FMT_BGR24,
            SWS_BILINEAR,
            nullptr,
            nullptr,
            nullptr);
        if (sws_context_ == nullptr) {
            return false;
        }

        const int scaled = sws_scale(
            sws_context_,
            frame_->data,
            frame_->linesize,
            0,
            frame_->height,
            dest_data,
            dest_linesize);
        if (scaled <= 0) {
            return false;
        }

        const AVStream* stream = format_context_->streams[stream_index_];
        const int64_t best_pts = frame_->best_effort_timestamp;
        if (best_pts != AV_NOPTS_VALUE) {
            out_frame->pts = av_rescale_q(best_pts, stream->time_base, AVRational{1, 1000});
        } else {
            out_frame->pts = 0;
        }
        out_frame->duration_ms = ResolveDurationMs(stream, frame_, fallback_frame_interval_ms_);
        out_frame->debug_summary = "decoded from capture via ffmpeg";
        av_frame_unref(frame_);
        return true;
    }

    std::string device_name_;
    std::string device_url_;
    AVFormatContext* format_context_;
    AVCodecContext* codec_context_;
    SwsContext* sws_context_;
    AVPacket* packet_;
    AVFrame* frame_;
    int stream_index_;
    int fallback_frame_interval_ms_;
    int desired_width_ = 0;
    int desired_height_ = 0;
    int frame_index_;
};
#else
class CaptureInputSource final : public StubInputSourceBase {
public:
    explicit CaptureInputSource(const EngineConfig& config)
        : StubInputSourceBase(InputType::kCapture, config.input.url.empty() ? "capture device id not set" : config.input.url) {}
};
#endif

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
