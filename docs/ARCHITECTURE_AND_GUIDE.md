# Ansys 2020 R2 人机共建（Human-in-the-Loop）自动化仿真技术方案

> **文档范围说明**：本文档描述的是项目早期基于悬臂梁 Demo 验证的**底层非阻塞通信桥最小可行性方案（PoC）**。当前封装翘曲主业务（`skills/`、`kb/`、`wb_atoms.py`、`calib_direct.py` 等）的最新架构与真机验证证据请参见 `docs/rebuild/REBUILD_OPTIMIZATION_REPORT_2026-12-29.md`、`docs/LIVE_VERIFICATION_REPORT_2026-12-29.md`、`kb/README.md` 与各 `skills/*/SKILL.md`。

## 1. 项目目标与版本边界

### 1.1 核心诉求
面向 **Ansys 2020 R2**（涵盖 **Workbench**、**Engineering Data**、**SpaceClaim**、**Mechanical**），构建一套**“前台 GUI 人工交互 + 后台 AI 脚本自动化驱动”深度融合**的人机共建系统：
* **人工随时介入**：保留完整前台可视化界面（GUI），工程师可随时手动编辑 `Engineering Data` 材料本构、在 SpaceClaim 中修模或点选 `Named Selection`、在 Mechanical 中检查接触或调整网格。
* **AI 感知并接管**：外部 AI Agent（或自动化控制脚本）能够实时感知用户的手动改动，自动完成上下游数据同步，并无缝接管后续的建模、赋材质、网格划分、边界条件施加、求解与后处理提取。

### 1.2 为什么 Ansys 2020 R2 需要专门架构？
| 技术路线 | 最低版本要求 | 对 2020 R2 的适用性结论 |
| :--- | :--- | :--- |
| 官方 `PyWorkbench` / `PyMechanical` (原生 gRPC) | **Ansys 2024 R2+** | **不可用**（2020 R2 尚无底层 gRPC 远程服务框架） |
| `RunWB2.exe -B -R script.wbjn` (批处理模式) | 全版本支持 | **不可用**（无前台 GUI，用户无法介入操作） |
| `RunWB2.exe -I -R script.wbjn` + 普通 `while True` 监听 | 全版本支持 | **不可用**（死循环运行在主线程，Workbench 窗口立即“未响应”冻死） |
| **本方案：IronPython 2.7 + .NET 异步 Socket 队列 + UI Timer 调度** | **Ansys 2020 R2 原生支持** | **完全可行（零第三方依赖，前台丝滑操作，跨机/本机通用）** |

---

## 2. 总体系统架构设计

### 2.1 跨进程与跨线程拓扑图

```mermaid
flowchart TB
    subgraph External["外部控制端 (Windows 本机 或 Mac/Linux/云端)"]
        LLM["AI Agent / LLM 规划器"]
        SDK["Python 3 控制端 SDK<br/>(ai_controller/ansys_client.py)"]
        LLM <-->|"Function Calling / MCP"| SDK
    end

    subgraph AnsysHost["Windows 工作站 (Ansys 2020 R2 交互式进程组)"]
        subgraph WB["Ansys Workbench 2020 R2 (主控进程 / IronPython 2.7)"]
            TCP["后台 .NET Thread<br/>TcpListener (:18080)"]
            Queue["线程安全队列<br/>ConcurrentQueue + ManualResetEvent"]
            Timer["WinForms UI Timer (200ms Tick)<br/>运行于 Workbench 主 UI 线程"]
            HUD["右上角悬浮状态窗 HUD<br/>(空闲绿灯 / AI执行黄灯)"]
            EngData["Engineering Data 容器<br/>(材料增删/本构参数)"]
            WBGui["Workbench 前台流程图 GUI"]

            TCP -->|"1. 入队请求 (不碰 API)"| Queue
            Queue -->|"2. 主线程安全出队"| Timer
            Timer <--> HUD
            Timer <--> EngData
            Timer <--> WBGui
        end

        subgraph SC["SpaceClaim 2020 R2 (Interactive=True)"]
            SCGui["SpaceClaim 前台建模界面<br/>(SpaceClaim.Api.V20)"]
        end

        subgraph Mech["Ansys Mechanical 2020 R2 (Interactive=True)"]
            MechGui["Mechanical 前台仿真界面<br/>(ExtAPI.DataModel)"]
        end

        IPC[("本地临时 JSON 交换区<br/>%TEMP%/ansys_2020r2_ai_bridge")]

        Timer -->|"geometry.RunScript()"| SCGui
        Timer -->|"model.Refresh() + SendCommand()"| MechGui
        SCGui -->|"写入几何与 Group 状态"| IPC
        MechGui -->|"写入模型树与求解极值"| IPC
        IPC -->|"读取结构化返回值"| Timer
    end

    SDK <-->|"TCP 行分隔 JSON (UTF-8 无 BOM)"| TCP
    Human(("工程师 (用户)")) -.->|"随时点击 GUI 修改材料/几何/载荷"| WBGui
    Human -.->|"手动修模 / 选面"| SCGui
    Human -.->|"检查云图 / 调参"| MechGui
```

### 2.2 核心机制一：解决“GUI 冻结”与“线程亲和性崩溃”的双线程模型
Ansys 2020 R2 的所有核心 API（`GetAllSystems()`、`engData.GetMaterials()`、`SendCommand()` 等）具有严格的 **UI 线程亲和性（Thread Affinity）**：
1. 如果在后台线程直接调用 Ansys API，会抛出跨线程异常或导致 Workbench 闪退；
2. 如果在主线程阻塞等待网络 Socket，会导致界面消息泵停摆（窗口卡死）。

**本方案在 [bridge_server.wbjn](../ansys_bridge/bridge_server.wbjn) 中的解法：**
* **网络收发与等待全部下沉至 `.NET` 后台线程**：`TcpListener` 接收到外部 JSON 指令后，将其封装为包含 `ManualResetEvent` 信号量的 `BridgeRequestItem`，压入 `.NET` 原生 `ConcurrentQueue`，随后在**后台线程**调用 `done_event.WaitOne()` 挂起等待结果。
* **API 执行严格收口至 `System.Windows.Forms.Timer`**：`Timer` 绑定在 Workbench 主窗口消息循环上，每 `200ms` 触发一次 `_on_ui_timer_tick`。无指令时单次检查队列耗时 `< 0.1ms`，用户拖拽窗口、编辑 Engineering Data 表格完全无感；有指令时在主线程安全执行并唤醒 `done_event.Set()` 将结果回写给客户端。

```mermaid
sequenceDiagram
    participant User as 工程师 (GUI 鼠标键盘)
    participant AI as 外部 Python3 / AI Agent
    participant BG as Workbench 后台 TCP 线程
    participant Q as ConcurrentQueue
    participant UI as Workbench 主 UI 线程 (Timer)
    participant Sub as SpaceClaim / Mechanical

    Note over User,UI: 空闲阶段：Timer 每 200ms 空轮询 (<0.1ms)，GUI 完全自由响应
    User->>UI: 双击 Engineering Data，手动新增材料 "My_Ti6Al4V"
    UI-->>User: 实时更新 Workbench 内存模型 (Model 变为 Refresh Required)

    User->>AI: 告知 AI：“材料改好了，按新材料划分 5mm 网格并求解”
    AI->>BG: TCP 发送 {"action": "inspect_project"}
    BG->>Q: Enqueue(item) + WaitOne()
    UI->>Q: TryDequeue() 取出指令
    UI->>UI: 读取 GetMaterials() 与 Cell.State
    UI-->>BG: 写入结果并触发 done_event.Set()
    BG-->>AI: 返回材料列表 (含 "My_Ti6Al4V") 与状态

    AI->>BG: TCP 发送 {"action": "setup_and_solve_beam", "params": {"material_name": "My_Ti6Al4V"}}
    BG->>Q: Enqueue(item) + WaitOne()
    UI->>Q: TryDequeue() (HUD 切换黄灯提示“AI 执行中”)
    UI->>Sub: model.Refresh() 同步新材料 -> SendCommand() 赋材质/网格/载荷/Solve
    Sub-->>UI: 通过临时 JSON 文件返回最大变形与最大等效应力
    UI-->>BG: done_event.Set() (HUD 恢复绿灯“空闲”)
    BG-->>AI: 返回结构化求解结果 JSON
```

---

## 3. 人机共建（Human-AI Co-building）协同设计规范

### 3.1 回合制控制权交接（Turn-based Handoff）
为了避免“人工正在弹窗编辑属性”与“脚本同时修改同一节点”引发 Ansys 内部事务锁冲突（Transaction Error），系统采用清晰的**回合制状态机**，并通过屏幕右上角置顶的轻量 **HUD 状态窗**给予直观视觉反馈：
* **绿灯状态（`空闲 - 人机共建就绪`）**：队列为空，控制权归属用户。用户可任意修改 `Engineering Data`、SpaceClaim 几何或 Mechanical 模型树。
* **黄灯状态（`AI 执行中: <action>`）**：主线程正在执行脚本动作，提示用户暂时不要点击模型树，执行完毕后自动切回绿灯。

### 3.2 “先读后写（Read-before-Write）”状态探针原则
在有人参与的回路中，**AI 绝对不能假设当前模型状态与自己上一步结束时一致**。每次从用户手中接管任务时，AI 必须遵循三步走：
1. **探针感知（Inspect）**：优先调用 `inspect_project` / `list_materials` / `inspect_mechanical`，获取最新的材料清单、几何体名称、`Named Selections` 以及各单元格状态（例如识别出用户改完材料后 `Model` 处于 `Refresh Required` 状态）。
2. **增量同步（Refresh）**：若检测到上游 `Engineering Data` 或 `Geometry` 发生变更，自动执行 `model_comp.Refresh()` 将人工改动无损合并进 Mechanical，而不会覆盖已有设置。
3. **幂等执行（Idempotent Setup）**：脚本创建的载荷与结果节点统一携带 `AI_` 前缀（如 `AI_FixedSupport`、`AI_TipForce`、`AI_EquivalentStress`）。重复迭代求解时仅清理并重建 `AI_` 节点，**完整保留用户手动添加的边界条件或接触设置**。

---

## 4. Ansys 2020 R2 专属关键坑点与工程对策（已内置于代码中）

1. **`ImportError: No module named json` 问题**
   * **现象**：标准安装的 Ansys 2020 R2 内置 IronPython 2.7 往往未挂载完整的 CPython `Lib` 目录，直接 `import json` 会报错。
   * **对策**：在 [bridge_server.wbjn](../ansys_bridge/bridge_server.wbjn) 以及下发给 SpaceClaim / Mechanical 的子脚本中，统一引入了 `.NET Framework` 原生自带的 `System.Web.Script.Serialization.JavaScriptSerializer` 作为兜底序列化引擎，并编写了 `_to_pure_python()` 将 `.NET Dictionary/ArrayList` 递归还原为原生 Python 字典与列表，**100% 免配置即插即用**。
2. **`.NET Encoding.UTF8` 默认写入 BOM 头导致 Python 3 解析报错**
   * **现象**：`.NET` 的 `Encoding.UTF8` 默认会在流开头插入 `0xEF 0xBB 0xBF` 字节序标记，导致外部标准 `json.loads` 报 `Unexpected UTF-8 BOM`。
   * **对策**：服务端显式构造 `UTF8Encoding(False)`（无 BOM UTF-8），同时客户端使用 `"utf-8-sig"` 解码双重防护。
3. **SpaceClaim 的 `Named Selection` 传不到 Mechanical**
   * **现象**：Workbench 2020 R2 默认开启了前缀过滤器 `GeometryImportNamedSelectionsFilter = "NS"`，且有时未勾选自动导入。
   * **对策**：在 `create_static_structural` 中显式设置 `geo_props.GeometryImportNamedSelections = True` 与 `geo_props.GeometryImportNamedSelectionsFilter = ""`，确保无论用户起什么名字的 Group（包括中文名或任意英文名）都能完整同步到 Mechanical。
4. **`SendCommand` 无法直接返回复杂数据结构**
   * **现象**：Workbench 的 `geometry.RunScript()` 与 `model.SendCommand(Language="Python", Command=...)` 只负责下发执行，不返回子进程内的 Python 变量。
   * **对策**：建立 `%TEMP%\ansys_2020r2_ai_bridge\` 本地高速交换目录，SpaceClaim 与 Mechanical 脚本执行完毕后将结构化指标序列化写入临时 `.json`，Workbench 主线程随即读取并通过 TCP 返回给 AI。
5. **SpaceClaim 中文版默认组名差异**
   * **现象**：中文版 SpaceClaim 新建组默认叫 `"组1"` 而英文版叫 `"Group1"`，硬编码 `NamedSelection.Rename("Group1", ...)` 会在中文环境下报错。
   * **对策**：直接通过返回句柄 `res.CreatedNamedSelection.SetName("NS_FixedFace")` 改名，彻底规避多语言环境差异。

---

## 5. 代码目录结构与通信协议说明

### 5.1 项目目录说明
```text
ai-stco/
├── start_ansys_2020r2_bridge.bat          # [Windows 一键启动器] 以 -I 交互模式启动 Workbench 并挂载通信桥
├── ansys_bridge/
│   ├── bridge_server.wbjn                 # [核心服务端] Workbench 2020 R2 IronPython 非阻塞 TCP 桥与原子工具集
│   └── templates/
│       ├── sc_create_beam.py              # [独立调试模板] SpaceClaim V20 悬臂梁与命名选择生成脚本
│       └── mech_setup_solve.py            # [独立调试模板] Mechanical 2020 R2 赋材质、网格、载荷与求解脚本
├── ai_controller/
│   ├── ansys_client.py                    # [外部控制 SDK] Python 3 客户端封装 + OpenAI/MCP Tool Schema 定义
│   └── poc_human_ai_collab.py             # [闭环验证向导] 五阶段“AI建模 -> 人工改材料 -> AI感知并求解”交互演示
└── docs/
    └── ARCHITECTURE_AND_GUIDE.md          # [本文档] 完整技术架构与验证操作指南
```

### 5.2 TCP JSON 通信协议格式
* **传输层**：TCP 长连接或短连接均可，默认监听 `0.0.0.0:18080`（可通过环境变量 `ANSYS_BRIDGE_PORT` 修改），以换行符 `\n` 作为单帧消息边界（Newline-delimited JSON）。
* **请求报文格式**：
  ```json
  {
    "id": "a1b2c3d4",
    "action": "setup_and_solve_beam",
    "params": {
      "material_name": "My_Ti6Al4V",
      "mesh_size_mm": 5.0,
      "force_z_newton": -1000.0
    }
  }
  ```
* **响应报文格式**：
  ```json
  {
    "id": "a1b2c3d4",
    "ok": true,
    "action": "setup_and_solve_beam",
    "data": {
      "assigned_material": "My_Ti6Al4V",
      "assigned_bodies": ["Cantilever_Beam"],
      "mesh_nodes": 1683,
      "mesh_elements": 320,
      "max_total_deformation": "0.18245 [mm]",
      "max_equivalent_stress": "29.871 [MPa]",
      "min_equivalent_stress": "0.012 [MPa]"
    }
  }
  ```

### 5.3 内置原子工具（Atomic Tools）一览
| Action 名称 | 作用层级 | 功能说明 |
| :--- | :--- | :--- |
| `ping` | Workbench | 健康检查，返回引擎版本、临时交换目录及当前系统数量 |
| `inspect_project` | Workbench + EngData | **核心探针**：读取所有分析系统、各单元格最新状态（如 `Refresh Required`）及材料名列表 |
| `create_static_structural` | Workbench | 创建静力学系统并自动放开 `Named Selection` 导入限制 |
| `list_materials` | Engineering Data | 实时获取当前系统 `Engineering Data` 中的全部材料（即时反映人工 GUI 修改） |
| `create_isotropic_material` | Engineering Data | 自动创建线弹性各向同性材料（密度、杨氏模量、泊松比） |
| `build_demo_beam_in_spaceclaim` | SpaceClaim (`V20`) | 前台打开 SpaceClaim，构建参数化悬臂梁并自动创建 `NS_FixedFace` 与 `NS_LoadFace` |
| `sync_and_open_mechanical` | Workbench -> Mechanical | 执行 `Model.Refresh()` 同步人工材料/几何修改，并以交互模式打开 Mechanical GUI |
| `inspect_mechanical` | Mechanical | 查询当前模型树中的所有几何体、当前赋予材质及 `Named Selections` 列表 |
| `setup_and_solve_beam` | Mechanical | 幂等赋予目标材料、控制网格尺寸、施加固定约束与载荷、求解并激活等效应力云图 |
| `exec_custom_script` | 三端通用兜底 | 支持向 `"workbench"`、`"spaceclaim"`、`"mechanical"` 动态注入任意自定义 IronPython 脚本 |

---

## 6. PoC 完整验证操作步骤（30 分钟实操指南）

### 场景 A：在同一台 Windows 工作站上运行验证
1. 将本项目文件夹拷贝至安装有 **Ansys 2020 R2** 的 Windows 电脑（路径尽量避免特殊符号，例如 `D:\ai-stco`）。
2. 双击运行 [start_ansys_2020r2_bridge.bat](../start_ansys_2020r2_bridge.bat)：
   * 等待 Ansys Workbench 2020 R2 主界面打开；
   * 观察屏幕右上角出现绿色悬浮窗：**`空闲 (人机共建就绪) | 监听端口: 18080`**。
3. 打开 Windows 终端（CMD 或 PowerShell，需安装任意 Python 3.8+，无需 `pip install` 任何第三方包）：
   ```powershell
   cd D:\ai-stco
   python ai_controller\poc_human_ai_collab.py --host 127.0.0.1 --port 18080
   ```

### 场景 B：AI 控制端在 Mac / Linux，远程驱动局域网 Windows 上的 Ansys 2020 R2
1. 在 Windows 机器上放行 `18080` 端口（管理员 PowerShell 执行一次即可）：
   ```powershell
   New-NetFirewallRule -DisplayName "Ansys2020R2_AIBridge" -Direction Inbound -Protocol TCP -LocalPort 18080 -Action Allow
   ```
2. 在 Windows 上双击运行 `start_ansys_2020r2_bridge.bat`，记下 Windows 机器局域网 IP（例如 `192.168.1.50`）。
3. 在你当前的 Mac 终端直接运行：
   ```bash
   python3 ai_controller/poc_human_ai_collab.py --host 192.168.1.50 --port 18080
   ```

### 五步验证观察重点
1. **阶段 1（握手）**：终端立即打印出 Workbench 版本与 `pong: true`，同时你试着拖动 Workbench 窗口、点击菜单，验证 **GUI 零卡顿**。
2. **阶段 2（AI 自动建系统与几何）**：按回车后，右上角 HUD 变黄提示执行中，Workbench 自动建立 `Static Structural`，紧接着 **SpaceClaim 2020 R2 自动前台弹出**，瞬间生成一根 `100×20×10 mm` 悬臂梁并在左侧 `Groups` 中建好 `NS_FixedFace` 和 `NS_LoadFace`，随后 HUD 恢复绿灯。
3. **阶段 3（人工介入改 Engineering Data）**：
   * 在 Workbench 中双击 **`Engineering Data`**；
   * 在空白行输入新材料名（例如 `My_Custom_Alloy`），从左侧工具箱双击拖入 **`Isotropic Elasticity`**，填入 `Young's Modulus = 1.1E11 Pa`、`Poisson's Ratio = 0.34`；
   * 此时切回 Project Schematic，你会看到 `Model` 单元格出现黄色闪电/刷新图标（`Refresh Required`）。
4. **阶段 4（AI 感知人工改动并刷新）**：回到终端按回车，脚本自动识别出你刚刚手敲的 `My_Custom_Alloy`，自动调用 `Model.Refresh()` 消除刷新警告，并**前台打开 Mechanical 窗口**。
5. **阶段 5（AI 自动求解与云图展示）**：再按回车，AI 将悬臂梁材质切换为 `My_Custom_Alloy`，自动划分 5mm 网格、施加固定约束与 `-1000 N` 载荷并完成求解：
   * 终端精确打印出网格节点数、最大总变形（`max_total_deformation`）与最大等效应力（`max_equivalent_stress`）；
   * Mechanical 前台窗口自动激活彩色等效应力云图，你可以立即用鼠标旋转检视，或继续手动调整参数开启下一轮迭代！

---

## 7. 后续向生产级产品演进路线

当 PoC 验证通过后，可按以下三步平滑升级为正式工程产品：
1. **封装为开机自启 ACT 插件（免 `.bat` 启动）**：编写一个 15 行的 `extension.xml`（`<interface context="Project">`），在 `oninit` 钩子中加载 `bridge_server.wbjn` 的 `start_bridge()`，安装到 `%AppData%\Ansys\v202\ACT\extensions`，即可让用户平时正常双击桌面 Workbench 图标启动时自动挂载 AI 通信桥。
2. **扩充领域原子工具库**：围绕你们团队的具体业务场景（如非线性接触、螺栓预紧、模态/谐响应、疲劳校核、参数化尺寸驱动），在 `ACTION_HANDLERS` 中沉淀 20~40 个经过 2020 R2 实测的原子函数，彻底消除大模型裸写冷门 API 的出错率。
3. **接入 MCP Server / Agent 对话界面**：[ansys_client.py](../ai_controller/ansys_client.py) 底部的 `get_llm_tool_schemas()` 已按标准 Function Calling 格式定义，可直接包装为 FastMCP 工具或接入企业内部 Copilot 侧边栏，实现自然语言对话式人机协同仿真。
