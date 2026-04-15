#include <filesystem>
#include <atomic>
#include <chrono>
#include <iostream>
#include <string>
#include <thread>

#include "vsd_api.h"

namespace {

std::filesystem::path ResolveConfigPath() {
    return std::filesystem::path(VSD_SOURCE_DIR) / "config" / "default.json";
}

void EventCallback(int event_code, const char* message, void* user_data) {
    const auto* tag = static_cast<const char*>(user_data);
    std::cout << "[" << tag << "] event=" << event_code << " message=" << (message != nullptr ? message : "") << std::endl;
}

void FrameCallback(const unsigned char* data, int width, int height, int stride, long long pts, void* user_data) {
    auto* frame_count = static_cast<std::atomic<int>*>(user_data);
    const int current = ++(*frame_count);
    if (current <= 5) {
        const int first_pixel = data != nullptr ? data[0] : -1;
        const int third_pixel = data != nullptr ? data[2] : -1;
        std::cout << "[frame] #" << current
                  << " size=" << width << "x" << height
                  << " stride=" << stride
                  << " pts=" << pts
                  << " first_pixel=" << first_pixel
                  << " third_pixel=" << third_pixel
                  << std::endl;
    }
}

int Check(vsd_status_t status, const std::string& action) {
    if (status != VSD_OK) {
        std::cerr << action << " failed with status=" << status << std::endl;
        return 1;
    }

    std::cout << action << " succeeded" << std::endl;
    return 0;
}

}  // namespace

int main() {
    const auto config_path = ResolveConfigPath();
    std::cout << "Using config: " << config_path.string() << std::endl;

    char version[64] = {};
    if (Check(vsd_get_version(version, sizeof(version)), "vsd_get_version") != 0) {
        return 1;
    }
    std::cout << "Library version: " << version << std::endl;

    vsd_handle_t handle = nullptr;
    std::atomic<int> frame_count{0};
    if (Check(vsd_create(config_path.string().c_str(), &handle), "vsd_create") != 0) {
        return 1;
    }

    if (Check(vsd_set_frame_callback(handle, FrameCallback, &frame_count), "vsd_set_frame_callback") != 0) {
        vsd_destroy(handle);
        return 1;
    }

    if (Check(vsd_set_event_callback(handle, EventCallback, const_cast<char*>("demo")), "vsd_set_event_callback") != 0) {
        vsd_destroy(handle);
        return 1;
    }

    if (Check(vsd_start(handle), "vsd_start") != 0) {
        vsd_destroy(handle);
        return 1;
    }

    if (Check(vsd_switch_mode(handle, VSD_MODE_ENHANCED), "vsd_switch_mode") != 0) {
        vsd_destroy(handle);
        return 1;
    }

    // Demo: set stream output (disabled by default, uncomment to test)
    // if (Check(vsd_set_output(handle, "rtmp://localhost/live/test"), "vsd_set_output") != 0) {
    //     std::cout << "note: stream output setup skipped (no RTMP server)" << std::endl;
    // }

    std::this_thread::sleep_for(std::chrono::milliseconds(750));

    // Demo: push an external frame for processing
    // Uncomment to test vsd_push_frame with real pixel data:
    // std::vector<unsigned char> test_frame(640 * 360 * 3, 128);
    // vsd_push_frame(handle, test_frame.data(), 640, 360, 640 * 3, 0);

    if (Check(vsd_reload_config(handle, config_path.string().c_str()), "vsd_reload_config") != 0) {
        vsd_destroy(handle);
        return 1;
    }

    std::this_thread::sleep_for(std::chrono::milliseconds(350));

    if (Check(vsd_stop(handle), "vsd_stop") != 0) {
        vsd_destroy(handle);
        return 1;
    }

    if (Check(vsd_destroy(handle), "vsd_destroy") != 0) {
        return 1;
    }

    std::cout << "demo completed with frames=" << frame_count.load() << std::endl;
    return 0;
}
