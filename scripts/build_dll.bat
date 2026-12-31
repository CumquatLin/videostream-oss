@echo off
chcp 65001 >nul
setlocal

:: ============================================================
::  VSD C++ DLL 编译脚本 (Windows)
::  前置条件: Visual Studio 2019+, CMake 3.16+, Python 3.10+
:: ============================================================

echo.
echo [C++ DLL] 开始编译...

:: 检查 CMake
where cmake >nul 2>&1
if %errorlevel% neq 0 (
    echo [错误] 未找到 CMake。请安装: https://cmake.org/download/
    exit /b 1
)

:: 检查 Python
where python >nul 2>&1
if %errorlevel% neq 0 (
    echo [错误] 未找到 Python
    exit /b 1
)

:: 安装 pybind11（如果尚未安装）
pip show pybind11 >nul 2>&1
if %errorlevel% neq 0 (
    echo [C++ DLL] 安装 pybind11...
    pip install pybind11 --quiet
)

for /f "delims=" %%D in ('python -m pybind11 --cmakedir') do set "pybind11_DIR=%%D"

:: 创建构建目录
if not exist "build_dll" mkdir build_dll
cd build_dll

:: 配置（启用 Python 桥接）
echo [C++ DLL] CMake 配置...
cmake -G "Visual Studio 17 2022" -A x64 ^
    -DVSD_ENABLE_PYTHON_BRIDGE=ON ^
    -DVSD_ENABLE_FFMPEG=OFF ^
    ..

if %errorlevel% neq 0 (
    echo [C++ DLL] 尝试 Visual Studio 16 2019...
    cmake -G "Visual Studio 16 2019" -A x64 ^
        -DVSD_ENABLE_PYTHON_BRIDGE=ON ^
        -DVSD_ENABLE_FFMPEG=OFF ^
        ..
)

if %errorlevel% neq 0 (
    echo [错误] CMake 配置失败
    cd ..
    exit /b 1
)

:: 编译
echo [C++ DLL] 编译中...
cmake --build . --config Release

if %errorlevel% neq 0 (
    echo [错误] 编译失败
    cd ..
    exit /b 1
)

:: 复制产物
cd ..
if exist "build_dll\Release\vsd_demo.dll" (
    if not exist "output\dll" mkdir output\dll
    copy "build_dll\Release\vsd_demo.dll" "output\dll\" >nul
    echo [C++ DLL] 编译成功: output\dll\vsd_demo.dll
) else if exist "build_dll\vsd_demo.dll" (
    if not exist "output\dll" mkdir output\dll
    copy "build_dll\vsd_demo.dll" "output\dll\" >nul
    echo [C++ DLL] 编译成功: output\dll\vsd_demo.dll
) else (
    echo [警告] 未找到 vsd_demo.dll
    exit /b 1
)

exit /b 0
