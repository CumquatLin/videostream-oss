#include "input/file_decoder.h"

#include <algorithm>
#include <cstddef>
#include <fstream>
#include <iterator>
#include <sstream>
#include <utility>
#include <vector>

#if defined(VSD_ENABLE_FFMPEG)
extern "C" {
#include <libavcodec/avcodec.h>
#include <libavformat/avformat.h>
#include <libswscale/swscale.h>
#include <libavutil/error.h>
#include <libavutil/imgutils.h>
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
#endif

class CachedFileDecoderBase : public FileDecoder {
public:
    explicit CachedFileDecoderBase(std::string path)
        : path_(std::move(path)),
          opened_(false),
          file_bytes_() {}

    bool Open(std::string* out_error) override {
        std::ifstream input(path_, std::ios::binary);
        if (!input.is_open()) {
            if (out_error != nullptr) {
                *out_error = "failed to open input file: " + path_;
            }
            return false;
        }

        file_bytes_.assign(std::istreambuf_iterator<char>(input), std::istreambuf_iterator<char>());
        if (file_bytes_.empty()) {
            if (out_error != nullptr) {
                *out_error = "input file is empty: " + path_;
            }
            return false;
        }

        opened_ = true;
        if (out_error != nullptr) {
            out_error->clear();
        }
        return true;
    }

    void Close() override {
        opened_ = false;
        file_bytes_.clear();
    }

    bool ReadFrame(const EngineConfig& config, int frame_index, FrameData* out_frame) override {
        if (!opened_ || out_frame == nullptr || file_bytes_.empty()) {
            return false;
        }

        out_frame->frame_index = frame_index;
        out_frame->width = config.pipeline.width;
        out_frame->height = config.pipeline.height;
        out_frame->stride = config.pipeline.width * 3;
        out_frame->pts = static_cast<long long>(frame_index) * config.pipeline.frame_interval_ms;
        out_frame->pixels.resize(static_cast<std::size_t>(out_frame->stride) * static_cast<std::size_t>(out_frame->height));

        const std::size_t byte_count = file_bytes_.size();
        const std::size_t seed = static_cast<std::size_t>(frame_index) * 13U;
        for (int y = 0; y < out_frame->height; ++y) {
            for (int x = 0; x < out_frame->width; ++x) {
                const std::size_t pixel_index = static_cast<std::size_t>(y) * static_cast<std::size_t>(out_frame->width) +
                                                static_cast<std::size_t>(x);
                const std::size_t byte_index = (seed + pixel_index) % byte_count;
                const std::size_t offset =
                    static_cast<std::size_t>(y) * static_cast<std::size_t>(out_frame->stride) + static_cast<std::size_t>(x) * 3U;

                const unsigned char source = static_cast<unsigned char>(file_bytes_[byte_index]);
                out_frame->pixels[offset] = source;
                out_frame->pixels[offset + 1] = static_cast<unsigned char>((source + x + frame_index) % 255);
                out_frame->pixels[offset + 2] = static_cast<unsigned char>((source + y * 2) % 255);
            }
        }

        out_frame->debug_summary = std::string("decoded from file bytes via ") + backend_name();
        return true;
    }

protected:
    std::size_t cached_size() const {
        return file_bytes_.size();
    }

    const std::string& path() const {
        return path_;
    }

private:
    std::string path_;
    bool opened_;
    std::vector<char> file_bytes_;
};

class BasicFileDecoder final : public CachedFileDecoderBase {
public:
    explicit BasicFileDecoder(std::string path)
        : CachedFileDecoderBase(std::move(path)) {}

    const char* backend_name() const override {
        return "basic_file_decoder";
    }

    std::string Describe() const override {
        std::ostringstream stream;
        stream << "basic file decoder (" << path() << ", " << cached_size() << " bytes cached)";
        return stream.str();
    }
};

#if defined(VSD_ENABLE_FFMPEG)
class FfmpegFileDecoder final : public FileDecoder {
public:
    explicit FfmpegFileDecoder(std::string path)
        : path_(std::move(path)),
          format_context_(nullptr),
          codec_context_(nullptr),
          sws_context_(nullptr),
          packet_(nullptr),
          frame_(nullptr),
          stream_index_(-1),
          reached_eof_(false) {}

    ~FfmpegFileDecoder() override {
        Close();
    }

    bool Open(std::string* out_error) override {
        Close();

        int rc = avformat_open_input(&format_context_, path_.c_str(), nullptr, nullptr);
        if (rc < 0) {
            if (out_error != nullptr) {
                *out_error = "avformat_open_input failed: " + AvErrorToString(rc);
            }
            Close();
            return false;
        }

        rc = avformat_find_stream_info(format_context_, nullptr);
        if (rc < 0) {
            if (out_error != nullptr) {
                *out_error = "avformat_find_stream_info failed: " + AvErrorToString(rc);
            }
            Close();
            return false;
        }

        rc = av_find_best_stream(format_context_, AVMEDIA_TYPE_VIDEO, -1, -1, nullptr, 0);
        if (rc < 0) {
            if (out_error != nullptr) {
                *out_error = "failed to find video stream: " + AvErrorToString(rc);
            }
            Close();
            return false;
        }
        stream_index_ = rc;

        AVStream* stream = format_context_->streams[stream_index_];
        const AVCodec* codec = avcodec_find_decoder(stream->codecpar->codec_id);
        if (codec == nullptr) {
            if (out_error != nullptr) {
                *out_error = "failed to find decoder for codec id " + std::to_string(stream->codecpar->codec_id);
            }
            Close();
            return false;
        }

        codec_context_ = avcodec_alloc_context3(codec);
        if (codec_context_ == nullptr) {
            if (out_error != nullptr) {
                *out_error = "avcodec_alloc_context3 failed";
            }
            Close();
            return false;
        }

        rc = avcodec_parameters_to_context(codec_context_, stream->codecpar);
        if (rc < 0) {
            if (out_error != nullptr) {
                *out_error = "avcodec_parameters_to_context failed: " + AvErrorToString(rc);
            }
            Close();
            return false;
        }

        rc = avcodec_open2(codec_context_, codec, nullptr);
        if (rc < 0) {
            if (out_error != nullptr) {
                *out_error = "avcodec_open2 failed: " + AvErrorToString(rc);
            }
            Close();
            return false;
        }

        packet_ = av_packet_alloc();
        frame_ = av_frame_alloc();
        if (packet_ == nullptr || frame_ == nullptr) {
            if (out_error != nullptr) {
                *out_error = "failed to allocate ffmpeg packet/frame";
            }
            Close();
            return false;
        }

        reached_eof_ = false;
        if (out_error != nullptr) {
            out_error->clear();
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
        reached_eof_ = false;
    }

    const char* backend_name() const override {
        return "ffmpeg";
    }

    std::string Describe() const override {
        std::ostringstream stream;
        stream << "ffmpeg decoder (" << path_;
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
            int receive_rc = avcodec_receive_frame(codec_context_, frame_);
            if (receive_rc == 0) {
                return ConvertFrame(config, frame_index, out_frame);
            }
            if (receive_rc != AVERROR(EAGAIN) && receive_rc != AVERROR_EOF) {
                return false;
            }

            if (!reached_eof_) {
                int read_rc = av_read_frame(format_context_, packet_);
                if (read_rc >= 0) {
                    if (packet_->stream_index == stream_index_) {
                        const int send_rc = avcodec_send_packet(codec_context_, packet_);
                        av_packet_unref(packet_);
                        if (send_rc < 0) {
                            return false;
                        }
                    } else {
                        av_packet_unref(packet_);
                    }
                    continue;
                }

                reached_eof_ = true;
                const int flush_rc = avcodec_send_packet(codec_context_, nullptr);
                if (flush_rc < 0 && flush_rc != AVERROR_EOF) {
                    return false;
                }
                continue;
            }

            if (receive_rc == AVERROR_EOF) {
                if (!config.input.loop_enabled) {
                    return false;
                }
                if (av_seek_frame(format_context_, stream_index_, 0, AVSEEK_FLAG_BACKWARD) < 0) {
                    return false;
                }
                avcodec_flush_buffers(codec_context_);
                reached_eof_ = false;
                continue;
            }
        }
    }

private:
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
        if (frame_->duration > 0) {
            out_frame->duration_ms = static_cast<int>(av_rescale_q(frame_->duration, stream->time_base, AVRational{1, 1000}));
        } else if (stream->avg_frame_rate.num > 0 && stream->avg_frame_rate.den > 0) {
            const double fps = av_q2d(stream->avg_frame_rate);
            out_frame->duration_ms = fps > 0.0 ? std::max(1, static_cast<int>(1000.0 / fps + 0.5)) : config.pipeline.frame_interval_ms;
        } else {
            out_frame->duration_ms = config.pipeline.frame_interval_ms;
        }
        out_frame->debug_summary = "decoded via ffmpeg";
        av_frame_unref(frame_);
        return true;
    }

    std::string path_;
    AVFormatContext* format_context_;
    AVCodecContext* codec_context_;
    SwsContext* sws_context_;
    AVPacket* packet_;
    AVFrame* frame_;
    int stream_index_;
    bool reached_eof_;
};
#endif

}  // namespace

std::unique_ptr<FileDecoder> CreateFileDecoder(const std::string& path) {
#if defined(VSD_ENABLE_FFMPEG)
    return std::make_unique<FfmpegFileDecoder>(path);
#else
    return std::make_unique<BasicFileDecoder>(path);
#endif
}

}  // namespace vsd::input
