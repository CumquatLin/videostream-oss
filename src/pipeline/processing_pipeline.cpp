#include "pipeline/processing_pipeline.h"

#ifdef VSD_ENABLE_PYTHON_BRIDGE
#include "pipeline/python_bridge_processor.h"
#endif

#include <algorithm>
#include <sstream>
#include <utility>

namespace vsd::pipeline {

namespace {

class OcrStubProcessor final : public FrameProcessor {
public:
    const char* name() const override {
        return "ocr_stub";
    }

    bool Process(const EngineConfig&, input::FrameData* frame, std::string* out_note) override {
        if (frame == nullptr) {
            return false;
        }

        frame->simulated_detection_count = (frame->frame_index % 3) + 1;
        if (out_note != nullptr) {
            *out_note = "detected " + std::to_string(frame->simulated_detection_count) + " candidate text regions";
        }
        return true;
    }
};

class TemporalStubProcessor final : public FrameProcessor {
public:
    const char* name() const override {
        return "temporal_stub";
    }

    bool Process(const EngineConfig&, input::FrameData* frame, std::string* out_note) override {
        if (frame == nullptr) {
            return false;
        }

        if (!frame->pixels.empty()) {
            const unsigned char bias = static_cast<unsigned char>((frame->frame_index * 5) % 32);
            frame->pixels[0] = static_cast<unsigned char>(std::min(255, static_cast<int>(frame->pixels[0]) + bias));
        }
        if (out_note != nullptr) {
            *out_note = "applied temporal smoothing bias";
        }
        return true;
    }
};

class MaskStubProcessor final : public FrameProcessor {
public:
    const char* name() const override {
        return "mask_stub";
    }

    bool Process(const EngineConfig&, input::FrameData* frame, std::string* out_note) override {
        if (frame == nullptr || frame->pixels.empty()) {
            return false;
        }

        const int mask_width = std::min(frame->width, 48);
        const int mask_height = std::min(frame->height, 32);
        for (int y = 0; y < mask_height; ++y) {
            for (int x = 0; x < mask_width; ++x) {
                const std::size_t offset =
                    static_cast<std::size_t>(y) * static_cast<std::size_t>(frame->stride) + static_cast<std::size_t>(x) * 3U;
                frame->pixels[offset] = 0;
                frame->pixels[offset + 1] = 0;
                frame->pixels[offset + 2] = 255;
            }
        }

        frame->simulated_mask_count = std::max(1, frame->simulated_detection_count);
        if (out_note != nullptr) {
            *out_note = "rendered " + std::to_string(frame->simulated_mask_count) + " mask regions";
        }
        return true;
    }
};

}  // namespace

ProcessingPipeline::ProcessingPipeline(EngineConfig config)
    : config_(std::move(config)),
      opened_(false),
      processors_() {}

ProcessingPipeline::~ProcessingPipeline() {
    Close();
}

bool ProcessingPipeline::Open(std::string* out_error) {
    processors_.clear();

#ifdef VSD_ENABLE_PYTHON_BRIDGE
    if (config_.processing.enable_python_bridge) {
        // Python bridge replaces all three stubs with a single processor
        auto bridge = std::make_unique<PythonBridgeProcessor>(
            config_.processing.python_config_path.empty()
                ? "config/open_source_pipeline.json"
                : config_.processing.python_config_path);
        processors_.push_back(std::move(bridge));
    } else
#endif
    {
        // Original stub processors
        if (config_.processing.enable_ocr_stub) {
            processors_.push_back(std::make_unique<OcrStubProcessor>());
        }
        if (config_.processing.enable_temporal_stub) {
            processors_.push_back(std::make_unique<TemporalStubProcessor>());
        }
        if (config_.processing.enable_mask_stub) {
            processors_.push_back(std::make_unique<MaskStubProcessor>());
        }
    }

    opened_ = true;
    if (out_error != nullptr) {
        out_error->clear();
    }
    return true;
}

void ProcessingPipeline::Close() {
    opened_ = false;
    processors_.clear();
}

bool ProcessingPipeline::ProcessFrame(input::FrameData* frame, std::string* out_summary) {
    if (!opened_ || frame == nullptr) {
        return false;
    }

    std::ostringstream summary;
    bool first = true;
    for (const auto& processor : processors_) {
        std::string note;
        if (!processor->Process(config_, frame, &note)) {
            return false;
        }
        if (!first) {
            summary << " | ";
        }
        summary << processor->name();
        if (!note.empty()) {
            summary << ": " << note;
        }
        first = false;
    }

    frame->debug_summary = summary.str();
    if (out_summary != nullptr) {
        *out_summary = frame->debug_summary;
    }
    return true;
}

std::string ProcessingPipeline::Describe() const {
    if (processors_.empty()) {
        return "empty pipeline";
    }

    std::ostringstream description;
    for (std::size_t i = 0; i < processors_.size(); ++i) {
        if (i > 0) {
            description << " -> ";
        }
        description << processors_[i]->name();
    }
    return description.str();
}

std::shared_ptr<ProcessingPipeline> CreateProcessingPipeline(const EngineConfig& config) {
    return std::make_shared<ProcessingPipeline>(config);
}

}  // namespace vsd::pipeline
