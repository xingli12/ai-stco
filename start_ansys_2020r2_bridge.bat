@echo off
chcp 65001 >nul
setlocal

echo ============================================================================
echo   Ansys 2020 R2 人机共建非阻塞通信桥启动器 (Workbench GUI + TCP Bridge)
echo ============================================================================

REM 按优先级探测 RunWB2.exe：AWP_ROOT202 -> D:\ProgramData\ANSYS Inc\v202 -> C:\Program Files\ANSYS Inc\v202
set "RUNWB2="
if defined AWP_ROOT202 (
    if exist "%AWP_ROOT202%\Framework\bin\Win64\RunWB2.exe" (
        set "RUNWB2=%AWP_ROOT202%\Framework\bin\Win64\RunWB2.exe"
    )
)
if not defined RUNWB2 (
    if exist "D:\ProgramData\ANSYS Inc\v202\Framework\bin\Win64\RunWB2.exe" (
        set "RUNWB2=D:\ProgramData\ANSYS Inc\v202\Framework\bin\Win64\RunWB2.exe"
    )
)
if not defined RUNWB2 (
    if exist "C:\Program Files\ANSYS Inc\v202\Framework\bin\Win64\RunWB2.exe" (
        set "RUNWB2=C:\Program Files\ANSYS Inc\v202\Framework\bin\Win64\RunWB2.exe"
    )
)

if not defined RUNWB2 (
    echo [错误] 未找到 Ansys 2020 R2 RunWB2.exe。
    echo 请设置环境变量 AWP_ROOT202 或检查安装路径。
    pause
    exit /b 1
)

if not defined ANSYS_BRIDGE_PORT set "ANSYS_BRIDGE_PORT=18080"
set "BRIDGE_SCRIPT=%~dp0ansys_bridge\bridge_server.wbjn"

echo [启动] RunWB2 路径 : "%RUNWB2%"
echo [脚本] Bridge 脚本 : "%BRIDGE_SCRIPT%"
echo [端口] 监听端口    : %ANSYS_BRIDGE_PORT%
echo.
echo 正在以交互式 GUI 模式 (-I) 启动 Ansys Workbench 2020 R2...
"%RUNWB2%" -I -R "%BRIDGE_SCRIPT%"
