@echo off
chcp 65001 >nul
setlocal

echo ============================================================================
echo   Ansys 2020 R2 Project 级 ACT 扩展安装脚本 (AICopilotBridge)
echo ============================================================================

set "TARGET_ROOT=%APPDATA%\Ansys\v202\ACT\extensions"
set "TARGET_SUBDIR=%TARGET_ROOT%\AICopilotBridge"

if not exist "%TARGET_SUBDIR%" (
    mkdir "%TARGET_SUBDIR%"
)

copy /Y "%~dp0act_extension\AICopilotBridge.xml" "%TARGET_ROOT%\AICopilotBridge.xml" >nul
copy /Y "%~dp0act_extension\AICopilotBridge\main.py" "%TARGET_SUBDIR%\main.py" >nul
copy /Y "%~dp0ansys_bridge\bridge_server.wbjn" "%TARGET_SUBDIR%\bridge_server.wbjn" >nul

echo [安装成功] 已部署至:
echo   - %TARGET_ROOT%\AICopilotBridge.xml
echo   - %TARGET_SUBDIR%\main.py
echo   - %TARGET_SUBDIR%\bridge_server.wbjn
echo.
echo [启用方式]
echo   1. 正常双击桌面图标打开 Ansys Workbench 2020 R2；
echo   2. 顶部菜单点击: Extensions -^> Manage Extensions...；
echo   3. 勾选 "AICopilotBridge"（可右键设为 Load as Default 下次开机自启）；
echo   4. 勾选后右上角立即出现绿灯悬浮窗，顶部工具栏同时提供 [Start/Stop AI Bridge] 开关按钮。
echo ============================================================================
pause
