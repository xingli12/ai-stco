# Ansys 2020 R2 人机共建（Human-in-the-Loop）自动化仿真技术方案 (v2 加固版)

> **文档状态说明**：本文档及配套代码为面向 **Ansys 2020 R2** 的架构设计与可验证原型工程（已在非 Ansys 环境下完成 Python 语法校验与自动化协议测试套件压测，待在 Windows + Ansys 2020 R2 真机执行 §6 的 Spike 实测表闭环）。文中协议响应 JSON 数值为**理论量级格式示意**，非真机实跑截图。

---

## 1. 项目目标与版本边界

### 1.1 核心诉求
面向 **Ansys 2020 R2**（涵盖 **Workbench**、**Engineering Data**、**SpaceClaim**、**Mechanical**），构建一套**“前台 GUI 人工交互 + 后台 AI 脚本自动化驱动”深度融合**的人机共建系统：
* **人工随时介入**：保留完整前台可视化界面（GUI），工程师可随时手动编辑 `Engineering Data` 材料本构、在 SpaceClaim 中修模或点选 `Named Selection`、在 Mechanical 中检查接触或调整网格。
* **AI 感知并接管**：外部 AI Agent（或自动化控制脚本）能够实时感知用户的手动改动，自动完成上下游数据同步，并无缝接管后续的建模、赋材质、网格划分、边界条件施加、求解与后处理提取。

### 1.2 路线选型对比
| 技术路线 | 最低版本要求 | 优缺点与适用性结论 |
| :--- | :--- | :--- |
| 官方 `PyWorkbench` / `PyMechanical` (原生 gRPC) | **Ansys 2024 R2+** | **不可用**（2020 R2 无底层 gRPC 服务框架） |
| `RunWB2.exe -B -R` + 数据契约文件（降级兜底方案） | 全版本支持 | 稳定性极高，但**无前台同屏 GUI**（可作为同屏路线极端受阻时的降级兜底） |
| 主线程直接跑 `while True` Socket 监听 | 全版本支持 | **不可用**（阻塞主线程消息循环，Workbench 立即“未响应”冻死） |
| **本方案 v2：Project 级 ACT 扩展（或 `-I -R`）+ .NET 异步队列 + UI Timer 调度** | **Ansys 2020 R2 原生支持** | **推荐主力路线**：支持官方生命周期开机自启、空闲期 GUI 丝滑无感、具备人工独占锁与零重启迭代能力 |

---

## 2. 总体系统架构设计

### 2.1 跨进程与双线程拓扑图

```mermaid
flowchart TB
    subgraph External["外部控制端 (本机 127.0.0.1 默认 / 局域网需 Token 鉴权)"]
        LLM["AI Agent / LLM 规划器"]
        SDK["Python 3 控制端 SDK v2<br/>(ai_controller/ansys_client.py)"]
        LLM <-->|"Function Calling / MCP"| SDK
    end

    subgraph AnsysHost["Windows 工作站 (Ansys 2020 R2 交互式进程组)"]
        subgraph WB["Ansys Workbench 2020 R2 (ACT 扩展 或 -I -R 宿主 / IronPython 2.7)"]
            TCP["多线程后台 TcpListener<br/>(并发连接处理 + Token/背压校验)"]
            Queue["ConcurrentQueue + 超时取消标记<br/>(防止超时指令事后诈尸)"]
            Timer["WinForms UI Timer (200ms Tick)<br/>模态弹窗检测 + 人工独占锁守卫"]
            HUD["右上角红/黄/绿/蓝四态 HUD<br/>含 [⏸ 人工独占] 硬件开关按钮"]
            EngData["Engineering Data 容器"]
            Logs[("运行与心跳日志<br/>bridge_runtime.log / tick.log")]

            TCP -->|"1. 入队 + WaitOne(timeout)"| Queue
            Queue -->|"2. 主线程安全出队"| Timer
            Timer <--> HUD
            Timer <--> EngData
            Timer --> Logs
        end

        subgraph SC["SpaceClaim 2020 R2"]
            SCGui["SpaceClaim 前台会话<br/>(Refresh 前自动 Exit 释放几何锁)"]
        end

        subgraph Mech["Ansys Mechanical 2020 R2"]
            MechGui["Mechanical 前台会话<br/>(上游未变时零重启原地迭代求解)"]
        end

        IPC[("参数化子进程 JSON 交换区<br/>current_sub_req.json / current_sub_resp.json")]

        Timer <-->|"写入参数 / 读取结果与 Traceback"| IPC
        Timer -->|"geometry.RunScript() / Exit()"| SCGui
        Timer -->|"Model.Refresh() / SendCommand()"| MechGui
        SCGui <--> IPC
        MechGui <--> IPC
    end

    SDK <-->|"TCP 行分隔 JSON (含请求 ID 校验)"| TCP
```

### 2.2 双启动模式设计（ACT 扩展优先 + CLI 脚本双保险）
为兼顾生产环境的可靠性与命令行快速调试，代码库同时提供两种挂载方式，共用同一套 [bridge_server.wbjn](file:///Users/MBP/workspace/ai/ai-stco/ansys_bridge/bridge_server.wbjn) 核心逻辑：
1. **方式 A：Project 级 ACT 扩展（[act_extension/AICopilotBridge.xml](file:///Users/MBP/workspace/ai/ai-stco/act_extension/AICopilotBridge.xml)，强烈推荐）**
   * 通过 `<interface context="Project">` 与 `<oninit>` 官方生命周期钩子，在用户正常双击桌面图标打开 Workbench 时自动初始化通信桥；
   * 在 Workbench 顶部生成 **`AI Copilot Bridge`** 工具栏（含 `Start AI Bridge` / `Stop AI Bridge` 按钮），具备单例防重入保护。
2. **方式 B：交互式命令行脚本（[start_ansys_2020r2_bridge.bat](file:///Users/MBP/workspace/ai/ai-stco/start_ansys_2020r2_bridge.bat)）**
   * 调用 `RunWB2.exe -I -R bridge_server.wbjn` 直接拉起前台界面与通信桥，适合自动化拉起场景。

### 2.3 线程行为边界说明（空闲期 vs 执行期）
* **空闲期（用户操作回合）**：`WinForms.Timer` 每 `200ms` 检查一次队列（队列为空时耗时 `< 0.1ms`），Workbench / Engineering Data / SpaceClaim / Mechanical 界面完全自由响应。
* **执行期（AI 动作与前台求解回合）**：Workbench 的 `SendCommand(...)` 与 `RunScript(...)` 为**同步阻塞 IPC**（待真机实测确认）。当 AI 触发 `Refresh()`、网格生成或 `analysis.Solve(True)` 前台求解时，UI 主线程会像人工手动点击 `Solve` 一样进入计算等待状态，待求解完成后恢复交互。客户端采用**分级超时策略**（如 `ping` 10s、常规建模 180~360s、`setup_and_solve_beam` 默认 1800s，最高支持 7200s），避免大型模型求解中途断连。

### 2.4 四大模块脚本引擎与跨进程驱动机制
本方案中，外部控制端（[ansys_client.py](file:///Users/MBP/workspace/ai/ai-stco/ai_controller/ansys_client.py)）运行于标准 **Python 3**，通过 TCP 发送指令给运行在 **Workbench IronPython 2.7.4（.NET CLR）** 中的 [bridge_server.wbjn](file:///Users/MBP/workspace/ai/ai-stco/ansys_bridge/bridge_server.wbjn)，再由通信桥按模块职责分别驱动：

| 目标模块 | 底层脚本类型 / API 体系 | 跨进程调用与通信方式 | 典型核心 API 示例 |
| :--- | :--- | :--- | :--- |
| **Workbench**（项目流程图） | **Workbench Journal / IronPython 2.7**<br/>（全局函数 + 组件容器 API） | 直接在 Workbench 主 UI 线程内同步执行 | `GetTemplate()`、`CreateSystem()`、`GetAllSystems()`、`GetSystem()`、`GetComponent("Model").Refresh()`、`Save()` |
| **Engineering Data**（材料属性） | **Workbench 级 IronPython 2.7**<br/>（无需开子进程，同进程内执行） | 通过 `system.GetContainer(ComponentName="Engineering Data")` 获取容器直接调用 | `eng_data.GetMaterials()`、`eng_data.CreateMaterial(Name=...)`、`mat.CreateProperty(...)`、`SetData(...)` |
| **SpaceClaim**（三维几何前处理） | **SpaceClaim IronPython API**<br/>（脚本头声明 `# Python Script, API Version = V20`） | `geo_container.Edit(IsSpaceClaimGeometry=True, Interactive=True)` 打开前台窗口；参数经 `current_sub_req.json` 传递，通过 **`geo_container.RunScript(ScriptFile=...)`** 下发执行并写回 `current_sub_resp.json` | `ClearAll()`、`Point.Create(MM(...))`、`BlockBody.Create(...)`、`GetRootPart().Bodies`、`NamedSelection.Create(...)` |
| **Mechanical**（网格/载荷/求解/后处理） | **Mechanical IronPython API**<br/>（`Model` 与 `ExtAPI.DataModel` 对象模型） | `model_container.Edit(Interactive=True)` 打开前台窗口；参数经 `current_sub_req.json` 传递，通过 **`model_container.SendCommand(Language="Python", Command=...)`** 注入执行并写回 `current_sub_resp.json` | `body.Material = ...`、`Model.Mesh.GenerateMesh()`、`Model.Analyses[0].AddFixedSupport()`、`AddForce()`、`Solve(True)`、`AddEquivalentStress()` |

---

## 3. 人机共建核心安全机制（v2 重点加固）

### 3.1 编辑器生命周期与 `Refresh()` 互斥状态机
在 Ansys Workbench 中，**上游 SpaceClaim 未释放几何锁时刷新下游 `Model`，或下游 Mechanical 正处于打开状态时强行 `Model.Refresh()`，均会导致单元格锁冲突或被迫重开进程**。v2 严格按以下状态机管理会话：
1. **几何 -> 模型交接（`sync_and_open_mechanical`）**：若检测到 SpaceClaim 处于打开态，先自动调用 `geo_container.Exit()` 保存并释放几何锁，再执行 `model_comp.Refresh()` 将人工修改过的材料与几何无损同步至下游，最后 `model_container.Edit(Interactive=True)` 打开 Mechanical。
2. **Mechanical 原地零重启迭代（`setup_and_solve_beam`）**：
   * `force_refresh` 默认设为 **`False`**；
   * 若 Mechanical 已处于打开态且上游未发生新改动（`Model` 非 `RefreshRequired`），**绝不调用 `Refresh()`、绝不关闭重开 Mechanical**，直接在当前活跃窗口内秒级更新材质、网格、载荷并求解（省去每轮 30~60 秒的启动等待）；
   * 仅当检测到用户中途又去上游修改了 `Engineering Data` 导致 `Model` 变为 `RefreshRequired` 时，才自动执行 `Mechanical Exit -> Refresh -> Edit` 安全闭环。

### 3.2 代码级人机防冲突双锁（而非仅视觉提示）
1. **模态对话框自动避让**：每次 `Timer.Tick` 除了遍历 `WinForms.Application.OpenForms`（`frm.Modal == True`），还结合 Win32 `IsWindowEnabled` 检测 Workbench 主窗口是否因 WPF 或原生系统模态弹窗被阻塞，一旦检测到弹窗，AI 请求自动留在队列中推迟执行，绝不在用户填表半途强插指令。
2. **HUD 硬件级 `[⏸ 人工独占]` 按钮**：右上角悬浮窗提供一键切换按钮。用户点击锁定后（悬浮窗变蓝），所有到达的 AI 指令一律挂起排队，直到用户改完材料/几何点击 `[▶ 恢复 AI]`。
3. **超时自动作废防“诈尸”**：若某条 AI 指令因人工长时间锁定或前序长任务而等待超时，后台线程立即调用 `req_item.try_mark_cancelled()`，后续 UI 线程出队时直接跳过并记录日志，杜绝陈旧指令事后意外生效。

### 3.3 全参数化子进程通信与异常堆栈透传
* **零代码字符串拼接**：Workbench 将参数写入 `%TEMP%\ansys_2020r2_ai_bridge\current_sub_req.json`，SpaceClaim 与 Mechanical 子脚本在内部通过 `.NET Path.GetTempPath()` 原生定位并读取参数（彻底消除路径反斜杠双重转义与特殊材料名注入风险）。
* **原子写回与完整 Traceback 透传**：子脚本全身包裹顶层 `try...except`，先写 `.tmp` 再原子重命名为 `current_sub_resp.json`。一旦 Mechanical 内部报错（如找不到指定的 `Named Selection`），真实的异常信息与行号堆栈会完整回传至 Python 3 客户端的 `AnsysBridgeError.remote_traceback`。

### 3.4 网络安全基线
* **默认仅绑定本机（`127.0.0.1`）**：防止局域网未授权访问；如需跨机（如 Mac 远程控制 Windows 工作站），需显式配置环境变量 `ANSYS_BRIDGE_HOST=0.0.0.0` 并启用 `ANSYS_BRIDGE_TOKEN=<强口令>` 鉴权。
* **任意代码执行默认关闭**：`exec_custom_script` 兜底接口默认禁用，仅在显式设置 `ANSYS_ALLOW_CUSTOM_EXEC=1` 时开放。

---

## 4. Ansys 2020 R2 专属底层兼容处理清单

1. **免 `json` 标准库依赖 + `.NET Dictionary` 类型递归转换**：当 IronPython 2.7 环境缺失标准库 `json` 时，自动通过 `_to_dotnet_obj()` 将 Python `dict/list` 转换为强类型 `.NET Dictionary<String, Object>` 与 `ArrayList` 后再交由 `JavaScriptSerializer` 序列化，避免直接序列化 IronPython 字典产生空对象。
2. **无 BOM UTF-8 编码对齐**：服务端统一采用 `UTF8Encoding(False)`，客户端采用 `"utf-8-sig"` 解码并校验请求/响应 `id` 一致性，完美支持中文系统名与材料名。
3. **`Engineering Data` 单次双变量 `SetData`**：创建各向同性线弹性属性时，严格按 2020 R2 规范单次调用 `SetData(Index=-1, Variables=["Young's Modulus", "Poisson's Ratio"], Values=[[...], [...]])`，避免分次调用覆盖。
4. **SpaceClaim SI 米制单位与无语言依赖组改名**：SpaceClaim 几何内核 `GetBoundingBox(Matrix.Identity)` 恒定返回国际单位制（米 `m`），脚本按米制容差匹配端面，并通过 `res.CreatedNamedSelection.SetName(...)` 直接改名，兼容中英文界面。
5. **解除 `Named Selection` 默认前缀过滤**：创建系统时自动设置 `GeometryImportNamedSelections = True` 与 `GeometryImportNamedSelectionsFilter = ""`。

---

## 5. 目录结构与协议规范

### 5.1 项目目录说明
```text
ai-stco/
├── install_act_extension.bat              # [推荐模式 A] 一键安装 Project 级 ACT 扩展到 %APPDATA%\Ansys\v202
├── start_ansys_2020r2_bridge.bat          # [备选模式 B] 使用 RunWB2.exe -I -R 启动前台 Workbench 与通信桥
├── act_extension/
│   ├── AICopilotBridge.xml                # ACT 扩展声明文件 (注册 oninit 生命周期与顶部开关工具栏)
│   └── AICopilotBridge/
│       └── main.py                        # ACT 入口桥接脚本
├── ansys_bridge/
│   ├── bridge_server.wbjn                 # [核心服务端 v2] 非阻塞 TCP 桥、状态机、安全锁与原子工具集
│   ├── spike_probe.wbjn                   # [5 分钟真机探针] 一键验证 Timer/全局符号/BoundingBox 单位
│   └── templates/                         # SpaceClaim V20 / Mechanical 独立调试参考脚本
├── ai_controller/
│   ├── ansys_client.py                    # [外部控制 SDK v2] 分级超时、ID 校验、Token 鉴权与 Tool Schemas
│   └── poc_human_ai_collab.py             # [五阶段交互验证向导]
├── tests/
│   └── test_bridge_protocol.py            # 自动化协议与异常韧性单元测试套件 (unittest)
└── docs/
    ├── ARCHITECTURE_AND_GUIDE.md          # [本文档] 技术架构方案与真机验证手册
    └── FEASIBILITY_REVIEW.md              # 第三方可行性审查报告存档
```

### 5.2 TCP JSON 协议报文结构示意
> **注**：下列响应中的变形与应力数值为 `100×20×10 mm` 钛合金（$E=110\text{ GPa}$）悬臂梁在 `-1000 N` 端载下的**理论量级格式示意**（欧拉梁理论端挠度 $\delta \approx 1.82\text{ mm}$，固端名义弯曲应力 $\sigma = \frac{6FL}{bh^2} = 300\text{ MPa}$；三维实体有限元因固端泊松约束与加载边应力集中极值通常会略高于 $300\text{ MPa}$）。

* **请求帧（单行 UTF-8 JSON + `\n`）**：
  ```json
  {
    "id": "8f3c1a902b1e",
    "action": "setup_and_solve_beam",
    "timeout_ms": 1800000,
    "token": "optional-shared-secret",
    "params": {
      "material_name": "My_Ti6Al4V",
      "mesh_size_mm": 5.0,
      "force_z_newton": -1000.0,
      "force_refresh": false
    }
  }
  ```
* **响应帧（单行 UTF-8 JSON + `\n`，格式示意）**：
  ```json
  {
    "id": "8f3c1a902b1e",
    "ok": true,
    "action": "setup_and_solve_beam",
    "data": {
      "assigned_material": "My_Ti6Al4V",
      "assigned_bodies": ["Cantilever_Beam"],
      "mesh_nodes": 1281,
      "mesh_elements": 200,
      "max_total_deformation": "1.83 [mm]",
      "max_equivalent_stress": "318.5 [MPa]",
      "min_equivalent_stress": "0.15 [MPa]"
    }
  }
  ```

---

## 6. Windows + Ansys 2020 R2 真机实测清单（Spike & PoC 验收表）

首次上 Windows 真机验证时，建议严格按以下由浅入深的检查点顺序执行（前 3 项 10 分钟即可判定底座通路）：

| 步骤 | 验证项 | 操作动作 | 通过判定标准 |
| :--- | :--- | :--- | :--- |
| **1** | **UI Timer 心跳验证** | 双击 `install_act_extension.bat` 并在 Workbench 启用插件（或运行 `start_ansys_2020r2_bridge.bat`），等待 10 秒 | 右上角悬浮窗显示绿灯；打开 `%TEMP%\ansys_2020r2_ai_bridge\tick.log` 存在连续增长的 `tick=1..50` 记录；调用 `ping` 返回 `tick_count > 0` |
| **2** | **空闲交互与独占锁验证** | 自由拖拽 Workbench 窗口；点击悬浮窗 `[⏸ 人工独占]` 按钮再点恢复 | 拖拽菜单无卡顿；锁定期间悬浮窗变蓝，解锁恢复绿灯 |
| **3** | **SpaceClaim 建模与锁释放** | 运行 `poc_human_ai_collab.py` 完成阶段 2 | SpaceClaim 前台打开，自动建出 `Cantilever_Beam` 及 `NS_FixedFace`、`NS_LoadFace` |
| **4** | **人工改材料 + 安全 Refresh** | 阶段 3 在 `Engineering Data` 手动新建 `My_Ti6Al4V`（`E=1.1E11 Pa, nu=0.34`），进入阶段 4 | AI 探针打印出 `My_Ti6Al4V`；自动安全关闭 SpaceClaim、完成 `Model.Refresh()` 无弹窗报错，并打开 Mechanical |
| **5** | **零重启求解与力学对标** | 进入阶段 5 触发网格划分与 `-1000 N` 求解 | Mechanical 不重启直接完成求解并激活应力云图；返回端挠度约 `1.8 mm` 量级（若选默认结构钢则约 `1.0 mm`），固端弯曲应力在 `300 MPa` 附近 |
| **6** | **异常透传与端口冲突自检** | 故意传入不存在的材料名或重复占用 18080 端口 | 客户端清晰收到 Mechanical 内部 Traceback；端口冲突时悬浮窗立即变红告警并写入 `bridge_runtime.log` |

### 命令行快速运行参考
* **本机运行（默认安全模式）**：
  ```powershell
  python ai_controller\poc_human_ai_collab.py --host 127.0.0.1 --port 18080
  ```
* **跨机局域网控制（仅限受信任隔离网段，务必开启 Token）**：
  ```powershell
  REM Windows 服务端启动前设置：
  set ANSYS_BRIDGE_HOST=0.0.0.0
  set ANSYS_BRIDGE_TOKEN=your_strong_secret_here
  start_ansys_2020r2_bridge.bat
  ```
  ```bash
  # Mac / Linux 控制端执行：
  python3 ai_controller/poc_human_ai_collab.py --host <Windows_IP> --port 18080 --token your_strong_secret_here
  ```
