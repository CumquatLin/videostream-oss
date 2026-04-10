#ifndef VSD_CORE_SESSION_H
#define VSD_CORE_SESSION_H

#include <memory>
#include <mutex>
#include <string>
#include <thread>

#include "core/config.h"
#include "input/input_source.h"
#include "pipeline/processing_pipeline.h"
#include "vsd_api.h"

namespace vsd {

class Session {
public:
    explicit Session(std::string config_path);
    ~Session();

    vsd_status_t Start();
    vsd_status_t Stop();
    vsd_status_t ReloadConfig(const char* config_path);
    vsd_status_t SetFrameCallback(vsd_frame_callback_t cb, void* user_data);
    vsd_status_t SetEventCallback(vsd_event_callback_t cb, void* user_data);
    vsd_status_t SwitchMode(int mode);

    const std::string& GetConfigPath() const;
    vsd_mode_t GetMode() const;
    bool IsStarted() const;

private:
    void WorkerMain();
    void EmitEvent(int event_code, const std::string& message) const;
    void EmitFrame(const input::FrameData& frame) const;
    void CloseUnlocked();

    mutable std::mutex mutex_;
    std::string config_path_;
    EngineConfig config_;
    vsd_mode_t mode_;
    bool started_;
    bool stop_requested_;
    vsd_frame_callback_t frame_callback_;
    void* frame_user_data_;
    vsd_event_callback_t event_callback_;
    void* event_user_data_;
    std::shared_ptr<input::InputSource> input_source_;
    std::shared_ptr<pipeline::ProcessingPipeline> pipeline_;
    std::thread worker_thread_;
};

}  // namespace vsd

#endif
