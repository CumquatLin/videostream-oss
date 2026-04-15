#include "pipeline/python_bridge_processor.h"

#include <algorithm>
#include <stdexcept>

// pybind11 headers — only needed in this .cpp to avoid leaking pybind11 into other TUs
#include <pybind11/embed.h>      // Py_Initialize / Py_Finalize
#include <pybind11/numpy.h>     // py::array_t
#include <pybind11/pybind11.h>

namespace py = pybind11;

namespace vsd::pipeline {

struct PythonBridgeProcessor::Impl {
    bool python_initialized = false;
    py::module_ vsd_module;
    py::object pipeline_factory;   // VideoPrivacyPipeline class
    py::object pipeline_instance;  // Running pipeline instance
    py::object ocr_engine;         // Cached reference to _ocr
    py::object classifier;         // Cached reference to _classifier
    py::object tracker;            // Cached reference to _tracker
    py::object renderer;           // Cached reference to _renderer
    std::string last_error;
};

PythonBridgeProcessor::PythonBridgeProcessor(const std::string& python_config_path)
    : config_path_(python_config_path), impl_(std::make_unique<Impl>()) {}

PythonBridgeProcessor::~PythonBridgeProcessor() {
    // Release Python objects before interpreter shutdown
    if (impl_) {
        try {
            py::gil_scoped_acquire gil;
            impl_->renderer = py::object();
            impl_->tracker = py::object();
            impl_->classifier = py::object();
            impl_->ocr_engine = py::object();
            impl_->pipeline_instance = py::object();
            impl_->pipeline_factory = py::object();
            impl_->vsd_module = py::module_();
        } catch (...) {
            // Suppress exceptions during destruction
        }
    }
}

const char* PythonBridgeProcessor::name() const {
    return "python_bridge";
}

bool PythonBridgeProcessor::Process(const EngineConfig&, input::FrameData* frame, std::string* out_note) {
    if (frame == nullptr || frame->pixels.empty()) {
        return false;
    }

    try {
        py::gil_scoped_acquire gil;

        // Lazy-initialize Python interpreter on first call
        if (!impl_->python_initialized) {
            if (!Py_IsInitialized()) {
                py::initialize_interpreter();
            }
            impl_->python_initialized = true;

            // Import the Python pipeline module
            impl_->vsd_module = py::module_::import("vsd_oss.pipeline");
            impl_->pipeline_factory = impl_->vsd_module.attr("VideoPrivacyPipeline");

            // Import config loader and build PipelineConfig
            py::module_ config_mod = py::module_::import("vsd_oss.config");
            py::object pipeline_config = config_mod.attr("load_config")(config_path_);

            // Create pipeline instance
            impl_->pipeline_instance = impl_->pipeline_factory(pipeline_config);

            // Cache sub-engine references for performance
            impl_->ocr_engine = impl_->pipeline_instance.attr("_ocr");
            impl_->classifier = impl_->pipeline_instance.attr("_classifier");
            impl_->tracker = impl_->pipeline_instance.attr("_tracker");
            impl_->renderer = impl_->pipeline_instance.attr("_renderer");
        }

        // Convert FrameData.pixels (BGR vector) to numpy array with shape (H, W, 3)
        py::array_t<unsigned char> np_frame(
            {frame->height, frame->width, 3},           // shape
            {frame->stride, 3, 1},                      // strides (in bytes)
            frame->pixels.data()                        // data pointer
        );

        // Step 1: OCR recognition
        py::object ocr_results = impl_->ocr_engine.attr("recognize")(np_frame);

        // Step 2: PII classification
        py::object classified = impl_->classifier.attr("classify_regions")(ocr_results);

        // Step 3: Tracking update
        py::object tracked = impl_->tracker.attr("update")(classified);

        // Step 4: Mask rendering (in-place on np_frame)
        py::object rendered = impl_->renderer.attr("apply")(np_frame, tracked);

        // Copy modified pixel data back to FrameData
        auto buf = rendered.cast<py::array>().request();
        auto* ptr = static_cast<unsigned char*>(buf.ptr);
        std::copy(ptr, ptr + frame->pixels.size(), frame->pixels.begin());

        // Build summary note
        int detection_count = classified.attr("__len__")().cast<int>();
        int tracked_count = tracked.attr("__len__")().cast<int>();
        if (out_note != nullptr) {
            *out_note = "python: " + std::to_string(detection_count) + " detected, "
                      + std::to_string(tracked_count) + " tracked, rendered";
        }
        return true;

    } catch (const py::error_already_set& e) {
        impl_->last_error = e.what();
        if (out_note != nullptr) {
            *out_note = "python_bridge error: " + impl_->last_error;
        }
        return false;
    } catch (const std::exception& e) {
        impl_->last_error = e.what();
        if (out_note != nullptr) {
            *out_note = "python_bridge error: " + impl_->last_error;
        }
        return false;
    }
}

}  // namespace vsd::pipeline
