# Ansys 2020 R2 人机共建自动化验证套件 (Human-AI Co-building PoC)

面向 **Ansys 2020 R2（Workbench + Engineering Data + SpaceClaim + Mechanical）** 的非阻塞“前台 GUI 人工操作 + 外部 AI 脚本驱动”协同验证工程。

> 完整架构设计、线程模型原理解析、2020 R2 专属避坑细节与分步测试手册请查阅：
> **[docs/ARCHITECTURE_AND_GUIDE.md](docs/ARCHITECTURE_AND_GUIDE.md)**

## 快速开始（3 步跑通人机共建闭环）

1. **启动带通信桥的 Ansys Workbench 2020 R2 前台界面**（在 Windows 工作站上双击）：
   ```bat
   start_ansys_2020r2_bridge.bat
   ```
   启动后屏幕右上角会出现绿色的状态条：`空闲 (人机共建就绪) | 监听端口: 18080`，此时 Workbench GUI 完全自由可点。

2. **运行五阶段人机共建验证向导**（可在 Windows 本机运行，也可在 Mac/Linux 远程指向 Windows IP 运行，零第三方库依赖）：
   ```bash
   python3 ai_controller/poc_human_ai_collab.py --host 127.0.0.1 --port 18080
   ```

3. **按终端提示体验“AI 建系统与 SpaceClaim 几何 -> 人工手动修改 Engineering Data 材料 -> AI 自动感知新材料、刷新打开 Mechanical、划分网格求解并回传云图结果”全流程**。

## 核心文件索引

* `start_ansys_2020r2_bridge.bat`：Windows 端一键交互式启动脚本（自动定位 `v202\Framework\bin\Win64\RunWB2.exe`）。
* `ansys_bridge/bridge_server.wbjn`：运行在 Workbench 2020 R2 IronPython 2.7 内的 `.NET` 异步 TCP 监听 + WinForms 主线程安全调度器 + 原子工具集。
* `ansys_bridge/templates/`：可在 SpaceClaim / Mechanical 内置脚本编辑器中单独打开调试的参考模板。
* `ai_controller/ansys_client.py`：外部 Python 3 客户端 SDK 及大模型 Function Calling Schema 定义。
* `ai_controller/poc_human_ai_collab.py`：交互式人机协同验证主程序。
