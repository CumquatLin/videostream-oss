#ifndef VSD_OUTPUT_STREAM_OUTPUT_H
#define VSD_OUTPUT_STREAM_OUTPUT_H

#include <memory>
#include <string>

namespace vsd::output {

class StreamOutput {
public:
    struct Config {
        std::string url;
        std::string codec = "libx264";
        std::string preset = "veryfast";
        int bitrate = 4000000;
        int gop = 50;
        int width = 0;
        int height = 0;
        double fps = 25.0;
    };

    StreamOutput();
    ~StreamOutput();

    StreamOutput(const StreamOutput&) = delete;
    StreamOutput& operator=(const StreamOutput&) = delete;

    bool Open(const Config& config, std::string* out_error);
    void Close();
    bool IsOpen() const;

    bool Write(const unsigned char* bgr_data, int width, int height, int stride, long long pts);

    const std::string& GetUrl() const;
    const std::string& LastError() const;

private:
    struct Impl;
    std::unique_ptr<Impl> impl_;
};

}  // namespace vsd::output

#endif
