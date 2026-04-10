#include "input/rtsp_decoder.h"

#include <algorithm>
#include <chrono>
#include <cstddef>
#include <memory>
#include <sstream>
#include <string>
#include <thread>
#include <utility>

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

class StubRtspDecoder final : public RtspDecoder {
public:
    explicit StubRtspDecoder(InputConfig input_config)
        : input_config_(std::move(input_config)),
          opened_(false) {}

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

    const char* backend_name() const override {
        return "rtsp_stub";
    }

    std::string Describe() const override {
        return "rtsp stub decoder (" + input_config_.url + ")";
    }

    bool ReadFrame(const EngineConfig& config, int frame_index, FrameData* out_frame) override {
        if (!opened_ || out_frame == nullptr) {
            return false;
        }

        out_frame->frame_index = frame_index;
        out_frame->width = config.pipeline.width;
        out_frame->height = config.pipeline.height;
        out_frame->stride = config.pipeline.width * 3;
        out_frame->pts = static_cast<long long>(frame_index) * config.pipeline.frame_interval_ms;
        out_frame->duration_ms = config.pipeline.frame_interval_ms;
        out_frame->pixels.resize(static_cast<std::size_t>(out_frame->stride) * static_cast<std::size_t>(out_frame->height), 32);
        out_frame->debug_summary = "rtsp stub frame";
        return true;
    }

private:
    InputConfig input_config_;
    bool opened_;
};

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

class FfmpegRtspDecoder final : public RtspDecoder {
public:
    explicit FfmpegRtspDecoder(InputConfig input_config)
        : input_config_(std::move(input_config)),
          format_context_(nullptr),
          codec_context_(nullptr),
          sws_context_(nullptr),
          packet_(nullptr),
          frame_(nullptr),
          stream_index_(-1) {}

    ~FfmpegRtspDecoder() override {
        Close();
    }

    bool Open(std::string* out_error) override {
        Close();

        AVDictionary* options = nullptr;
        if (!input_config_.rtsp_transport.empty()) {
            av_dict_set(&options, "rtsp_transport", input_config_.rtsp_transport.c_str(), 0);
        }
        av_dict_set(&options, "fflags", "nobuffer", 0);
        av_dict_set(&options, "flags", "low_delay", 0);

        const int rc = avformat_open_input(&format_context_, input_config_.url.c_str(), nullptr, &options);
        av_dict_free(&options);
        if (rc < 0) {
            if (out_error != nullptr) {
                *out_error = "rtsp avformat_open_input failed: " + AvErrorToString(rc);
            }
            Close();
            return false;
        }

        if (!PrepareCodec(out_error)) {
            Close();
            return false;
        }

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

    const char* backend_name() const override {
        return "ffmpeg_rtsp";
    }

    std::string Describe() const override {
        std::ostringstream stream;
        stream << "ffmpeg rtsp decoder (" << input_config_.url;
        if (codec_context_ != nullptr) {
            stream << ", codec=" << avcodec_get_name(codec_context_->codec_id)
                   << ", size=" << codec_context_->width << "x" << codec_context_->height;
        }
        stream << ")";
        return stream.str();
    }

    bool ReadFrame(const EngineConfig& config, int frame_index, FrameData* out_frame) override {
        if (codec_context_ == nullptr || format_context_ == nullptr || out_frame == nullptr) {
            return false;
        }

        while (true) {
            const int receive_rc = avcodec_receive_frame(codec_context_, frame_);
            if (receive_rc == 0) {
                return ConvertFrame(config, frame_index, out_frame);
            }
            if (receive_rc != AVERROR(EAGAIN) && receive_rc != AVERROR_EOF) {
                return ReconnectAndRetry(config, frame_index, out_frame);
            }

            const int read_rc = av_read_frame(format_context_, packet_);
            if (read_rc >= 0) {
                if (packet_->stream_index == stream_index_) {
                    const int send_rc = avcodec_send_packet(codec_context_, packet_);
                    av_packet_unref(packet_);
                    if (send_rc < 0) {
                        return ReconnectAndRetry(config, frame_index, out_frame);
                    }
                } else {
                    av_packet_unref(packet_);
                }
                continue;
            }

            return ReconnectAndRetry(config, frame_index, out_frame);
        }
    }

private:
    bool PrepareCodec(std::string* out_error) {
        int rc = avformat_find_stream_info(format_context_, nullptr);
        if (rc < 0) {
            if (out_error != nullptr) {
                *out_error = "rtsp avformat_find_stream_info failed: " + AvErrorToString(rc);
            }
            return false;
        }

        rc = av_find_best_stream(format_context_, AVMEDIA_TYPE_VIDEO, -1, -1, nullptr, 0);
        if (rc < 0) {
            if (out_error != nullptr) {
                *out_error = "rtsp failed to find video stream: " + AvErrorToString(rc);
            }
            return false;
        }
        stream_index_ = rc;

        AVStream* stream = format_context_->streams[stream_index_];
        const AVCodec* codec = avcodec_find_decoder(stream->codecpar->codec_id);
        if (codec == nullptr) {
            if (out_error != nullptr) {
                *out_error = "rtsp failed to find decoder";
            }
            return false;
        }

        codec_context_ = avcodec_alloc_context3(codec);
        if (codec_context_ == nullptr) {
            if (out_error != nullptr) {
                *out_error = "rtsp avcodec_alloc_context3 failed";
            }
            return false;
        }

        rc = avcodec_parameters_to_context(codec_context_, stream->codecpar);
        if (rc < 0) {
            if (out_error != nullptr) {
                *out_error = "rtsp avcodec_parameters_to_context failed: " + AvErrorToString(rc);
            }
            return false;
        }

        rc = avcodec_open2(codec_context_, codec, nullptr);
        if (rc < 0) {
            if (out_error != nullptr) {
                *out_error = "rtsp avcodec_open2 failed: " + AvErrorToString(rc);
            }
            return false;
        }

        packet_ = av_packet_alloc();
        frame_ = av_frame_alloc();
        if (packet_ == nullptr || frame_ == nullptr) {
            if (out_error != nullptr) {
                *out_error = "rtsp failed to allocate packet/frame";
            }
            return false;
        }

        if (out_error != nullptr) {
            out_error->clear();
        }
        return true;
    }

    bool ReconnectAndRetry(const EngineConfig& config, int frame_index, FrameData* out_frame) {
        std::this_thread::sleep_for(std::chrono::milliseconds(std::max(0, input_config_.reconnect_delay_ms)));
        std::string error;
        if (!Open(&error)) {
            return false;
        }
        return ReadFrame(config, frame_index, out_frame);
    }

    bool ConvertFrame(const EngineConfig& config, int frame_index, FrameData* out_frame) {
        out_frame->frame_index = frame_index;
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
            out_frame->pts = static_cast<long long>(frame_index) * config.pipeline.frame_interval_ms;
        }
        out_frame->duration_ms = ResolveDurationMs(stream, frame_, config.pipeline.frame_interval_ms);
        out_frame->debug_summary = "decoded from rtsp via ffmpeg";
        av_frame_unref(frame_);
        return true;
    }

    InputConfig input_config_;
    AVFormatContext* format_context_;
    AVCodecContext* codec_context_;
    SwsContext* sws_context_;
    AVPacket* packet_;
    AVFrame* frame_;
    int stream_index_;
};
#endif

}  // namespace

std::unique_ptr<RtspDecoder> CreateRtspDecoder(const InputConfig& input_config) {
#if defined(VSD_ENABLE_FFMPEG)
    return std::make_unique<FfmpegRtspDecoder>(input_config);
#else
    return std::make_unique<StubRtspDecoder>(input_config);
#endif
}

}  // namespace vsd::input
