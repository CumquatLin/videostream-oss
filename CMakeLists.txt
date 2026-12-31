cmake_minimum_required(VERSION 3.16)

project(videostream_dll_demo VERSION 0.1.0 LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)

option(VSD_ENABLE_FFMPEG "Enable the FFmpeg file decoder backend skeleton" OFF)
option(VSD_ENABLE_PYTHON_BRIDGE "Enable Python bridge processor via pybind11" OFF)

add_library(vsd_demo SHARED
    src/api/vsd_api.cpp
    src/core/config.cpp
    src/input/file_decoder.cpp
    src/input/rtsp_decoder.cpp
    src/core/session.cpp
    src/input/input_source.cpp
    src/pipeline/processing_pipeline.cpp
    src/output/stream_output.cpp
)

target_include_directories(vsd_demo
    PUBLIC
        ${CMAKE_CURRENT_SOURCE_DIR}/include
    PRIVATE
        ${CMAKE_CURRENT_SOURCE_DIR}/src
)

target_compile_definitions(vsd_demo
    PRIVATE
        VSD_BUILD_DLL
)

if(VSD_ENABLE_FFMPEG)
    target_compile_definitions(vsd_demo PRIVATE VSD_ENABLE_FFMPEG)
    find_package(PkgConfig REQUIRED)
    pkg_check_modules(VSD_FFMPEG REQUIRED IMPORTED_TARGET libavformat libavcodec libswscale libavutil)
    target_link_libraries(vsd_demo PRIVATE PkgConfig::VSD_FFMPEG)
endif()

if(VSD_ENABLE_PYTHON_BRIDGE)
    find_package(pybind11 REQUIRED)
    target_compile_definitions(vsd_demo PRIVATE VSD_ENABLE_PYTHON_BRIDGE)
    target_link_libraries(vsd_demo PRIVATE pybind11::embed)
    target_sources(vsd_demo PRIVATE
        src/pipeline/python_bridge_processor.cpp
    )
endif()

if(MSVC)
    target_compile_options(vsd_demo PRIVATE /W4 /EHsc)
else()
    target_compile_options(vsd_demo PRIVATE -Wall -Wextra -Wpedantic)
endif()

add_executable(vsd_demo_console
    samples/demo_console/main.cpp
)

target_link_libraries(vsd_demo_console
    PRIVATE
        vsd_demo
)

target_include_directories(vsd_demo_console
    PRIVATE
        ${CMAKE_CURRENT_SOURCE_DIR}/include
)

target_compile_definitions(vsd_demo_console
    PRIVATE
        VSD_SOURCE_DIR="${CMAKE_CURRENT_SOURCE_DIR}"
)

if(MSVC)
    target_compile_options(vsd_demo_console PRIVATE /W4 /EHsc)
else()
    target_compile_options(vsd_demo_console PRIVATE -Wall -Wextra -Wpedantic)
endif()

include(CTest)
if(BUILD_TESTING)
    add_test(NAME console_callbacks COMMAND vsd_demo_console)
    set_tests_properties(console_callbacks PROPERTIES
        WORKING_DIRECTORY "${CMAKE_CURRENT_SOURCE_DIR}"
        PASS_REGULAR_EXPRESSION "demo completed with frames=[1-9][0-9]*"
        TIMEOUT 30
    )
endif()
