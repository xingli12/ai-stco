# Ansys 2020 R2 人机共建自动化验证套件 (Human-AI Co-building PoC v2)

面向 **Ansys 2020 R2（Workbench + Engineering Data + SpaceClaim + Mechanical）** 的非阻塞“前台 GUI 人工操作 + 外部 AI 脚本驱动”协同验证工程。

> 完整架构设计、双模式启动机制、编辑器 `Exit/Refresh` 状态机、安全边界与真机 6 步验收表请查阅：
> **[docs/ARCHITECTURE_AND_GUIDE.md](docs/ARCHITECTURE_AND_GUIDE.md)**
>
> 四大模块（Workbench / Engineering Data / SpaceClaim V20 / Mechanical）底层 API 与常用方法详尽速查表请查阅：
> **[docs/ANSYS_2020R2_API_REFERENCE.md](docs/ANSYS_2020R2_API_REFERENCE.md)**

## 核心特性 (v2 加固版)

* **双启动模式**：既支持一键安装为 **Project 级 ACT 扩展**（`install_act_extension.bat`，随 Workbench 官方生命周期自启并提供顶部工具栏开关），也支持命令行 `RunWB2.exe -I -R`（`start_ansys_2020r2_bridge.bat`）启动。
* **严格编辑器状态机**：在 `Model.Refresh()` 前自动释放 SpaceClaim 几何锁；进入 Mechanical 后支持**原地零重启迭代求解**，避免反复开关进程。
* **代码级人机防冲突双锁**：内置模态对话框自动避让（用户打开弹窗时自动推迟出队）及悬浮窗 **`[⏸ 人工独占]`** 硬件切换按钮。
* **全参数化子进程 IPC 与异常透传**：零代码字符串插值，子进程报错堆栈完整回传至客户端，内置 `tick.log` 与 `bridge_runtime.log` 全链路可观测日志。
* **安全基线**：默认仅绑定 `127.0.0.1`、支持 `ANSYS_BRIDGE_TOKEN` 鉴权、超时任务自动取消防诈尸。

## 快速开始

### 1. 在 Windows（Ansys 2020 R2）上启动通信桥（二选一）
* **推荐（ACT 扩展模式）**：双击 `install_act_extension.bat`，打开 Workbench -> `Extensions -> Manage Extensions` 勾选 **`AICopilotBridge`**。
* **命令行交互模式**：直接双击 `start_ansys_2020r2_bridge.bat`。

看到屏幕右上角出现绿色悬浮窗 **`🟢 空闲就绪 | 127.0.0.1:18080`** 即表示挂载成功。

### 2. 运行五阶段人机共建验证向导
```bash
python3 ai_controller/poc_human_ai_collab.py --host 127.0.0.1 --port 18080
```

### 3. 运行本地协议与异常韧性单元测试
```bash
python3 -m unittest discover -s tests -v
```
