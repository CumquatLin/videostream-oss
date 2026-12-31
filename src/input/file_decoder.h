#ifndef VSD_INPUT_FILE_DECODER_H
#define VSD_INPUT_FILE_DECODER_H

#include <memory>
#include <string>

#include "core/config.h"
#include "input/input_source.h"

namespace vsd::input {

class FileDecoder {
public:
    virtual ~FileDecoder() = default;

    virtual bool Open(std::string* out_error) = 0;
    virtual void Close() = 0;
    virtual const char* backend_name() const = 0;
    virtual std::string Describe() const = 0;
    virtual bool ReadFrame(const EngineConfig& config, int frame_index, FrameData* out_frame) = 0;
};

std::unique_ptr<FileDecoder> CreateFileDecoder(const std::string& path);

}  // namespace vsd::input

#endif
