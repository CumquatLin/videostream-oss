@echo off
chcp 65001 >nul
setlocal enabledelayedexpansion

:: ============================================================
::  VSD 视频隐私遮盖系统 — Windows 一键打包脚本
:: ============================================================

echo.
echo  ╔══════════════════════════════════════════════════╗
echo  ║   VSD 视频隐私遮盖系统 — Windows 打包工具      ║
echo  ╚══════════════════════════════════════════════════╝
echo.

echo [1/7] 检查环境...
where python >nul 2>&1
if %errorlevel% neq 0 (
    echo [错误] 未找到 Python。请安装 Python 3.10-3.12。
    pause
    exit /b 1
)
python --version
if %errorlevel% neq 0 (
    echo [错误] Python 运行异常
    pause
    exit /b 1
)

where ffmpeg >nul 2>&1
if %errorlevel% neq 0 (
    echo [警告] 未找到 FFmpeg。推流功能将不可用。
)

echo.
echo [2/7] 创建虚拟环境...
if not exist ".venv-build" (
    python -m venv .venv-build
    if %errorlevel% neq 0 (
        echo [错误] 创建虚拟环境失败
        pause
        exit /b 1
    )
)
call .venv-build\Scripts\activate.bat

echo.
echo [3/7] 安装 Python 依赖...
pip install --upgrade pip -q
pip install -r requirements-oss.txt -q
where nvidia-smi >nul 2>&1
if %errorlevel% equ 0 (
    echo [GPU] 检测到 NVIDIA GPU，安装 Paddle GPU 运行时...
    pip uninstall -y paddlepaddle >nul 2>&1
    pip install -r requirements-paddle-gpu-cu130.txt -q
) else (
    echo [CPU] 未检测到 NVIDIA GPU，安装 Paddle CPU 运行时...
    pip install -r requirements-paddle-cpu.txt -q
)
pip install -r requirements-cnocr.txt -q
pip install pyinstaller pybind11 -q
if %errorlevel% neq 0 (
    echo [错误] 依赖安装失败
    pause
    exit /b 1
)

echo.
echo [4/7] 下载 OCR 模型...
python -c "import sys; sys.path.insert(0, 'python'); from vsd_oss.ocr_engine import PaddleOcrEngine; from vsd_oss.config import load_config; cfg = load_config('config/open_source_pipeline.json'); engine = PaddleOcrEngine(cfg.ocr); engine.prepare(); print('PaddleOCR 模型就绪')"
if %errorlevel% neq 0 (
    echo [错误] PaddleOCR 模型下载失败
    pause
    exit /b 1
)

python -c "import sys; sys.path.insert(0, 'python'); from vsd_oss.ocr_engine import PaddleOcrEngine; from vsd_oss.config import load_config; cfg = load_config('config/open_source_pipeline.json'); cfg.ocr.backend = 'cnocr'; engine = PaddleOcrEngine(cfg.ocr); engine.prepare(); print('CnOCR 模型就绪')"
if %errorlevel% neq 0 (
    echo [错误] CnOCR 模型下载失败
    pause
    exit /b 1
)

echo.
echo [5/7] 编译 C++ DLL...
set BUILD_DLL=0
where cmake >nul 2>&1
if %errorlevel% equ 0 (
    if exist "CMakeLists.txt" (
        call scripts\build_dll.bat
        if %errorlevel% equ 0 (
            set BUILD_DLL=1
            echo C++ DLL 编译成功
        ) else (
            echo [警告] C++ DLL 编译失败，Demo 将仅使用 Python 引擎
        )
    )
) else (
    echo [跳过] 未安装 CMake，跳过 C++ DLL 编译
)

echo.
echo [6/7] PyInstaller 打包中（可能需要 5-10 分钟）...
pyinstaller scripts\vsd_desktop.spec --clean --noconfirm
if %errorlevel% neq 0 (
    echo [错误] PyInstaller 打包失败
    pause
    exit /b 1
)

echo 运行 OCR 冒烟检查...
pushd "dist\VSD视频隐私遮盖系统" >nul
"VSD视频隐私遮盖系统.exe" --smoke-ocr
if %errorlevel% neq 0 (
    echo [错误] OCR 冒烟检查失败
    popd >nul
    pause
    exit /b 1
)
popd >nul

echo.
echo [7/7] 组装交付包...
set DELIVER_DIR=VSD视频隐私遮盖系统_Demo
if exist "%DELIVER_DIR%" rmdir /s /q "%DELIVER_DIR%"

xcopy "dist\VSD视频隐私遮盖系统" "%DELIVER_DIR%\" /E /I /Y /Q >nul
copy "README.md" "%DELIVER_DIR%\" >nul 2>&1
xcopy "docs" "%DELIVER_DIR%\docs\" /E /I /Y /Q >nul 2>&1
xcopy "config" "%DELIVER_DIR%\config\" /E /I /Y /Q >nul 2>&1
xcopy "samples" "%DELIVER_DIR%\samples\" /E /I /Y /Q >nul 2>&1
xcopy "%USERPROFILE%\.paddleocr" "%DELIVER_DIR%\.paddleocr\" /E /I /Y /Q >nul 2>&1
xcopy "%USERPROFILE%\.paddlex" "%DELIVER_DIR%\.paddlex\" /E /I /Y /Q >nul 2>&1
xcopy ".model-cache" "%DELIVER_DIR%\.model-cache\" /E /I /Y /Q >nul 2>&1

where ffmpeg >nul 2>&1
if %errorlevel% equ 0 (
    for /f "delims=" %%F in ('where ffmpeg') do (
        copy "%%F" "%DELIVER_DIR%\" >nul 2>&1
        goto :ffmpeg_done
    )
)
:ffmpeg_done

if %BUILD_DLL% equ 1 (
    if exist "build_manual\Release\vsd_demo.dll" (
        mkdir "%DELIVER_DIR%\dll" 2>nul
        copy "build_manual\Release\vsd_demo.dll" "%DELIVER_DIR%\dll\" >nul
        copy "include\vsd_api.h" "%DELIVER_DIR%\dll\" >nul
    )
)

(
echo @echo off
echo chcp 65001 ^>nul
echo cd /d "%%~dp0"
echo start "" "VSD视频隐私遮盖系统.exe"
) > "%DELIVER_DIR%\启动.bat"

where tar >nul 2>&1
if %errorlevel% equ 0 (
    tar -a -c -f "%DELIVER_DIR%.zip" "%DELIVER_DIR%"
    echo.
    echo  交付包: %DELIVER_DIR%.zip
) else (
    echo [提示] 未找到 tar，跳过压缩。交付目录: %DELIVER_DIR%
)

echo.
echo  ╔══════════════════════════════════════════════════╗
echo  ║   打包完成！                                    ║
echo  ║   交付目录: %DELIVER_DIR%                       ║
echo  ╚══════════════════════════════════════════════════╝
echo.
pause
