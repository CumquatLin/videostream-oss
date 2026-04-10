@echo off
chcp 65001 >nul
setlocal enabledelayedexpansion

:: ============================================================
::  VSD 视频隐私遮盖系统 — Windows 一键打包脚本
::  在 Windows 电脑上以管理员身份运行此脚本
:: ============================================================

echo.
echo  ╔══════════════════════════════════════════════════╗
echo  ║   VSD 视频隐私遮盖系统 — Windows 打包工具      ║
echo  ║   有效期至 2026-04-13                          ║
echo  ╚══════════════════════════════════════════════════╝
echo.

:: ---------- 1. 环境检查 ----------
echo [1/7] 检查环境...

where python >nul 2>&1
if %errorlevel% neq 0 (
    echo [错误] 未找到 Python。请安装 Python 3.10-3.12: https://www.python.org/downloads/
    echo         安装时勾选 "Add Python to PATH"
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
    echo         建议安装: https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip
    echo         将 ffmpeg.exe 放到 PATH 中
)

:: ---------- 2. 创建虚拟环境 ----------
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

:: ---------- 3. 安装依赖 ----------
echo.
echo [3/7] 安装 Python 依赖...
pip install --upgrade pip -q
pip install -r requirements-oss.txt -q
pip install pyinstaller -q

if %errorlevel% neq 0 (
    echo [错误] 依赖安装失败
    pause
    exit /b 1
)

:: ---------- 4. 下载 OCR 模型 ----------
echo.
echo [4/7] 下载 OCR 模型（首次较慢，约 200MB）...
python -c "
from vsd_oss.ocr_engine import PaddleOcrEngine
from vsd_oss.config import load_config
cfg = load_config('config/open_source_pipeline.json')
engine = PaddleOcrEngine(cfg.ocr)
engine.prepare()
print('PaddleOCR 模型就绪')
" 2>nul
if %errorlevel% neq 0 (
    echo [警告] PaddleOCR 模型下载失败，将在运行时自动下载
)

if not exist ".model-cache\cnocr" (
    echo 下载 CnOCR 模型...
    python -c "
import cnocr
cnocr.CnOcr(det_model_name='ch_PP-OCRv5_det', rec_model_name='densenet_lite_136-gru')
print('CnOCR 模型就绪')
" 2>nul
    if %errorlevel% neq 0 (
        echo [警告] CnOCR 模型下载失败，将在运行时自动下载
    )
)

:: ---------- 5. 编译 C++ DLL（可选） ----------
echo.
echo [5/7] 编译 C++ DLL...
set BUILD_DLL=0
where cmake >nul 2>&1
if %errorlevel% equ 0 (
    if exist "CMakeLists.txt" (
        echo 检测到 CMake，尝试编译 C++ DLL...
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

:: ---------- 6. PyInstaller 打包 ----------
echo.
echo [6/7] PyInstaller 打包中（可能需要 5-10 分钟）...
pyinstaller scripts\vsd_desktop.spec --clean --noconfirm

if %errorlevel% neq 0 (
    echo [错误] PyInstaller 打包失败
    pause
    exit /b 1
)

:: ---------- 7. 组装交付包 ----------
echo.
echo [7/7] 组装交付包...

set DIST_DIR=dist\VSD-Demo
set DELIVER_DIR=VSD视频隐私遮盖系统_Demo

:: 复制 PyInstaller 输出
xcopy "dist\VSD视频隐私遮盖系统" "%DELIVER_DIR%\" /E /I /Y /Q >nul

:: 复制额外文件
copy "README.md" "%DELIVER_DIR%\" >nul 2>&1
xcopy "docs" "%DELIVER_DIR%\docs\" /E /I /Y /Q >nul 2>&1
xcopy "config" "%DELIVER_DIR%\config\" /E /I /Y /Q >nul 2>&1

:: 复制 C++ DLL（如果编译成功）
if %BUILD_DLL% equ 1 (
    if exist "build_manual\Release\vsd_demo.dll" (
        mkdir "%DELIVER_DIR%dll" 2>nul
        copy "build_manual\Release\vsd_demo.dll" "%DELIVER_DIR%dll\" >nul
        copy "include\vsd_api.h" "%DELIVER_DIR%dll\" >nul
    )
)

:: 创建启动脚本
(
echo @echo off
echo chcp 65001 ^>nul
echo cd /d "%%~dp0"
echo start "" "VSD视频隐私遮盖系统.exe"
) > "%DELIVER_DIR%\启动.bat"

:: 创建清理脚本
(
echo @echo off
echo echo 正在清理缓存...
echo rmdir /s /q __pycache__ 2^>nul
echo rmdir /s /q .venv-build 2^>nul
echo rmdir /s /q build 2^>nul
echo rmdir /s /q dist 2^>nul
echo del /q *.spec 2^>nul
echo echo 清理完成
) > "清理打包缓存.bat"

:: 压缩
echo.
echo 压缩交付包...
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
echo  ║   交付目录: %DELIVER_DIR%   ║
echo  ╚══════════════════════════════════════════════════╝
echo.
echo  使用方式:
echo    1. 将整个 %DELIVER_DIR% 文件夹复制到目标 Windows 电脑
echo    2. 双击 "启动.bat" 运行桌面应用
echo    3. 或直接双击 "VSD视频隐私遮盖系统.exe"
echo.
pause
