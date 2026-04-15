#ifndef VSD_API_H
#define VSD_API_H

#ifdef _WIN32
#if defined(VSD_BUILD_DLL)
#define VSD_API __declspec(dllexport)
#elif defined(VSD_USE_DLL)
#define VSD_API __declspec(dllimport)
#else
#define VSD_API
#endif
#else
#define VSD_API
#endif

#ifdef __cplusplus
extern "C" {
#endif

typedef void* vsd_handle_t;

typedef enum vsd_status_t {
    VSD_OK = 0,
    VSD_ERR_INVALID_ARG = 1,
    VSD_ERR_NOT_READY = 2,
    VSD_ERR_RUNTIME = 3,
    VSD_ERR_IO = 4
} vsd_status_t;

typedef enum vsd_mode_t {
    VSD_MODE_FAST = 0,
    VSD_MODE_ENHANCED = 1,
    VSD_MODE_COMBINED = 2
} vsd_mode_t;

typedef enum vsd_event_code_t {
    VSD_EVENT_ERROR = 9000,
    VSD_EVENT_CREATED = 1000,
    VSD_EVENT_STARTED = 1001,
    VSD_EVENT_STOPPED = 1002,
    VSD_EVENT_CONFIG_RELOADED = 1003,
    VSD_EVENT_MODE_CHANGED = 1004,
    VSD_EVENT_PIPELINE_READY = 1100,
    VSD_EVENT_PIPELINE_DEBUG = 1101
} vsd_event_code_t;

typedef void (*vsd_frame_callback_t)(
    const unsigned char* data,
    int width,
    int height,
    int stride,
    long long pts,
    void* user_data
);

typedef void (*vsd_event_callback_t)(
    int event_code,
    const char* message,
    void* user_data
);

VSD_API vsd_status_t vsd_create(const char* config_path, vsd_handle_t* out_handle);
VSD_API vsd_status_t vsd_start(vsd_handle_t handle);
VSD_API vsd_status_t vsd_stop(vsd_handle_t handle);
VSD_API vsd_status_t vsd_destroy(vsd_handle_t handle);
VSD_API vsd_status_t vsd_reload_config(vsd_handle_t handle, const char* config_path);
VSD_API vsd_status_t vsd_set_frame_callback(vsd_handle_t handle, vsd_frame_callback_t cb, void* user_data);
VSD_API vsd_status_t vsd_set_event_callback(vsd_handle_t handle, vsd_event_callback_t cb, void* user_data);
VSD_API vsd_status_t vsd_switch_mode(vsd_handle_t handle, int mode);
VSD_API vsd_status_t vsd_get_version(char* buffer, int buffer_len);
VSD_API vsd_status_t vsd_set_output(vsd_handle_t handle, const char* stream_url);
VSD_API vsd_status_t vsd_push_frame(
    vsd_handle_t handle,
    const unsigned char* data,
    int width,
    int height,
    int stride,
    long long pts
);

#ifdef __cplusplus
}
#endif

#endif
