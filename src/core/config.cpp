#include "core/config.h"

#include <cctype>
#include <fstream>
#include <sstream>
#include <string>

namespace vsd {

namespace {

bool ReadFile(const std::string& path, std::string* out_contents) {
    std::ifstream input(path);
    if (!input.is_open()) {
        return false;
    }

    std::ostringstream buffer;
    buffer << input.rdbuf();
    *out_contents = buffer.str();
    return true;
}

std::size_t SkipWhitespace(const std::string& text, std::size_t pos) {
    while (pos < text.size() && std::isspace(static_cast<unsigned char>(text[pos])) != 0) {
        ++pos;
    }
    return pos;
}

bool ExtractObject(const std::string& json, const std::string& key, std::string* out_object) {
    const std::string key_token = "\"" + key + "\"";
    const std::size_t key_pos = json.find(key_token);
    if (key_pos == std::string::npos) {
        return false;
    }

    std::size_t pos = json.find(':', key_pos + key_token.size());
    if (pos == std::string::npos) {
        return false;
    }
    pos = SkipWhitespace(json, pos + 1);
    if (pos >= json.size() || json[pos] != '{') {
        return false;
    }

    int depth = 0;
    bool in_string = false;
    bool escaping = false;
    const std::size_t object_start = pos;

    for (; pos < json.size(); ++pos) {
        const char ch = json[pos];
        if (in_string) {
            if (escaping) {
                escaping = false;
            } else if (ch == '\\') {
                escaping = true;
            } else if (ch == '"') {
                in_string = false;
            }
            continue;
        }

        if (ch == '"') {
            in_string = true;
            continue;
        }

        if (ch == '{') {
            ++depth;
        } else if (ch == '}') {
            --depth;
            if (depth == 0) {
                *out_object = json.substr(object_start, pos - object_start + 1);
                return true;
            }
        }
    }

    return false;
}

bool ExtractStringValue(const std::string& json, const std::string& key, std::string* out_value) {
    const std::string key_token = "\"" + key + "\"";
    const std::size_t key_pos = json.find(key_token);
    if (key_pos == std::string::npos) {
        return false;
    }

    std::size_t pos = json.find(':', key_pos + key_token.size());
    if (pos == std::string::npos) {
        return false;
    }
    pos = SkipWhitespace(json, pos + 1);
    if (pos >= json.size() || json[pos] != '"') {
        return false;
    }

    ++pos;
    const std::size_t value_start = pos;
    while (pos < json.size()) {
        if (json[pos] == '"' && json[pos - 1] != '\\') {
            *out_value = json.substr(value_start, pos - value_start);
            return true;
        }
        ++pos;
    }

    return false;
}

bool ExtractIntValue(const std::string& json, const std::string& key, int* out_value) {
    const std::string key_token = "\"" + key + "\"";
    const std::size_t key_pos = json.find(key_token);
    if (key_pos == std::string::npos) {
        return false;
    }

    std::size_t pos = json.find(':', key_pos + key_token.size());
    if (pos == std::string::npos) {
        return false;
    }
    pos = SkipWhitespace(json, pos + 1);
    const std::size_t value_start = pos;

    if (pos < json.size() && (json[pos] == '-' || std::isdigit(static_cast<unsigned char>(json[pos])) != 0)) {
        ++pos;
        while (pos < json.size() && std::isdigit(static_cast<unsigned char>(json[pos])) != 0) {
            ++pos;
        }
        *out_value = std::stoi(json.substr(value_start, pos - value_start));
        return true;
    }

    return false;
}

bool ExtractBoolValue(const std::string& json, const std::string& key, bool* out_value) {
    const std::string key_token = "\"" + key + "\"";
    const std::size_t key_pos = json.find(key_token);
    if (key_pos == std::string::npos) {
        return false;
    }

    std::size_t pos = json.find(':', key_pos + key_token.size());
    if (pos == std::string::npos) {
        return false;
    }
    pos = SkipWhitespace(json, pos + 1);

    if (json.compare(pos, 4, "true") == 0) {
        *out_value = true;
        return true;
    }
    if (json.compare(pos, 5, "false") == 0) {
        *out_value = false;
        return true;
    }

    return false;
}

InputType ParseInputType(const std::string& value) {
    if (value == "capture") {
        return InputType::kCapture;
    }
    if (value == "rtsp") {
        return InputType::kRtsp;
    }
    return InputType::kFile;
}

vsd_mode_t ParseMode(const std::string& value) {
    if (value == "combined") {
        return VSD_MODE_COMBINED;
    }
    if (value == "enhanced") {
        return VSD_MODE_ENHANCED;
    }
    return VSD_MODE_FAST;
}

}  // namespace

vsd_status_t LoadConfigFromFile(const std::string& path, EngineConfig* out_config, std::string* out_error) {
    if (out_config == nullptr) {
        if (out_error != nullptr) {
            *out_error = "output config pointer is null";
        }
        return VSD_ERR_INVALID_ARG;
    }

    EngineConfig config;
    std::string contents;
    if (!ReadFile(path, &contents)) {
        if (out_error != nullptr) {
            *out_error = "failed to open config file: " + path;
        }
        return VSD_ERR_IO;
    }

    std::string mode_value;
    if (ExtractStringValue(contents, "mode", &mode_value)) {
        config.mode = ParseMode(mode_value);
    }

    std::string input_object;
    if (ExtractObject(contents, "input", &input_object)) {
        std::string type_value;
        if (ExtractStringValue(input_object, "type", &type_value)) {
            config.input.type = ParseInputType(type_value);
        }
        ExtractStringValue(input_object, "url", &config.input.url);
        ExtractBoolValue(input_object, "loop_enabled", &config.input.loop_enabled);
        ExtractBoolValue(input_object, "use_source_timing", &config.input.use_source_timing);
        ExtractStringValue(input_object, "rtsp_transport", &config.input.rtsp_transport);
        ExtractIntValue(input_object, "reconnect_delay_ms", &config.input.reconnect_delay_ms);
    }

    std::string pipeline_object;
    if (ExtractObject(contents, "pipeline", &pipeline_object)) {
        ExtractIntValue(pipeline_object, "queue_size", &config.pipeline.queue_size);
        ExtractIntValue(pipeline_object, "width", &config.pipeline.width);
        ExtractIntValue(pipeline_object, "height", &config.pipeline.height);
        ExtractIntValue(pipeline_object, "frame_interval_ms", &config.pipeline.frame_interval_ms);
    }

    std::string processing_object;
    if (ExtractObject(contents, "processing", &processing_object)) {
        ExtractBoolValue(processing_object, "enable_ocr_stub", &config.processing.enable_ocr_stub);
        ExtractBoolValue(processing_object, "enable_temporal_stub", &config.processing.enable_temporal_stub);
        ExtractBoolValue(processing_object, "enable_mask_stub", &config.processing.enable_mask_stub);
        ExtractBoolValue(processing_object, "emit_debug_events", &config.processing.emit_debug_events);
        ExtractBoolValue(processing_object, "enable_python_bridge", &config.processing.enable_python_bridge);
        ExtractStringValue(processing_object, "python_config_path", &config.processing.python_config_path);
    }

    std::string output_object;
    if (ExtractObject(contents, "output", &output_object)) {
        ExtractBoolValue(output_object, "enable_stream", &config.output.enable_stream);
        ExtractStringValue(output_object, "stream_url", &config.output.stream_url);
        ExtractStringValue(output_object, "codec", &config.output.codec);
        ExtractStringValue(output_object, "preset", &config.output.preset);
        ExtractIntValue(output_object, "bitrate", &config.output.bitrate);
        ExtractIntValue(output_object, "gop", &config.output.gop);
    }

    if (config.pipeline.queue_size <= 0) {
        config.pipeline.queue_size = 4;
    }
    if (config.pipeline.width <= 0) {
        config.pipeline.width = 640;
    }
    if (config.pipeline.height <= 0) {
        config.pipeline.height = 360;
    }
    if (config.pipeline.frame_interval_ms <= 0) {
        config.pipeline.frame_interval_ms = 200;
    }
    if (config.input.reconnect_delay_ms < 0) {
        config.input.reconnect_delay_ms = 1000;
    }

    *out_config = config;
    if (out_error != nullptr) {
        out_error->clear();
    }
    return VSD_OK;
}

const char* InputTypeToString(InputType input_type) {
    switch (input_type) {
        case InputType::kCapture:
            return "capture";
        case InputType::kRtsp:
            return "rtsp";
        case InputType::kFile:
            return "file";
    }

    return "unknown";
}

}  // namespace vsd
