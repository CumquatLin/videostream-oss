#ifndef VSD_CORE_CONFIG_H
#define VSD_CORE_CONFIG_H

#include <string>

#include "vsd_api.h"

namespace vsd {

enum class InputType {
    kCapture,
    kRtsp,
    kFile
};

struct InputConfig {
    InputType type = InputType::kFile;
    std::string url;
    bool loop_enabled = true;
    bool use_source_timing = true;
    std::string rtsp_transport = "tcp";
    int reconnect_delay_ms = 1000;
};

struct PipelineConfig {
    int queue_size = 4;
    int width = 640;
    int height = 360;
    int frame_interval_ms = 200;
};

struct ProcessingConfig {
    bool enable_ocr_stub = true;
    bool enable_temporal_stub = true;
    bool enable_mask_stub = true;
    bool emit_debug_events = true;
    bool enable_python_bridge = false;       // Use Python engine instead of stubs
    std::string python_config_path;          // Path to Python JSON config
};

struct OutputConfig {
    bool enable_stream = false;
    std::string stream_url;
    std::string codec = "libx264";
    std::string preset = "veryfast";
    int bitrate = 4000000;
    int gop = 50;
};

struct EngineConfig {
    vsd_mode_t mode = VSD_MODE_FAST;
    InputConfig input;
    PipelineConfig pipeline;
    ProcessingConfig processing;
    OutputConfig output;
};

vsd_status_t LoadConfigFromFile(const std::string& path, EngineConfig* out_config, std::string* out_error);
const char* InputTypeToString(InputType input_type);

}  // namespace vsd

#endif
