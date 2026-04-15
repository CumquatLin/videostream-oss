#include "core/session.h"

#include <chrono>
#include <utility>

namespace vsd {

Session::Session(std::string config_path)
    : config_path_(std::move(config_path)),
      config_(),
      mode_(VSD_MODE_FAST),
      started_(false),
      stop_requested_(false),
      frame_callback_(nullptr),
      frame_user_data_(nullptr),
      event_callback_(nullptr),
      event_user_data_(nullptr),
      input_source_(nullptr),
      pipeline_(nullptr),
      stream_output_(nullptr),
      worker_thread_() {}

Session::~Session() {
    Stop();
}

vsd_status_t Session::Start() {
    std::string config_path;
    {
        std::lock_guard<std::mutex> lock(mutex_);
        if (started_) {
            return VSD_OK;
        }
        config_path = config_path_;
    }

    EngineConfig config;
    std::string error;
    const vsd_status_t load_status = LoadConfigFromFile(config_path, &config, &error);
    if (load_status != VSD_OK) {
        EmitEvent(VSD_EVENT_ERROR, error);
        return load_status;
    }

    auto input_source = input::CreateInputSource(config);
    if (input_source == nullptr) {
        EmitEvent(VSD_EVENT_ERROR, "failed to create input source");
        return VSD_ERR_RUNTIME;
    }
    if (!input_source->Open(&error)) {
        EmitEvent(VSD_EVENT_ERROR, error.empty() ? "failed to open input source" : error);
        return VSD_ERR_RUNTIME;
    }

    auto pipeline = pipeline::CreateProcessingPipeline(config);
    if (pipeline == nullptr) {
        input_source->Close();
        EmitEvent(VSD_EVENT_ERROR, "failed to create processing pipeline");
        return VSD_ERR_RUNTIME;
    }
    if (!pipeline->Open(&error)) {
        input_source->Close();
        EmitEvent(VSD_EVENT_ERROR, error.empty() ? "failed to open processing pipeline" : error);
        return VSD_ERR_RUNTIME;
    }

    {
        std::lock_guard<std::mutex> lock(mutex_);
        config_ = config;
        mode_ = config.mode;
        input_source_ = input_source;
        pipeline_ = pipeline;
        stop_requested_ = false;
        started_ = true;

        if (config.output.enable_stream && !config.output.stream_url.empty()) {
            stream_output_ = std::make_unique<output::StreamOutput>();
            output::StreamOutput::Config stream_config;
            stream_config.url = config.output.stream_url;
            stream_config.codec = config.output.codec;
            stream_config.preset = config.output.preset;
            stream_config.bitrate = config.output.bitrate;
            stream_config.gop = config.output.gop;
            stream_config.width = config.pipeline.width;
            stream_config.height = config.pipeline.height;
            stream_config.fps = 1000.0 / std::max(1, config.pipeline.frame_interval_ms);
            std::string stream_error;
            if (!stream_output_->Open(stream_config, &stream_error)) {
                EmitEvent(VSD_EVENT_ERROR, "stream output open failed: " + stream_error);
                stream_output_.reset();
            }
        }

        worker_thread_ = std::thread(&Session::WorkerMain, this);
    }

    EmitEvent(VSD_EVENT_STARTED, "session started");
    EmitEvent(VSD_EVENT_PIPELINE_READY, std::string("pipeline ready with source: ") + input_source->Describe());
    EmitEvent(VSD_EVENT_PIPELINE_READY, std::string("processors: ") + pipeline->Describe());
    return VSD_OK;
}

vsd_status_t Session::Stop() {
    std::thread worker;
    std::shared_ptr<input::InputSource> input_source;
    std::shared_ptr<pipeline::ProcessingPipeline> pipeline;
    {
        std::lock_guard<std::mutex> lock(mutex_);
        if (!started_) {
            return VSD_OK;
        }

        stop_requested_ = true;
        started_ = false;
        worker = std::move(worker_thread_);
        input_source = input_source_;
        pipeline = pipeline_;
        CloseUnlocked();
    }

    if (worker.joinable()) {
        worker.join();
    }
    if (input_source != nullptr) {
        input_source->Close();
    }
    if (pipeline != nullptr) {
        pipeline->Close();
    }

    EmitEvent(VSD_EVENT_STOPPED, "session stopped");
    return VSD_OK;
}

vsd_status_t Session::ReloadConfig(const char* config_path) {
    if (config_path == nullptr) {
        return VSD_ERR_INVALID_ARG;
    }

    EngineConfig config;
    std::string error;
    const vsd_status_t load_status = LoadConfigFromFile(config_path, &config, &error);
    if (load_status != VSD_OK) {
        EmitEvent(VSD_EVENT_ERROR, error);
        return load_status;
    }

    auto input_source = input::CreateInputSource(config);
    if (input_source == nullptr) {
        EmitEvent(VSD_EVENT_ERROR, "failed to recreate input source");
        return VSD_ERR_RUNTIME;
    }
    if (!input_source->Open(&error)) {
        EmitEvent(VSD_EVENT_ERROR, error.empty() ? "failed to open reloaded input source" : error);
        return VSD_ERR_RUNTIME;
    }

    auto pipeline = pipeline::CreateProcessingPipeline(config);
    if (pipeline == nullptr) {
        input_source->Close();
        EmitEvent(VSD_EVENT_ERROR, "failed to recreate processing pipeline");
        return VSD_ERR_RUNTIME;
    }
    if (!pipeline->Open(&error)) {
        input_source->Close();
        EmitEvent(VSD_EVENT_ERROR, error.empty() ? "failed to open reloaded processing pipeline" : error);
        return VSD_ERR_RUNTIME;
    }

    {
        std::lock_guard<std::mutex> lock(mutex_);
        config_path_ = config_path;
        config_ = config;
        mode_ = config.mode;
        input_source_ = input_source;
        pipeline_ = pipeline;
    }

    EmitEvent(VSD_EVENT_CONFIG_RELOADED, std::string("config reloaded from ") + config_path + " using " + input_source->Describe());
    EmitEvent(VSD_EVENT_PIPELINE_READY, std::string("processors: ") + pipeline->Describe());
    return VSD_OK;
}

vsd_status_t Session::SetFrameCallback(vsd_frame_callback_t cb, void* user_data) {
    std::lock_guard<std::mutex> lock(mutex_);
    frame_callback_ = cb;
    frame_user_data_ = user_data;
    return VSD_OK;
}

vsd_status_t Session::SetEventCallback(vsd_event_callback_t cb, void* user_data) {
    std::lock_guard<std::mutex> lock(mutex_);
    event_callback_ = cb;
    event_user_data_ = user_data;
    return VSD_OK;
}

vsd_status_t Session::SwitchMode(int mode) {
    if (mode != VSD_MODE_FAST && mode != VSD_MODE_ENHANCED && mode != VSD_MODE_COMBINED) {
        return VSD_ERR_INVALID_ARG;
    }

    {
        std::lock_guard<std::mutex> lock(mutex_);
        mode_ = static_cast<vsd_mode_t>(mode);
        config_.mode = mode_;
    }

    const char* mode_message = "mode switched to fast";
    if (mode == VSD_MODE_ENHANCED) {
        mode_message = "mode switched to enhanced";
    } else if (mode == VSD_MODE_COMBINED) {
        mode_message = "mode switched to combined";
    }
    EmitEvent(VSD_EVENT_MODE_CHANGED, mode_message);
    return VSD_OK;
}

vsd_status_t Session::SetOutput(const char* stream_url) {
    if (stream_url == nullptr) {
        return VSD_ERR_INVALID_ARG;
    }

    std::lock_guard<std::mutex> lock(mutex_);

    if (stream_output_ && stream_output_->IsOpen()) {
        stream_output_->Close();
    }

    std::string url(stream_url);
    if (url.empty()) {
        stream_output_.reset();
        config_.output.enable_stream = false;
        config_.output.stream_url.clear();
        EmitEvent(VSD_EVENT_CONFIG_RELOADED, "stream output disabled");
        return VSD_OK;
    }

    stream_output_ = std::make_unique<output::StreamOutput>();
    output::StreamOutput::Config stream_config;
    stream_config.url = url;
    stream_config.codec = config_.output.codec;
    stream_config.preset = config_.output.preset;
    stream_config.bitrate = config_.output.bitrate;
    stream_config.gop = config_.output.gop;
    stream_config.width = config_.pipeline.width;
    stream_config.height = config_.pipeline.height;
    stream_config.fps = 1000.0 / std::max(1, config_.pipeline.frame_interval_ms);

    std::string error;
    if (!stream_output_->Open(stream_config, &error)) {
        EmitEvent(VSD_EVENT_ERROR, "stream output open failed: " + error);
        stream_output_.reset();
        return VSD_ERR_RUNTIME;
    }

    config_.output.enable_stream = true;
    config_.output.stream_url = url;
    EmitEvent(VSD_EVENT_CONFIG_RELOADED, "stream output set to " + url);
    return VSD_OK;
}

vsd_status_t Session::PushFrame(const unsigned char* data, int width, int height, int stride, long long pts) {
    if (data == nullptr || width <= 0 || height <= 0) {
        return VSD_ERR_INVALID_ARG;
    }

    std::shared_ptr<pipeline::ProcessingPipeline> pipeline;
    {
        std::lock_guard<std::mutex> lock(mutex_);
        pipeline = pipeline_;
    }

    if (pipeline == nullptr) {
        return VSD_ERR_NOT_READY;
    }

    const int effective_stride = stride > 0 ? stride : width * 3;
    input::FrameData frame;
    frame.width = width;
    frame.height = height;
    frame.stride = effective_stride;
    frame.pts = pts;
    frame.pixels.assign(data, data + static_cast<std::size_t>(effective_stride) * static_cast<std::size_t>(height));

    if (!pipeline->ProcessFrame(&frame, nullptr)) {
        return VSD_ERR_RUNTIME;
    }

    EmitFrame(frame);

    {
        std::lock_guard<std::mutex> lock(mutex_);
        if (stream_output_ != nullptr && stream_output_->IsOpen() && !frame.pixels.empty()) {
            stream_output_->Write(frame.pixels.data(), frame.width, frame.height, frame.stride, frame.pts);
        }
    }

    return VSD_OK;
}

const std::string& Session::GetConfigPath() const {
    return config_path_;
}

vsd_mode_t Session::GetMode() const {
    return mode_;
}

bool Session::IsStarted() const {
    return started_;
}

void Session::WorkerMain() {
    auto next_tick = std::chrono::steady_clock::now();

    while (true) {
        std::shared_ptr<input::InputSource> input_source;
        std::shared_ptr<pipeline::ProcessingPipeline> pipeline;
        input::FrameData frame;
        EngineConfig config;

        {
            std::lock_guard<std::mutex> lock(mutex_);
            if (stop_requested_) {
                break;
            }
            input_source = input_source_;
            pipeline = pipeline_;
            config = config_;
        }

        if (input_source == nullptr || !input_source->ReadFrame(config, &frame)) {
            std::this_thread::sleep_for(std::chrono::milliseconds(50));
            continue;
        }
        if (pipeline == nullptr || !pipeline->ProcessFrame(&frame, nullptr)) {
            EmitEvent(VSD_EVENT_ERROR, "pipeline failed to process frame");
            std::this_thread::sleep_for(std::chrono::milliseconds(50));
            continue;
        }
        if (config.processing.emit_debug_events && frame.frame_index < 2) {
            EmitEvent(VSD_EVENT_PIPELINE_DEBUG, std::string("frame debug: ") + frame.debug_summary);
        }

        EmitFrame(frame);

        {
            std::lock_guard<std::mutex> lock(mutex_);
            if (stream_output_ != nullptr && stream_output_->IsOpen() && !frame.pixels.empty()) {
                if (!stream_output_->Write(frame.pixels.data(), frame.width, frame.height, frame.stride, frame.pts)) {
                    EmitEvent(VSD_EVENT_ERROR, "stream write failed: " + stream_output_->LastError());
                }
            }
        }

        const int pacing_ms =
            (config.input.use_source_timing && frame.duration_ms > 0) ? frame.duration_ms : config.pipeline.frame_interval_ms;
        next_tick += std::chrono::milliseconds(std::max(1, pacing_ms));
        std::this_thread::sleep_until(next_tick);
    }
}

void Session::EmitEvent(int event_code, const std::string& message) const {
    vsd_event_callback_t callback = nullptr;
    void* user_data = nullptr;
    {
        std::lock_guard<std::mutex> lock(mutex_);
        callback = event_callback_;
        user_data = event_user_data_;
    }

    if (callback != nullptr) {
        callback(event_code, message.c_str(), user_data);
    }
}

void Session::EmitFrame(const input::FrameData& frame) const {
    vsd_frame_callback_t callback = nullptr;
    void* user_data = nullptr;
    {
        std::lock_guard<std::mutex> lock(mutex_);
        callback = frame_callback_;
        user_data = frame_user_data_;
    }

    if (callback != nullptr && !frame.pixels.empty()) {
        callback(frame.pixels.data(), frame.width, frame.height, frame.stride, frame.pts, user_data);
    }
}

void Session::CloseUnlocked() {
    input_source_.reset();
    pipeline_.reset();
    if (stream_output_) {
        stream_output_->Close();
        stream_output_.reset();
    }
}

}  // namespace vsd
