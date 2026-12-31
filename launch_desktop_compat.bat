@echo off
setlocal

set "VSD_ROOT=%~dp0"
set "PADDLE_PDX_CACHE_HOME=%VSD_ROOT%.vsd-cache\vsd-pdx-cache"
set "PADDLE_HOME=%VSD_ROOT%.vsd-cache\vsd-paddleocr-cache"
set "PADDLEOCR_HOME=%PADDLE_HOME%"
set "PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK=True"
set "PADDLE_PDX_ENABLE_MKLDNN_BYDEFAULT=False"

if not exist "%PADDLE_PDX_CACHE_HOME%" mkdir "%PADDLE_PDX_CACHE_HOME%"
if not exist "%PADDLE_HOME%" mkdir "%PADDLE_HOME%"

start "" "%VSD_ROOT%dist\VSD视频隐私遮盖系统\VSD视频隐私遮盖系统.exe"
