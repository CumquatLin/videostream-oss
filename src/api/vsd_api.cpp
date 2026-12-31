#include "vsd_api.h"

#include <cstring>
#include <memory>
#include <new>

#include "core/session.h"

namespace {

constexpr const char* kVersion = "vsd_demo 0.1.0";

vsd::Session* ToSession(vsd_handle_t handle) {
    return static_cast<vsd::Session*>(handle);
}

}  // namespace

vsd_status_t vsd_create(const char* config_path, vsd_handle_t* out_handle) {
    if (config_path == nullptr || out_handle == nullptr) {
        return VSD_ERR_INVALID_ARG;
    }

    try {
        auto session = std::make_unique<vsd::Session>(config_path);
        *out_handle = static_cast<vsd_handle_t>(session.release());
        return VSD_OK;
    } catch (const std::bad_alloc&) {
        return VSD_ERR_RUNTIME;
    } catch (...) {
        return VSD_ERR_RUNTIME;
    }
}

vsd_status_t vsd_start(vsd_handle_t handle) {
    if (handle == nullptr) {
        return VSD_ERR_INVALID_ARG;
    }

    return ToSession(handle)->Start();
}

vsd_status_t vsd_stop(vsd_handle_t handle) {
    if (handle == nullptr) {
        return VSD_ERR_INVALID_ARG;
    }

    return ToSession(handle)->Stop();
}

vsd_status_t vsd_destroy(vsd_handle_t handle) {
    if (handle == nullptr) {
        return VSD_ERR_INVALID_ARG;
    }

    delete ToSession(handle);
    return VSD_OK;
}

vsd_status_t vsd_reload_config(vsd_handle_t handle, const char* config_path) {
    if (handle == nullptr) {
        return VSD_ERR_INVALID_ARG;
    }

    return ToSession(handle)->ReloadConfig(config_path);
}

vsd_status_t vsd_set_frame_callback(vsd_handle_t handle, vsd_frame_callback_t cb, void* user_data) {
    if (handle == nullptr) {
        return VSD_ERR_INVALID_ARG;
    }

    return ToSession(handle)->SetFrameCallback(cb, user_data);
}

vsd_status_t vsd_set_event_callback(vsd_handle_t handle, vsd_event_callback_t cb, void* user_data) {
    if (handle == nullptr) {
        return VSD_ERR_INVALID_ARG;
    }

    return ToSession(handle)->SetEventCallback(cb, user_data);
}

vsd_status_t vsd_switch_mode(vsd_handle_t handle, int mode) {
    if (handle == nullptr) {
        return VSD_ERR_INVALID_ARG;
    }

    return ToSession(handle)->SwitchMode(mode);
}

vsd_status_t vsd_get_version(char* buffer, int buffer_len) {
    if (buffer == nullptr || buffer_len <= 0) {
        return VSD_ERR_INVALID_ARG;
    }

    const auto required = static_cast<int>(std::strlen(kVersion)) + 1;
    if (buffer_len < required) {
        return VSD_ERR_INVALID_ARG;
    }

    std::memcpy(buffer, kVersion, static_cast<std::size_t>(required));
    return VSD_OK;
}

vsd_status_t vsd_set_output(vsd_handle_t handle, const char* stream_url) {
    if (handle == nullptr) {
        return VSD_ERR_INVALID_ARG;
    }

    return ToSession(handle)->SetOutput(stream_url);
}

vsd_status_t vsd_push_frame(
    vsd_handle_t handle,
    const unsigned char* data,
    int width,
    int height,
    int stride,
    long long pts
) {
    if (handle == nullptr) {
        return VSD_ERR_INVALID_ARG;
    }

    return ToSession(handle)->PushFrame(data, width, height, stride, pts);
}
