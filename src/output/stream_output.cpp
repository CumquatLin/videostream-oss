#include "output/stream_output.h"

#include <mutex>

#if defined(VSD_ENABLE_FFMPEG)
extern "C" {
#include <libavcodec/avcodec.h>
#include <libavformat/avformat.h>
#include <libavutil/imgutils.h>
#include <libavutil/opt.h>
#include <libswscale/swscale.h>
}
#endif

namespace vsd::output {

struct StreamOutput::Impl {
    Config config;
    std::string last_error;
    bool opened = false;
    std::mutex mutex;

#if defined(VSD_ENABLE_FFMPEG)
    AVFormatContext* fmt_ctx = nullptr;
    AVCodecContext* codec_ctx = nullptr;
    AVStream* stream = nullptr;
    SwsContext* sws_ctx = nullptr;
    AVFrame* frame = nullptr;
    AVPacket* packet = nullptr;
    int64_t frame_index = 0;
#endif
};

StreamOutput::StreamOutput() : impl_(std::make_unique<Impl>()) {}

StreamOutput::~StreamOutput() {
    Close();
}

bool StreamOutput::Open(const Config& config, std::string* out_error) {
    std::lock_guard<std::mutex> lock(impl_->mutex);
    if (impl_->opened) {
        Close();
    }
    impl_->config = config;

#if defined(VSD_ENABLE_FFMPEG)
    if (config.url.empty()) {
        impl_->last_error = "stream URL is empty";
        if (out_error) *out_error = impl_->last_error;
        return false;
    }
    if (config.width <= 0 || config.height <= 0) {
        impl_->last_error = "invalid frame dimensions";
        if (out_error) *out_error = impl_->last_error;
        return false;
    }

    const char* format_name = nullptr;
    if (config.url.rfind("rtmp://", 0) == 0) {
        format_name = "flv";
    } else if (config.url.rfind("rtsp://", 0) == 0) {
        format_name = "rtsp";
    }

    int ret = avformat_alloc_output_context2(&impl_->fmt_ctx, nullptr, format_name, config.url.c_str());
    if (ret < 0 || impl_->fmt_ctx == nullptr) {
        impl_->last_error = "failed to allocate output context";
        if (out_error) *out_error = impl_->last_error;
        return false;
    }

    const AVCodec* codec = avcodec_find_encoder_by_name(config.codec.c_str());
    if (codec == nullptr) {
        impl_->last_error = "encoder not found: " + config.codec;
        if (out_error) *out_error = impl_->last_error;
        avformat_free_context(impl_->fmt_ctx);
        impl_->fmt_ctx = nullptr;
        return false;
    }

    impl_->stream = avformat_new_stream(impl_->fmt_ctx, codec);
    if (impl_->stream == nullptr) {
        impl_->last_error = "failed to create output stream";
        if (out_error) *out_error = impl_->last_error;
        avformat_free_context(impl_->fmt_ctx);
        impl_->fmt_ctx = nullptr;
        return false;
    }

    impl_->codec_ctx = avcodec_alloc_context3(codec);
    if (impl_->codec_ctx == nullptr) {
        impl_->last_error = "failed to allocate codec context";
        if (out_error) *out_error = impl_->last_error;
        avformat_free_context(impl_->fmt_ctx);
        impl_->fmt_ctx = nullptr;
        return false;
    }

    impl_->codec_ctx->width = config.width;
    impl_->codec_ctx->height = config.height;
    impl_->codec_ctx->time_base = AVRational{1, static_cast<int>(config.fps > 0 ? config.fps : 25)};
    impl_->codec_ctx->framerate = AVRational{static_cast<int>(config.fps > 0 ? config.fps : 25), 1};
    impl_->codec_ctx->pix_fmt = AV_PIX_FMT_YUV420P;
    impl_->codec_ctx->bit_rate = config.bitrate;
    impl_->codec_ctx->gop_size = config.gop > 0 ? config.gop : static_cast<int>(config.fps * 2);
    impl_->codec_ctx->max_b_frames = 0;

    if (!config.preset.empty()) {
        av_opt_set(impl_->codec_ctx->priv_data, "preset", config.preset.c_str(), 0);
    }
    av_opt_set(impl_->codec_ctx->priv_data, "tune", "zerolatency", 0);

    if (impl_->fmt_ctx->oformat->flags & AVFMT_GLOBALHEADER) {
        impl_->codec_ctx->flags |= AV_CODEC_FLAG_GLOBAL_HEADER;
    }

    ret = avcodec_open2(impl_->codec_ctx, codec, nullptr);
    if (ret < 0) {
        impl_->last_error = "failed to open encoder";
        if (out_error) *out_error = impl_->last_error;
        avcodec_free_context(&impl_->codec_ctx);
        avformat_free_context(impl_->fmt_ctx);
        impl_->fmt_ctx = nullptr;
        return false;
    }

    ret = avcodec_parameters_from_context(impl_->stream->codecpar, impl_->codec_ctx);
    if (ret < 0) {
        impl_->last_error = "failed to copy codec parameters";
        if (out_error) *out_error = impl_->last_error;
        avcodec_free_context(&impl_->codec_ctx);
        avformat_free_context(impl_->fmt_ctx);
        impl_->fmt_ctx = nullptr;
        return false;
    }
    impl_->stream->time_base = impl_->codec_ctx->time_base;

    AVDictionary* opts = nullptr;
    if (config.url.rfind("rtsp://", 0) == 0) {
        av_dict_set(&opts, "rtsp_transport", "tcp", 0);
    }

    if (!(impl_->fmt_ctx->oformat->flags & AVFMT_NOFILE)) {
        ret = avio_open2(&impl_->fmt_ctx->pb, config.url.c_str(), AVIO_FLAG_WRITE, nullptr, &opts);
        if (ret < 0) {
            impl_->last_error = "failed to open output URL: " + config.url;
            if (out_error) *out_error = impl_->last_error;
            av_dict_free(&opts);
            avcodec_free_context(&impl_->codec_ctx);
            avformat_free_context(impl_->fmt_ctx);
            impl_->fmt_ctx = nullptr;
            return false;
        }
    }

    ret = avformat_write_header(impl_->fmt_ctx, &opts);
    av_dict_free(&opts);
    if (ret < 0) {
        impl_->last_error = "failed to write stream header";
        if (out_error) *out_error = impl_->last_error;
        if (impl_->fmt_ctx->pb) avio_closep(&impl_->fmt_ctx->pb);
        avcodec_free_context(&impl_->codec_ctx);
        avformat_free_context(impl_->fmt_ctx);
        impl_->fmt_ctx = nullptr;
        return false;
    }

    impl_->sws_ctx = sws_getContext(
        config.width, config.height, AV_PIX_FMT_BGR24,
        config.width, config.height, AV_PIX_FMT_YUV420P,
        SWS_FAST_BILINEAR, nullptr, nullptr, nullptr);
    if (impl_->sws_ctx == nullptr) {
        impl_->last_error = "failed to create pixel converter";
        if (out_error) *out_error = impl_->last_error;
        av_write_trailer(impl_->fmt_ctx);
        if (impl_->fmt_ctx->pb) avio_closep(&impl_->fmt_ctx->pb);
        avcodec_free_context(&impl_->codec_ctx);
        avformat_free_context(impl_->fmt_ctx);
        impl_->fmt_ctx = nullptr;
        return false;
    }

    impl_->frame = av_frame_alloc();
    impl_->frame->format = AV_PIX_FMT_YUV420P;
    impl_->frame->width = config.width;
    impl_->frame->height = config.height;
    av_frame_get_buffer(impl_->frame, 32);

    impl_->packet = av_packet_alloc();
    impl_->frame_index = 0;
    impl_->opened = true;

    if (out_error) out_error->clear();
    return true;
#else
    impl_->last_error = "FFmpeg support is not enabled in this build";
    if (out_error) *out_error = impl_->last_error;
    return false;
#endif
}

void StreamOutput::Close() {
#if defined(VSD_ENABLE_FFMPEG)
    std::lock_guard<std::mutex> lock(impl_->mutex);
    if (!impl_->opened) return;
    impl_->opened = false;

    if (impl_->codec_ctx != nullptr && impl_->fmt_ctx != nullptr) {
        avcodec_send_frame(impl_->codec_ctx, nullptr);
        while (avcodec_receive_packet(impl_->codec_ctx, impl_->packet) == 0) {
            av_interleaved_write_frame(impl_->fmt_ctx, impl_->packet);
            av_packet_unref(impl_->packet);
        }
        av_write_trailer(impl_->fmt_ctx);
    }

    if (impl_->packet) { av_packet_free(&impl_->packet); impl_->packet = nullptr; }
    if (impl_->frame) { av_frame_free(&impl_->frame); impl_->frame = nullptr; }
    if (impl_->sws_ctx) { sws_freeContext(impl_->sws_ctx); impl_->sws_ctx = nullptr; }
    if (impl_->codec_ctx) { avcodec_free_context(&impl_->codec_ctx); }
    if (impl_->fmt_ctx) {
        if (impl_->fmt_ctx->pb && !(impl_->fmt_ctx->oformat->flags & AVFMT_NOFILE)) {
            avio_closep(&impl_->fmt_ctx->pb);
        }
        avformat_free_context(impl_->fmt_ctx);
        impl_->fmt_ctx = nullptr;
    }
#endif
}

bool StreamOutput::IsOpen() const {
    return impl_->opened;
}

bool StreamOutput::Write(const unsigned char* bgr_data, int width, int height, int stride, long long /*pts*/) {
#if defined(VSD_ENABLE_FFMPEG)
    std::lock_guard<std::mutex> lock(impl_->mutex);
    if (!impl_->opened || impl_->codec_ctx == nullptr) return false;
    if (width != impl_->config.width || height != impl_->config.height) {
        impl_->last_error = "frame size mismatch";
        return false;
    }

    const uint8_t* src_data[1] = {bgr_data};
    int src_linesize[1] = {stride > 0 ? stride : width * 3};
    sws_scale(impl_->sws_ctx, src_data, src_linesize, 0, height,
              impl_->frame->data, impl_->frame->linesize);

    impl_->frame->pts = impl_->frame_index++;

    int ret = avcodec_send_frame(impl_->codec_ctx, impl_->frame);
    if (ret < 0) {
        impl_->last_error = "encode send failed";
        return false;
    }

    while (ret >= 0) {
        ret = avcodec_receive_packet(impl_->codec_ctx, impl_->packet);
        if (ret == AVERROR(EAGAIN) || ret == AVERROR_EOF) break;
        if (ret < 0) {
            impl_->last_error = "encode receive failed";
            return false;
        }
        av_packet_rescale_ts(impl_->packet, impl_->codec_ctx->time_base, impl_->stream->time_base);
        impl_->packet->stream_index = impl_->stream->index;
        ret = av_interleaved_write_frame(impl_->fmt_ctx, impl_->packet);
        av_packet_unref(impl_->packet);
        if (ret < 0) {
            impl_->last_error = "write frame failed";
            return false;
        }
    }
    return true;
#else
    (void)bgr_data; (void)width; (void)height; (void)stride;
    impl_->last_error = "FFmpeg support is not enabled";
    return false;
#endif
}

const std::string& StreamOutput::GetUrl() const {
    return impl_->config.url;
}

const std::string& StreamOutput::LastError() const {
    return impl_->last_error;
}

}  // namespace vsd::output
