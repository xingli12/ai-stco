@echo off
chcp 65001 >nul
setlocal

echo ============================================================================
echo   Ansys 2020 R2 人机共建非阻塞通信桥启动器 v2 (Workbench GUI + TCP Bridge)
echo ============================================================================

REM 优先读取系统自动注册的 AWP_ROOT202 环境变量，否则回退默认安装目录
if defined AWP_ROOT202 (
    set "RUNWB2=%AWP_ROOT202%\Framework\bin\Win64\RunWB2.exe"
) else (
    set "RUNWB2=C:\Program Files\ANSYS Inc\v202\Framework\bin\Win64\RunWB2.exe"
)

if not exist "%RUNWB2%" (
    echo [错误] 未找到 RunWB2.exe: "%RUNWB2%"
    echo 请修改本脚本中的 RUNWB2 路径指向你的 Ansys 2020 R2 安装目录。
    pause
    exit /b 1
)

REM 默认仅绑定本机回环地址保障安全；如需跨机器局域网控制，可在运行前 set ANSYS_BRIDGE_HOST=0.0.0.0 及 ANSYS_BRIDGE_TOKEN
if not defined ANSYS_BRIDGE_HOST set "ANSYS_BRIDGE_HOST=127.0.0.1"
if not defined ANSYS_BRIDGE_PORT set "ANSYS_BRIDGE_PORT=18080"
set "BRIDGE_SCRIPT=%~dp0ansys_bridge\bridge_server.wbjn"

echo [启动] RunWB2 路径 : "%RUNWB2%"
echo [脚本] Bridge 脚本 : "%BRIDGE_SCRIPT%"
echo [监听] 绑定地址    : %ANSYS_BRIDGE_HOST%:%ANSYS_BRIDGE_PORT%
echo [日志] 运行/心跳   : %TEMP%\ansys_2020r2_ai_bridge\bridge_runtime.log (及 tick.log)
echo.
echo 正在以交互式 GUI 模式 (-I) 启动 Ansys Workbench 2020 R2...
"%RUNWB2%" -I -R "%BRIDGE_SCRIPT%"
