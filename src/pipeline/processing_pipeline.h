#ifndef VSD_PIPELINE_PROCESSING_PIPELINE_H
#define VSD_PIPELINE_PROCESSING_PIPELINE_H

#include <memory>
#include <string>
#include <vector>

#include "core/config.h"
#include "input/input_source.h"

namespace vsd::pipeline {

class FrameProcessor {
public:
    virtual ~FrameProcessor() = default;

    virtual const char* name() const = 0;
    virtual bool Process(const EngineConfig& config, input::FrameData* frame, std::string* out_note) = 0;
};

class ProcessingPipeline {
public:
    explicit ProcessingPipeline(EngineConfig config);
    ~ProcessingPipeline();

    bool Open(std::string* out_error);
    void Close();
    bool ProcessFrame(input::FrameData* frame, std::string* out_summary);
    std::string Describe() const;

private:
    EngineConfig config_;
    bool opened_;
    std::vector<std::unique_ptr<FrameProcessor>> processors_;
};

std::shared_ptr<ProcessingPipeline> CreateProcessingPipeline(const EngineConfig& config);

}  // namespace vsd::pipeline

#endif
