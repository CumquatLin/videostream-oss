#ifndef VSD_PIPELINE_PYTHON_BRIDGE_PROCESSOR_H
#define VSD_PIPELINE_PYTHON_BRIDGE_PROCESSOR_H

#include <memory>
#include <string>

#include "pipeline/processing_pipeline.h"

namespace vsd::pipeline {

// A FrameProcessor that delegates all real work to the Python vsd_oss engine.
// Requires pybind11 and a correctly configured Python environment.
class PythonBridgeProcessor final : public FrameProcessor {
public:
    // config_path: path to the Python-side JSON config (e.g. open_source_pipeline.json)
    explicit PythonBridgeProcessor(const std::string& python_config_path);
    ~PythonBridgeProcessor() override;

    PythonBridgeProcessor(const PythonBridgeProcessor&) = delete;
    PythonBridgeProcessor& operator=(const PythonBridgeProcessor&) = delete;

    const char* name() const override;
    bool Process(const EngineConfig& config, input::FrameData* frame, std::string* out_note) override;

private:
    std::string config_path_;
    // Opaque pointer to hold pybind11 state (defined in .cpp to avoid leaking pybind11 headers)
    struct Impl;
    std::unique_ptr<Impl> impl_;
};

}  // namespace vsd::pipeline

#endif
