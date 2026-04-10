#ifndef VSD_INPUT_INPUT_SOURCE_H
#define VSD_INPUT_INPUT_SOURCE_H

#include <memory>
#include <string>
#include <vector>

#include "core/config.h"

namespace vsd::input {

struct FrameData {
    int frame_index = 0;
    int width = 0;
    int height = 0;
    int stride = 0;
    long long pts = 0;
    int duration_ms = 0;
    int simulated_detection_count = 0;
    int simulated_mask_count = 0;
    std::string debug_summary;
    std::vector<unsigned char> pixels;
};

class InputSource {
public:
    virtual ~InputSource() = default;

    virtual bool Open(std::string* out_error) = 0;
    virtual void Close() = 0;
    virtual const char* name() const = 0;
    virtual std::string Describe() const = 0;
    virtual bool ReadFrame(const EngineConfig& config, FrameData* out_frame) = 0;
};

std::shared_ptr<InputSource> CreateInputSource(const EngineConfig& config);

}  // namespace vsd::input

#endif
