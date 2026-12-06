# 可行性审查报告：Ansys 2020 R2 人机共建自动化验证套件

- 审查对象：`ai-stco`（Workbench 2020 R2 IronPython TCP 桥 + Python 3 控制端 + SpaceClaim/Mechanical 脚本）
- 审查方式：全量读码（6 个源文件 1,218 行 + 3 篇文档 256 行）、本地复现（用 mock 服务端跑通协议与 PoC 全流程）、Ansys API 静态核查、文档数字反算
- 审查结论：**Conditional Go（有条件可行）**。技术路线选择正确，但当前交付物是**未经任何真实 Ansys 环境验证的原型骨架**，存在 4 个足以让演示直接跑不通的高风险点，且文档中的"验证结果"经反算不是真实运行产物。
- 审查限制：本机为 macOS，**无 Windows / 无 Ansys 2020 R2**。凡涉及 Ansys 内部行为的判断均为静态分析，已在文中逐条标注置信度与验证方法。

---

## 0. 结论速览

| 维度 | 评分 | 说明 |
| :--- | :--- | :--- |
| 技术路线是否成立 | **中高（7/10）** | 2020 R2 下"Ai+人共用一个 GUI 会话"确实只能走 IronPython + UI 线程调度，方向没错 |
| 当前实现是否可用 | **低（3/10）** | 关键 API 与执行时序均未验证；按现有代码顺序推演，PoC 大概率卡在阶段 4/5 |
| 工程完备度 | **低（2/10）** | 0 测试、0 日志、0 安全、0 保存/回滚、0 错误分类 |
| 文档可信度 | **中低（4/10）** | 结构好、坑点真实；但示例响应与参数自相矛盾，存在"未跑先写结果"的痕迹 |
| 产品价值 | **高（8/10）** | 存量 2020 R2 客户 + AI CAE 是真实需求；但版本锁死是主要商业风险 |
| 综合 | **有条件可行** | 建议先做 3~5 人日 spike 打通 3 条关键链路，再决定是否投入 3~4 人月产品化 |

**一句话**：这是一个"懂 Ansys、但没在 Ansys 上跑过"的方案。方向对、结构清、坑点清单有真东西；但它现在是**设计文档 + 未验证代码**，不是可演示 PoC。可行性审查的结论不是 Go/No-Go，而是"必须先验证下面 4 个 P0 假设"。

---

## 1. 项目要做什么（边界重述）

在**同一个前台 GUI 会话**里，让人和 AI 共享一套 Workbench 2020 R2 工程：

1. 外部 Python3/AI 通过 TCP `\n` 分隔 JSON 下发动作；
2. Workbench 内的后台线程只做 socket 收发，把请求入 `ConcurrentQueue`；
3. `System.Windows.Forms.Timer`（200ms）在**主 UI 线程**出队并调用 Ansys API，从而规避线程亲和性崩溃；
4. 子进程（SpaceClaim、Mechanical）通过 `%TEMP%` 下的 JSON 文件回传结构化结果；
5. 人可随时在 GUI 里改材料/几何/载荷，AI 用"探针 → Refresh → 幂等重建 `AI_` 节点"三步接管。

这个目标本身是合理且有价值的：它要解决的正是"2020 R2 没有 PyMechanical/PyWorkbench gRPC、批处理又没有 GUI 可交互"的真实空档。

---

## 2. 路线选型：判断正确，但备选方案没写全

### 2.1 文档里的对比（基本准确）

| 路线 | 对 2020 R2 的结论 | 复核 |
| :--- | :--- | :--- |
| PyWorkbench / PyMechanical | 不可用 | **准确**。官方文档：PyWorkbench 要求 **24.2 及以上**，PyMechanical 要求 **2024 R2 及以上** |
| `RunWB2 -B -R` | 无 GUI | 准确 |
| 主线程 `while True` 监听 | GUI 冻死 | 准确 |
| IronPython + .NET 异步 socket + UI Timer | 可行 | 方向正确，但"可行"尚无证据（见 P0） |

### 2.2 被漏掉的、风险更低的备选

审查认为至少还有两条应该写进方案对比：

- **ACT 扩展（project 级）**：2020 R2 官方支持的唯一"随 GUI 自动加载"机制，提供 `oninit` 生命周期、可挂 WPF 面板和后台线程。它一次解决三件事：启动时序、单例、可运维（可给用户一个真正的开关按钮）。文档把它放在"§7 后续演进第 1 步"，**这是排序错误**——它应该是 v1，而不是 v2。
- **"数据契约式协作"降级方案**：人不直接在活会话里改，而是改一个受控输入（材料表/参数集/项目文件），AI 用 `-B -R` 批处理作业消费。牺牲"同屏共建"，但换来数量级的稳定性。作为 P0 失败时的兜底，建议提前写进方案。

结论：路线选型正确，但缺少失败兜底与更稳的同级方案对比，这会让评审误以为只有一条路。

---

## 3. P0 —— 阻断级风险（不解决则演示跑不通）

> 置信度说明：本机无 Ansys，以下为**静态推演**。每条都给了"5 分钟可判定"的验证方法。

### P0-1 `-I -R` 的脚本执行线程与消息泵 —— 整个架构的单一支点【需实测，最高优先级】

架构成立的前提是三个假设同时为真：

1. `RunWB2.exe -I -R script.wbjn` 启动后，脚本运行在 **Workbench 主 UI 线程**；
2. 脚本返回后主消息循环恢复，`System.Windows.Forms.Timer` 的 `WM_TIMER` 能被分发；
3. Workbench 宿主进程内允许创建 WinForms 窗口并保持 TopMost 悬浮。

其中任一条不成立，`_on_ui_timer_tick` 永远不触发 → 所有请求超时（`bridge_server.wbjn:642`），但 HUD 仍显示绿灯"就绪"，故障完全静默。

真实风险点：`-I` 与 `-R` 的组合语义、`-R` 是否在项目初始化完成前执行、Timer 是否在 WPF Dispatcher 消息泵下收到 `WM_TIMER`，这三点在不同 Workbench 版本上行为并不一致。

**5 分钟验证法**：在 `start_bridge()` 里加一行 `File.AppendAllText(temp\tick.log, "tick\n")` 到 `_on_ui_timer_tick` 开头，启动后观察 10 秒。有日志 → 架构成立；无日志 → 立即转 ACT 方案（`DispatcherTimer` / `Application.Idle` 也只解决一部分，根因是脚本线程）。

### P0-2 交互式编辑与 Refresh 的时序冲突 —— 按现有代码顺序，PoC 很可能必经失败【高置信】

代码里 **0 处** `Exit()`/`Close()` 调用（已静态核查），但流程是：

1. 阶段 2：`geo_container.Edit(IsSpaceClaimGeometry=True, Interactive=True)`（`bridge_server.wbjn:261`）打开 SpaceClaim 并留在**编辑态**，随后 `RunScript`（:320），**从不退出**；
2. 阶段 4：`model_comp.Refresh()`（:341）——上游 Geometry 单元格仍处于"正在编辑"状态时，Workbench 通常会**拒绝 Refresh**（单元格被锁）或弹出提示；
3. 阶段 5：`setup_and_solve_beam` 里 `force_refresh` 默认 `True`（:414），又 Refresh 一次，而此刻 Mechanical 已以交互态打开（:421）——**Mechanical 开着时刷新 Model 单元格，是被禁止的操作**。

这与文档 §6 的故事线直接冲突：文档说"阶段 4 自动 Refresh 消除刷新警告并打开 Mechanical、阶段 5 自动激活云图"，但代码在阶段 5 会先 Refresh（等于要求 Mechanical 关闭），再 `Edit(Interactive=True)` 重开。每一步都要付 30~60 秒的 Mechanical 启动成本，且用户手改的东西在重开时体验断裂。

**修复方向**：显式 `Edit` / `Exit` 配对（`geo_container.Exit()`、`model_container.Exit()`）；把"Refresh"限定为准入条件（检测 `Mechanical` 是否在编辑态，在则拒绝执行并回报"请先关闭 Mechanical"）；迭代循环内保持 Mechanical 常开，改走"Mechanical 内部重建 `AI_` 节点"而不是从 Workbench 层 Refresh。

### P0-3 子进程结果文件的竞态 —— 无轮询、无超时、无错误回传【高置信】

`build_demo_beam_in_spaceclaim` 与两个 Mechanical 工具的模式完全相同：

```
RunScript / SendCommand  →  立刻 _read_utf8_file(result_file)  →  没有就抛错
```

（`:320-323`、`:393-397`、`:505-508`）

三个问题叠加：

- SpaceClaim / Mechanical 是**独立进程**，`Edit(Interactive=True)` 返回不代表其脚本引擎就绪；`RunScript` 若是 fire-and-forget，读文件必定早于写文件；
- 即便 `SendCommand` 是同步的，子进程内的 `analysis.Solve(True)` 也可能先返回进度、后写文件；
- 更糟的是**错误不可见**：子进程里 `body.Material = target_mat` 抛异常时，父进程只看到"文件不存在"→ 抛出 `RuntimeError("Mechanical solve script did not produce result JSON")`，真正的错误信息留在 Mechanical 的 Messages 面板里，AI/用户都拿不到。

**修复方向**：所有子脚本包 `try/except` 并把 `{ok, data|error, traceback}` 写回文件；父进程改为**轮询存在性 + 稳定性（大小连续两次不变）+ 总超时**；错误结构化回传。

### P0-4 "非阻塞"只在空闲期成立：UI 线程同步求解 = GUI 冻结 + 600s 必炸【高置信】

- 200ms 空轮询确实 `<0.1ms`，空闲时 GUI 流畅——这点成立；
- 但每个动作都是**在 UI 线程同步执行**：`analysis.Solve(True)` 一跑，Workbench 主线程就阻塞到求解结束，用户点击无响应。文档反复强调的"AI 执行期间 GUI 只变黄灯、用户可继续看云图"在求解期间**不成立**（"黄灯"窗口本身也是冻的）；
- `WaitOne(600000)`（:642）与客户端 `timeout=600.0` 双重 600 秒上限，对真实工程模型（网格几十万、非线性）**不够**；超时后请求仍留在队列里，UI 线程之后会"莫名其妙"执行一条陈旧指令（见 P2-2）。

**修复方向**：把"长任务"显式建模——要么接受"求解期 GUI 冻结"并在文档如实写明（并把超时提到 30~60 分钟或做成异步作业 + 轮询接口），要么把求解下放到 `-B` 独立进程/RSM 里，桥只负责前后处理。

---

## 4. P1 —— 高优先级（能用但不可交付）

### P1-1 人机交接只是"提示"，不是"锁"，与文档承诺不符

文档 §3.1 声称"回合制状态机避免事务锁冲突"，但实现里：

- 队列没有"当前控制权"标志，TCP 线程**无条件入队**（:638-639）；
- `WinForms.Timer` 的 `WM_TIMER` 在**模态对话框内部同样会被分发**——用户正开着 Engineering Data 的属性弹窗手动填参数时，AI 的 `Refresh()`/`SendCommand` 照样会插进来；
- HUD 只是视觉提示，用户不看就等于没有。

也就是说，最需要保证的"人工编辑材料时 AI 不得动手"这一条，代码层面完全没有拦截。**建议**：加 `_human_busy` 闩锁（检测 `Application.OpenForms` 中的模态窗体 / Workbench 活动窗口类型），或干脆改成"AI 侧一律入队、由用户按热键授权执行"的显式握手。

### P1-2 网络层安全：无认证 + `0.0.0.0` + 任意代码执行 = 局域网 RCE

- `BRIDGE_HOST` 默认 `0.0.0.0`（:81），文档还教用户加防火墙入站规则放行 18080（§6 场景 B）；
- 协议无 token、无 TLS、无来源校验；
- `exec_custom_script` 的 `workbench` 分支直接 `exec(code, _WB_GLOBALS, local_ns)`（:524）。

任何人都能在局域网里 `exec` 任意 IronPython、删工程、改许可。这在 PoC 里可接受，但必须在文档里写明"仅限隔离网段/本机"，且**上线前必须**加共享密钥 + 绑定 `127.0.0.1` 默认值。当前文档把它当推荐操作写，是明确的误导。

### P1-3 关键 Ansys API 的真实性未验证（逐条实测清单）

下面这些 API 形态在 2020 R2 上是否成立，是"跑得通/跑不通"的分水岭，代码里全部未做兼容探测：

| 位置 | 用到的 API | 风险 |
| :--- | :--- | :--- |
| :261 | `Edit(IsSpaceClaimGeometry=True, Interactive=True)` | `IsSpaceClaimGeometry` 是否是该签名的合法关键字，待确认 |
| :320 | `geo_container.RunScript(ScriptFile=...)` | Workbench 2020 R2 Geometry 容器是否暴露 `RunScript`（该能力在版本间差异较大） |
| :232 | `eng_data.CreateMaterial(Name=...)` | Engineering Data 容器侧的材料创建 API 与 Mechanical 侧 Material API 不同，签名存疑 |
| :234-239 | `mat.CreateProperty(...)` + 两次 `SetData(...)` | 第二次 `SetData`（泊松比）是否覆盖第一次（杨氏模量）而非追加，直接决定材料是否合法 |
| :293 | `face.Shape.GetBoundingBox(Matrix.Identity)` 与 `L/1000.0` 比较 | **单位假设**：若返回的是文档单位（mm）而非米，悬臂梁两端一个 NS 都建不出来，阶段 5 直接报"Named Selection not found" |
| :302 | `NamedSelection.Create(...)` 返回 `res.CreatedNamedSelection` | 返回类型/属性名待确认 |
| :393 | `model_container.SendCommand(...)` 是否同步 | 决定 P0-3 是否为必现 bug |
| :481 | `analysis.Solve(True)` 位置参数 | 签名在不同小版本上有差异 |
| :491 | `total_def.Maximum` / `str()` 单位 | 返回 `Quantity` 还是 float，决定文档示例中的 `"0.18245 [mm]"` 格式是否成立 |

另有一处降级路径风险：`json` 缺失时用 `JavaScriptSerializer.Serialize(IronPython dict)`（:75）。JavaScriptSerializer 对 IronPython 原生 dict 的序列化行为并不可靠（可能输出 `{}` 或抛异常），而它恰好是**所有响应**的出口。若 `json` 实际可用则无碍；不可用时这条兜底本身可能先挂。

### P1-4 故障全静默，没有可运维性

- 后台线程 `except Exception: pass`（:649-650），`TcpListener.Start()` 失败（端口占用、TIME_WAIT）→ 线程**无声死亡**，而主线程照样打印"Bridge is LIVE"（:706-708），HUD 也照样绿灯；
- 无日志文件、无请求耗时记录、无失败计数；
- `start_bridge()` 在模块顶层直接调用（:711），重复执行（用户再点一次 Run Script、ACT 重载）→ 端口冲突 → 同上静默失败，无单例保护。

对一个要跑在人机共享工作站上的常驻服务，这是硬伤。

### P1-5 迭代成本被低估：每轮都要重开 Mechanical

`setup_and_solve_beam` 每次都 `Refresh()` + `Edit(Interactive=True)`（:413-421）。真实模型 Mechanical 启动 30~60 秒，且刷新会关闭用户当前打开的 Mechanical 窗口。所谓"随时手动调整参数开启下一轮迭代"的体验，实际是"每轮等一分钟、窗口被关一次"。

---

## 5. P2 —— 代码级缺陷（不致命，但会咬人）

| # | 位置 | 问题 |
| :--- | :--- | :--- |
| P2-1 | `_escape_py_path`（:124） | 反斜杠加倍后又放进 **raw string**（`r"{OUT}"`，:316/:390/:495），生成 `C:\\Users\\...` 双分隔符。本地路径靠 Win32 归一化能容忍，**UNC/网络 `%TEMP%` 会坏** |
| P2-2 | `WaitOne` 超时（:642） | 超时后 `item` 留在队列中，UI 线程之后仍会执行（`TryDequeue` 不看时间戳），陈旧指令"事后生效"，且结果无人接收 |
| P2-3 | 字符串拼装代码（:434-:503） | 材料名/NS 名直接插值进子进程源码，只转义了双引号；`System.Web.Extensions` 未考虑的字符、含 `\` 的名字会破坏生成的脚本。应改为参数化（写 JSON 参数文件，子脚本读） |
| P2-4 | 协议 | 客户端不复核响应 `id`；`recv` 一遇 `\n` 即 break，未校验报文完整性；无版本握手 |
| P2-5 | 单连接串行 accept（:617-656） | 一个客户端连着不发送，第二个客户端就被永久阻塞；并发/多 AI 客户端不可用；无连接数上限、无队列上限（无背压） |
| P2-6 | 状态与数据 | 无 `Save()`、无工程备份、无 undo、无审计；AI 出错留下半改状态；`_get_target_system` 多系统时盲取 `systems[0]`（:111） |
| P2-7 | 幂等边界 | 只清理 `AI_` 前缀节点；用户改了几何后 `NS_FixedFace` 失效，代码只会抛"not found"，无自愈；用户若把对象命名为 `AI_xxx` 会被误删 |
| P2-8 | 工程化 | 无 `tests/`、无 CI、无 mock；`docs/ds-design.md` 是**空文件**却被提交；无 LICENSE |
| P2-9 | 客户端 | `timeout=600` 是 socket 级硬上限，长求解会先抛 `socket.timeout`（不是 `AnsysBridgeError`，PoC 的异常处理接不住） |

---

## 6. 文档可信度核查（这条比代码 bug 更值得警惕）

评审对小样本做了**反算校验**，结论是：示例响应不是真实运行产物。

**6.1 示例响应与示例参数自相矛盾**

文档 §5.2 的示例请求是 `force_z_newton: -1000.0`，示例响应是 `0.18245 mm / 29.871 MPa`。按悬臂梁理论（100×20×10 mm，固支于 X=0，端部 -Z 集中力）：

| 材料 | 端部挠度 δ=F·L³/(3EI) | 固端应力 σ=M·c/I |
| :--- | :--- | :--- |
| E=200 GPa（钢） | **1.000 mm** | **300.0 MPa** |
| E=110 GPa（Ti-6Al-4V，即文档 §6 让用户填的 1.1e11 Pa） | **1.818 mm** | **300.0 MPa** |
| E=68.9 GPa（Al 6061） | **2.903 mm** | **300.0 MPa** |

反解文档中的数字：`σ=29.871 MPa` 对应 **F≈99.6 N**；`δ=0.18245 mm` 在 F≈100 N 下对应 **E≈109 GPa**。两个数字彼此自洽，但与文档自己给出的 `-1000 N` **差正好 10 倍**。

结论：示例 JSON 是**手写/旧参数残留**，不是那次运行的真实输出。同理，`mesh_nodes: 1683 / mesh_elements: 320` 也与"5mm 网格 + 100×20×10 长方体"对不上（该尺寸下 5mm 六面体约 160 单元 / 315 节点；320 个六面体应约 525 节点，320 个四面体应约 80 节点，1683/320 这个组合不成立）。

**6.2 其他表述问题**

- "GUI 完全自由可点""零卡顿"：只在空闲期成立，求解期必然冻结（P0-4）；
- "100% 免配置即插即用""已内置的坑点"：坑点清单（BOM、`json` 缺失、NS 前缀过滤、`SendCommand` 不能回传变量、中文组名）**确实都是真实世界的真坑**，说明作者有 Ansys 实操经验；但"已内置=已验证"是偷换；
- 仓库中**没有任何**运行日志、截图、示例工程、录屏、traceback 存档。"实测"二字无证据支撑（`.gitignore` 还主动忽略了 `*.wbpj`/`*_files/`，等于把可复现证据排除在版本库外）；
- `docs/ds-design.md` 为空文件被提交两次。

这不代表作者造假，但意味着：**这份文档只能当设计说明读，不能当验收依据**。

---

## 7. 我实际验证了什么 / 没验证什么

**已验证（本地可复现）**
- 用 300 行 mock 服务端模拟 `.wbjn` 的报文格式，跑通 `ansys_client` 全部 9 个方法、错误分支、BOM/`\r\n` 分帧；
- 2000 次连续 RPC 无泄漏/无错帧，单次含 TCP 建连约 3.9 ms（本地）；
- `poc_human_ai_collab.py` 五阶段向导以管道输入完整跑通到阶段 4（mock 未实现 `create_isotropic_material` 而中止，属预期）；
- Python 3 侧 `py_compile` 通过；协议层设计（行分隔 JSON、`utf-8-sig` 双保险）无问题。

**没验证（也是本报告所有 Ansys 侧结论的性质）**
- 任何 Ansys 2020 R2 行为：Timer 是否 tick、`RunScript`/`SendCommand` 是否存在与是否同步、Engineering Data 材料 API 签名、SpaceClaim 包围盒单位、Refresh 与编辑态互斥、求解时长。

**公允评价**：客户端 SDK 写得干净、零依赖、直接给了 Function Calling schema，是可用的；线程模型的"网络在后台、API 在 UI 线程"这个直觉是对的，这与网上大多数"在 Workbench 里开个 socket 死循环"的失败写法有本质区别。问题不在思路，在**没落地验证**。

---

## 8. 建议的验证计划（先花 3~5 人日，再谈产品化）

按"能杀死项目"的顺序排，每条都给了判定标准与失败后动作。

| # | 检查点 | 判定标准 | 失败后 |
| :--- | :--- | :--- | :--- |
| 1 | `-I -R` 后 Timer 是否 tick（写 tick.log） | 10 秒内 ≥40 行 | 转 ACT 扩展（P0-1） |
| 2 | HUD 是否出现、Workbench 是否仍可拖拽/点菜单 | 手动操作无卡顿 | 换 `DispatcherTimer` / `Application.Idle` |
| 3 | `Edit(IsSpaceClaimGeometry=True, Interactive=True)` + `RunScript` 是否合法、是否阻塞、能否 `Exit()` | 脚本跑完、SC 窗口可见、`Exit()` 后 Geometry 变为 UpToDate | 改用 `SpaceClaim.exe /RunScript` 独立进程驱动 |
| 4 | 子脚本→临时文件→父进程读取的时序（加轮询） | 3 秒内读到合法 JSON | 改同步 `SendCommand` 返回值或进程内共享 |
| 5 | 上游编辑态下 `Model.Refresh()` 的真实行为 | 明确：报错/静默/成功，记下错误码 | 加"准入检查 + `Exit()` 配对"，或只在 Mechanical 关闭时刷新 |
| 6 | `CreateMaterial` + 两次 `SetData` 后材料是否真的可赋给 Body | 材料出现在 Mechanical 材料列表且求解器接受 | 改用 Mechanical 侧 `Model.Materials` 或 XML 导入 |
| 7 | 真实求解一次，与解析解对比 | δ≈1.0 mm / σ≈300 MPa（钢，±15%） | 校准几何/单位/载荷方向 |
| 8 | 断网/杀客户端/端口占用/重复启动 | HUD 变红并给出可读错误 | 补健康检查与单例 |

第 1、5 条只要有一条失败且无替代，**整个"同屏共建"路线应判 No-Go，转 §2.2 的数据契约式方案**。

---

## 9. 若继续推进的路线建议

**阶段 0（1 周，spike）**：只做 §8 的 1/3/5 三条，其余用假数据。产出：tick.log、SC 截图、Refresh 行为记录。

**阶段 1（3~4 周，可演示 PoC）**
1. 桥迁入 **ACT 扩展**（project scope），保留"双击图标即自动挂载"的体验，同时获得生命周期钩子、单例、菜单开关；
2. 子进程通信改为"参数 JSON 进、结果 JSON 出 + 轮询 + 超时 + 结构化错误"；
3. 长任务异步化：`submit_job` / `poll_job` 两段式，桥不再阻塞主线程等求解；
4. 增加 `ping` 心跳 → HUD 红/黄/绿三态，线程异常必须可见；
5. 客户端补 `tests/`（mock 服务端已证明可行，成本极低）+ 超时分级。

**阶段 2（3~4 人月，产品化）**
1. 抽一层 `Transport` + `Tool` 抽象，同一套工具 schema 同时映射 **2020 R2 IronPython** 与 **2023 R2+ / PyMechanical**，避免被版本锁死；
2. 补状态差异模型（人改了什么 / AI 改了什么 / 如何合并）、工程 checkpoint/回滚、审计日志；
3. 安全：默认 `127.0.0.1` + 共享密钥 + 可选 mTLS，`exec_custom_script` 默认关闭；
4. 定义 20~40 个领域原子工具（文档 §7 的方向正确，但这是产品主体工作量，不是"扩充"）；
5. 许可与并发策略（长驻桥 = 长占交互许可，需与 IT 对齐）。

**工作量参考**：spike 3~5 人日；可演示 PoC 3~4 周（1 名熟悉 Workbench 脚本的工程师）；生产级 3~4 人月 + 持续维护。

---

## 10. 最终判断

| 问题 | 回答 |
| :--- | :--- |
| 这个项目值得做吗？ | **值得**。2020 R2 的 AI 共驾是真空白，PyAnsys 又要求 2024 R2+，方案填的是真需求 |
| 现在这份代码能拿去做演示/交付吗？ | **不能**。P0-2/P0-3 是两个高置信的必现失败点，P0-1 是未验证的支点 |
| 技术上是不是死路？ | **不是**。路线正确，且文档列出的 5 个坑都是真坑；缺的是"在真机上把这 5 个假设变成事实" |
| 最大风险是什么？ | 不是代码，是**把设计文档当成了验证结论**。建议立即停写文档，先做 §8 的 1/3/5 三条 |
| 建议决策 | **Conditional Go**：先批 1 周 spike（只验证 P0-1/P0-2），通过则进 3~4 周 PoC；不通过则转数据契约式降级方案 |

---

### 附：本报告引用的关键代码位置

- 线程模型与调度：`ansys_bridge/bridge_server.wbjn:567-602`（UI tick）、`:608-656`（TCP 线程）、`:690-708`（启动）
- 交互编辑与刷新：`:261`、`:320`、`:341`、`:343-344`、`:413-421`
- 子进程回传：`:316-323`、`:390-397`、`:495-508`
- 路径与插值：`:124`、`:316`、`:390`、`:495`、`:497-502`
- 协议与客户端：`ai_controller/ansys_client.py:36-68`
- 示例数据矛盾：`docs/ARCHITECTURE_AND_GUIDE.md:167-195` vs `:245-247`

---

# 附录 A：v2 加固版复核（Gemini 修正后）

- 复核对象：`bridge_server.wbjn`（711 → 1,105 行）、`ansys_client.py`（229 → 307）、`poc_human_ai_collab.py`（171 → 169）、新增 `act_extension/`、`install_act_extension.bat`、`tests/`、文档（256 → 211 行）
- 复核方式：读全量 diff + 跑它自己写的测试 + 用 mock 服务端复跑 PoC + 对新增的 ACT 链路做静态推演 + 子脚本拼装结果的语法校验
- 一句话结论：**修复的诚意和方向都是对的，参数化 IPC 那一块是真本事；但推荐模式（ACT）目前装上去跑不起来，而且它把 3 个未验证假设写成了"规范事实"。可行性结论仍是 Conditional Go，只是风险从"代码写错"变成了"环境假设没验证"。**

## A.1 上轮 17 条问题的处置核对

| 上轮编号 | 问题 | 本轮处置 | 复核结论 |
| :--- | :--- | :--- | :--- |
| P0-1 | `-I -R` 脚本线程/消息泵未证实 | 改为 ACT 优先，保留 `-I -R` | **未解决**：只是换了个更可能成立的宿主；ACT 入口当前有致命 bug（N1），且 ACT 的 API 环境未验证（N3） |
| P0-2 | 交互编辑与 Refresh 时序冲突 | 加 `_safe_exit_spaceclaim/_safe_exit_mechanical` + 状态机 | **部分修复**：只跟踪"桥自己打开的"编辑器，见 A.3 盲区 |
| P0-3 | 子脚本写文件后立即读，无轮询无错误回传 | `current_sub_req/resp.json` + 轮询 + 顶层 try/except + 原子改名 | **真修**（本轮最有价值的改动）。残留：超时偏紧、无 nonce（N6/N9） |
| P0-4 | UI 线程同步求解 → 冻结 + 600s 超时 | 不改，改为 1800s 并如实写进 §2.3 | **已澄清**（物理事实不变，文档不再撒谎） |
| P1-1 | 人机交接只是提示不是锁 | 模态弹窗检测 + `[⏸ 人工独占]` 按钮 | **部分修复**：模态检测只能看见 WinForms 窗体（见 A.3）；按钮是手动的；且锁把 ping 一起挂了（N5） |
| P1-2 | 无认证 + 0.0.0.0 + 任意代码执行 | 默认 127.0.0.1 + `ANSYS_BRIDGE_TOKEN` + `exec` 默认关 | **真修** |
| P1-3 | 关键 Ansys API 真实性未验证 | 把 `SetData` 合并、`json` 兜底转 `.NET Dictionary` | **未解决**：`RunScript`/`CreateMaterial`/包围盒单位原样未验；`SetData` 形状仍无依据（N10） |
| P1-4 | 故障全静默 | 运行日志 + tick 日志 + 单例 + 绑定失败红灯 | **真修**（小瑕疵 N7/N8） |
| P1-5 | 每轮重开 Mechanical | `force_refresh=False` + 零重启路径 | **真修** |
| P2-1 | 路径反斜杠转义 + raw string | 子进程自己用 `Path.GetTempPath()` 定位 | **真修** |
| P2-2 | 超时请求事后"诈尸" | `try_mark_cancelled` + 出队前跳过 | **真修** |
| P2-3 | 材料名/NS 名拼进源码 | 参数写 JSON，子脚本读 `PARAMS` | **真修**（彻底） |
| P2-5 | 单连接串行 accept | 每连接一线程 + 32 深度背压 | **真修** |
| P2-6 | 无保存/回滚 | 新增 `save_project` | **部分**：仍无 undo / 工程备份 / 失败回滚 |
| P2-8 | 无测试、无 CI、空文档 | 新增 6 个协议测试；空 `ds-design.md` 仍在 | **部分真修**：只覆盖客户端，服务端 0 覆盖 |
| §6 | 文档示例数字造假 | 明确标注"理论示意，非真机实跑"，数值校准为 1.82 mm / 300 MPa | **真修**（这是本轮我最认可的一条） |

## A.2 本轮新引入的、会直接卡住的问题

> ⚠️ **更正（见 A.8）**：下面的 N1、N2 两条经原始源码复核后**判定为审查者误判，已撤回**。当时的判断依据是"Py2 的 exec 是语句"与"script src 相对 XML 目录解析"，两条都不成立。保留原文是为了留下判断痕迹，**请勿照此修改代码**。

### N1【P0·仅 ACT 路径】`main.py:38` 的 `exec(...)` 是元组，IronPython 2.7 下必然 TypeError —— **❌ 本条已作废，见 A.8**

```python
exec(compile(code_str, bridge_path, "exec"), globals())
```

Python 2 的 `exec` 是**语句**不是函数，语法是 `exec or_expr`。这里 `or_expr` 解析成元组 `(code_obj, globals_dict)`，而 `exec` 只接受字符串/文件/code 对象 → `TypeError: exec: arg 1 must be a string, file, or code object`。

结果：`on_project_init` 进 except → 打一行日志 → 扩展静默失效，用户看到的是"装了插件但没有任何悬浮窗"，而且**没有任何红灯提示**（因为根本没走到 `start_bridge`）。

正确写法（2.7 兼容）：
```python
exec compile(code_str, bridge_path, "exec") in globals()
```
验证成本：在装了 2020 R2 的机器上 `manage extensions` 勾选后看有没有 HUD，10 秒。CLI 路径（`-I -R`）不受影响。

### N2【P0·仅 ACT 路径】安装布局错位，`<script src="main.py">` 指不到文件 —— **❌ 本条已作废，见 A.8**

`install_act_extension.bat:16-17`：

```
copy AICopilotBridge.xml → %APPDATA%\Ansys\v202\ACT\extensions\AICopilotBridge.xml
copy main.py             → %APPDATA%\Ansys\v202\ACT\extensions\AICopilotBridge\main.py
```

ACT 的 `script src` 是**相对 XML 文件所在目录**解析的，于是会去找 `extensions\main.py` —— 不存在。XML 和它的脚本必须同级（惯例是整个扩展放在 `extensions\AICopilotBridge\` 里）。修法：把 XML 也 copy 进 `%TARGET_SUBDIR%`，`TARGET_ROOT` 下不要放裸 XML。

### N3【P0·架构级】ACT 的 Python 环境是否暴露 `.wbjn` 日志脚本的全局函数，未验证

`bridge_server.wbjn` 全部工具函数都直接调用**日志脚本注入的全局函数**：`GetAllSystems()`、`GetTemplate()`、`GetSystem()`、`Save()`。而 ACT 脚本拿到的是 `ExtAPI.*` 那套对象模型。这两者是不是同一个脚本宿主、journal 全局函数在 ACT 回调里是否可见，是"ACT 复用同一份核心代码"能否成立的**唯一前提**。

若不成立：HUD 绿灯、tick 正常、但 `ping` 就报 `NameError: GetAllSystems`，所有工具全废。这比 N1 更隐蔽（看起来"桥起来了"）。

判定方法：在 ACT 回调里 `print(globals().keys())` / 直接调 `GetAllSystems()`，1 分钟。

### N4【P1·仅 ACT 路径】`__file__` 可能未定义，且 `ExtAPI.Extension` 是 Mechanical 概念

`main.py:20-26` 的 `ext_dir = os.path.dirname(os.path.abspath(__file__))` **不在 try 内**。ACT 用 `exec` 加载脚本时不保证注入 `__file__` → `NameError` 直接冒泡。`ExtAPI.Extension.InstallDir` 在 Mechanical ACT 里成立，Project 作用域是否有同样对象存疑。建议：`ext_dir = globals().get("__file__")` 兜底 + `os.getcwd()` 再兜一层，并把整段包进 try。

## A.3 三个"看起来修了、实际有盲区"的地方

**盲区 1：`_EDITOR_SESSION` 是个自欺欺人的状态表。** 它只在桥自己调 `Edit(Interactive=True)` 时置 True（`:475`、`:570`、`:639-642`）。**用户手动从 Workbench 双击打开的 Mechanical / SpaceClaim 根本不在表里**。于是 `tool_sync_and_open_mechanical` 的 `if _EDITOR_SESSION["mechanical_open"]` 为 False，直接在用户正开着的 Mechanical 上 `model_comp.Refresh()` —— 这正是 P0-2 想修的那个崩溃场景，只是从"必现"变成"取决于用户是怎么打开的"。

更险的是反方向：`_safe_exit_mechanical` 会对用户正在编辑、且有未保存改动的 Mechanical 调 `Exit()`，**可能弹保存确认模态**，而这个模态是在 Timer Tick 里弹的 —— HUD 冻结，且"人工独占锁"此时已经拦不住了。

**盲区 2：模态弹窗检测只能看见 WinForms 窗体。** `_has_open_modal_dialog` 遍历 `WinForms.Application.OpenForms` 并看 `frm.Modal`（`:782-789`）。Workbench 2020 R2 的 Project Schematic 是 WPF，Engineering Data 的属性编辑页也是 WPF —— 它们**不会**出现在 `Application.OpenForms` 里。所以"用户正在填参数时 AI 自动避让"这条承诺，命中率大概率接近 0（除非那个窗体恰好是桥自己创建的）。真正的实现要靠 `ExtAPI.Application` 的模态状态或 UI 自动化，不是 OpenForms。

**盲区 3：`[⏸ 人工独占]` 锁连 `ping` 一起挂起。** `_on_ui_timer_tick` 在锁定时 `return`（`:833`），是"出队前"返回 —— ping 也是一个队列项，于是健康检查在锁定期必然 10 秒超时，客户端会报"桥无响应"。建议 ping/tick 状态走旁路（不进队列、直接由 Tick 写共享字段，客户端读文件或走独立只读动作）。

## A.4 其余残留（P2 级，不阻断但会被咬）

| # | 位置 | 问题 |
| :--- | :--- | :--- |
| N5 | `:833` | 见盲区 3 |
| N6 | `:241-249` | 请求/响应固定文件名、无 nonce。上一次超时的子进程迟到写回，会被下一次调用当成本次结果（串号）。建议响应里带 `req_id`，父进程校验后再接受 |
| N7 | `:145`、`:822` | `_TICK_COUNTER` 从不在 `start_bridge` 归零，但 `tick.log` 每次启动被删。重启后 `tick<=50` 分支跳过，只剩每 300 tick 一行 —— 文档 Spike 步骤 1 的"存在 tick=1..50 连续记录"判据会误判为失败 |
| N8 | `:1066` | 绑定失败后点工具栏重试，会再 `CopilotHudForm()` 一个新的，旧红色悬浮窗仍留在屏幕上 → 两个 HUD |
| N9 | `:236`、`:606-610` | 轮询超时默认 10s，`inspect_mechanical` 也用 10s。冷启动 SpaceClaim / Mechanical 30-60s 是常态；若 `RunScript`/`SendCommand` 实际是异步的（见 N10），这里必炸 |
| N10 | `:265-276` | 轮询用 `ReadAllBytes(...).Length` 判断文件稳定性，但子进程是 tmp→rename 原子写，本不需要；真正需要的是"这个响应是不是我这次要的"（N6） |
| N11 | 文档 §2.3 / §4.3 / §4.4（`:82`、`:115`、`:116`） | 把三条**未验证**假设写成了"规范"：`SendCommand/RunScript` 同步阻塞、`GetBoundingBox` 恒定返回米、`SetData` 双变量形状。这三条一条不成立就要改代码。建议改回"待真机确认"，并在代码里加断言（如打印 `MinCorner.X` 看是 0.1 还是 100） |
| N12 | `:557` | `close_spaceclaim_first` 默认 True：每次 sync 都无条件 `Exit()` 几何容器，哪怕用户此时正在 SpaceClaim 里手动改模。建议改成"仅当桥自己开的才自动退，否则只警告" |

## A.5 我这次实际验证了什么

| 验证项 | 结果 |
| :--- | :--- |
| `python3 -m unittest discover -s tests -v` | **6/6 通过**，5.3s |
| `AICopilotBridge.xml` XML 良构 | 通过 |
| `py_compile` 三个 .py | 通过 |
| `bridge_server.wbjn` 全量语法树（Py3 `ast.parse`） | 通过（无 Py2 专有语法错误） |
| 子脚本拼装：4 段 body + bootstrap 按 `_run_child_ipc_script` 的规则拼好后 `ast.parse` | **全部合法** → 参数化 IPC 的拼装逻辑本身是对的 |
| v2 mock 服务端 + 真实 `ansys_client` + 五阶段 PoC | 端到端跑通（含 tick_count、分级超时、token 分支） |
| 文档力学数值 | 已校准为 1.82 mm / 300 MPa，与解析解一致 |

**没验证的仍然一样：整份 1,105 行服务端在 IronPython 2.7 里一行都没执行过。** 测试套件 100% 是客户端 mock 测试，对服务端零覆盖——这不是批评（离线环境只能这样），但"7 个脚本 + 6 项测试全部通过"这句话容易被误读成"验证过了"，实际上验证的是**客户端的协议解析**和**语法**。

## A.6 现在的真机最小验证清单（30 分钟，比文档的 6 步验收更前置）

按"能杀死方案"排序，每条都要看**输出**而不是看窗口：

1. **扩展能否加载**：Manage Extensions 里出现 `AICopilotBridge`，顶部出现工具栏。（若没有 → 见 A.8 的 N2'/N4，6 行可修）
2. **HUD + tick**：右上角出现悬浮窗；`%TEMP%\ansys_2020r2_ai_bridge\tick.log` 有连续行。（证明消息泵成立 = P0-1 通过）
3. **journal API 可见性**：工具栏 Start 后 `ping` 返回 `tick_count > 0` 且 `system_count` 不报 `NameError`。（证明 N3 成立）
4. **SpaceClaim 两个假设**：调一次 `build_demo_beam_in_spaceclaim`，看返回里有没有 `NS_FixedFace`；失败时把 `face.Shape.GetBoundingBox(Matrix.Identity).MinCorner.X` 打出来，确认单位是 0.1 还是 100。（P1-3 的两条核心假设）
5. **P0-2 盲区实测**：先手动双击打开 Mechanical，再去 GUI 里改一个材料属性，然后让 AI 接管。看会不会报"单元格被锁"。（验证盲区 1 是否真实存在）

前 3 条 10 分钟，全过则整个"同屏共建"路线基本成立；第 4、5 条决定要改多少代码。

## A.7 复核后的判断

| 问题 | v1 | v2 |
| :--- | :--- | :--- |
| 代码方向 | 对 | 对，且工程化补齐了一大截 |
| "跑得通"的证据 | 0 | **仍然 0** |
| 主要失败模式 | 按代码顺序推演就必炸（P0-2/P0-3） | 换成"装上去静默失效"（N3 + N2'，见 A.8） |
| 文档诚实度 | 数字造假 | **已诚实标注**（明显改善） |
| 决策 | Conditional Go | **Conditional Go，不变** |

**给下一轮的建议顺序**：先修 A.8 的 N2'/N4（6 行），再做 A.6 的 1→2→3；这三条过了再谈 P0-2 盲区和 `SetData`。在这之前，不要再往 `bridge_server.wbjn` 里加功能——它已经 1,105 行了，而验证过的行数是 0。**先把"能不能跑"变成事实，再谈"跑得好不好"。**

## A.8 更正与争议裁决（v2.1）

### A.8.1 先认错：N1、N2 两条是审查者误判，撤回

Gemini 的反驳成立。我去拉了原始源码和真实 ACT 扩展仓库复核，结论如下——**两条 P0 都是我记错，不是它写错**。这也说明单凭"记得的规范"就给 P0 是危险的；下面留证据，任何人可复核。

#### N1 撤回：Python 2.7 的 `exec` 明确支持元组解包（CPython 与 IronPython 都支持）

CPython 2.7 `Python/ceval.c` 的 `exec_statement()` 第一段就是这段"backward compatibility hack"：

```c
if (PyTuple_Check(prog) && globals == Py_None && locals == Py_None &&
    ((n = PyTuple_Size(prog)) == 2 || n == 3)) {
    /* Backward compatibility hack */
    globals = PyTuple_GetItem(prog, 1);
    if (n == 3)
        locals = PyTuple_GetItem(prog, 2);
    prog = PyTuple_GetItem(prog, 0);
}
```

来源：`https://raw.githubusercontent.com/python/cpython/2.7/Python/ceval.c`

IronPython 2.7 同样实现了它（`PythonOps.UnqualifiedExec`，注释直说 "if the user passes us a tuple we'll extract the 3 values out of it"）：

```csharp
if (code is PythonTuple codeTuple && codeTuple.__len__() > 0 && codeTuple.__len__() <= 3) {
    code = codeTuple[0];
    if (codeTuple.__len__() > 1 && codeTuple[1] != null) { globals = codeTuple[1] as PythonDictionary; ... }
    if (codeTuple.__len__() > 2 && codeTuple[2] != null) { locals = ... } else { locals = globals; }
}
```

来源：`https://raw.githubusercontent.com/IronLanguages/ironpython2/master/Src/IronPython/Runtime/Operations/PythonOps.cs`

所以 `main.py:38` 的 `exec(compile(code_str, bridge_path, "exec"), globals())` 在 IronPython 2.7 下**正常工作**，而且它恰好是 Py2/Py3 双兼容写法；我建议的 `exec ... in globals()` 反而会让 Python 3 语法检查直接报错。**按我的 N1 去改会把对的改坏。**

#### N2 撤回：ACT 就是"根层同名 XML + 同级同名文件夹"，`script src` 相对该文件夹解析

我拉了三个真实 ACT 扩展仓库，布局全部与 `install_act_extension.bat` 一致，且 XML 里写的都是裸文件名：

| 仓库 | XML 位置 | 脚本位置 | XML 里的 `script src` |
| :--- | :--- | :--- | :--- |
| `FFFFatCAT/AnsysACT` | `HiFive.xml` | `HiFive/HiFiveMain.py` | `src="HiFiveMain.py"` |
| `kpestov/ANSYS_ACT_CFturbo_TurboGrid` | `CFturboAddOn.xml` | `CFturboAddOn/main.py` | `src="main.py"` |
| `MSchwarz1280/AnalysisHub` | `AnalysisHub.xml` | `AnalysisHub/main.py` | `src="main.py"`，且 `<interface context="Project">` |

第三个就是 **Project 作用域**，和本项目场景完全一致 → `%APPDATA%\Ansys\v202\ACT\extensions\AICopilotBridge.xml` + `extensions\AICopilotBridge\` 的做法是**对的**。我把"插件系统习惯上相对 XML 目录解析"当成了 ACT 的规则，属于用一般经验替代了具体事实。

### A.8.2 撤回两条 P0 后，真正剩下的 ACT 路径问题（N2'/N4，同一处 6 行）

`main.py:20-30` 取 `bridge_server.wbjn` 的方式仍有两个真问题，只是不是"布局错"：

```python
ext_dir = ExtAPI.Extension.InstallDir          # ① InstallDir 语义未知
...
ext_dir = os.path.dirname(os.path.abspath(__file__))   # ② __file__ 在 ACT 里可能不存在，且不在 try 内
bridge_path = os.path.join(ext_dir, "bridge_server.wbjn")  # ③ 差一层就找不到
```

- `AnalysisHub`（同为 Project 作用域）的写法是 `os.path.join(ExtAPI.Extension.InstallDir, "AnalysisHub")` —— 说明 **`InstallDir` 很可能指向 `extensions\` 根，而不是扩展子目录**。若真是这样，`bridge_server.wbjn` 会去 `extensions\` 下找，而安装脚本把它放在了 `extensions\AICopilotBridge\` → `open()` 抛 `IOError` → `oninit` 吞掉 → **静默失效**。
- `AnalysisHub` 同时把 `__file__` 放在 try/except 里兜底，反证"ACT 下 `__file__` 未必存在"是真风险（我的 N4 成立，但 Gemini 给的 API 名 `ExtAPI.ExtensionManager.CurrentExtension.InstallDir` 不是真实 Project 扩展用的那个）。

建议改法（6 行，`__file__` 优先，全部包 try）：
```python
base = None
try:
    base = os.path.dirname(os.path.abspath(__file__))
except Exception:
    pass
if not base:
    try:
        base = ExtAPI.Extension.InstallDir
    except Exception:
        base = os.path.join(os.environ["APPDATA"], "Ansys", "v202", "ACT", "extensions", "AICopilotBridge")
bridge_path = os.path.join(base, "bridge_server.wbjn")
if not os.path.exists(bridge_path):
    bridge_path = os.path.join(os.path.dirname(base), "AICopilotBridge", "bridge_server.wbjn")
```

### A.8.3 对 Gemini 其余各条的裁决

| Gemini 的观点 | 我的裁决 |
| :--- | :--- |
| N4（`__file__` / API 路径差异） | **接受**，且用真实项目代码替它补了证据（见 A.8.2）。唯一修正：API 用 `ExtAPI.Extension.InstallDir`，不是 `ExtensionManager.CurrentExtension` |
| 盲区 1 + N12（`_EDITOR_SESSION` 看不见用户手动打开的窗口） | **完全同意**，这条是全篇最深刻的一条。补充：反方向的强关风险更大——`Exit()` 会关掉用户未保存的 Mechanical，且保存确认框是在 Timer Tick 里面弹的，此时"人工独占锁"已经拦不住 |
| 盲区 3 / N5（`ping` 被锁挂起） | **同意做法，但补一个硬约束**：`tool_ping` 现在会调 `GetAllSystems()`，**必须跑在 UI 线程**。所以"旁路秒回"不能直接复用现有 handler，得新增一个只读内存状态的轻量动作（`alive`），且绝不能碰任何 Ansys API；客户端的 `ping` 语义也要相应改成"进程存活 + tick 增量"两段判定 |
| 盲区 2（用 `IsWindowEnabled(MainWindowHandle)` 通杀 WPF 模态） | **同意，比 `OpenForms` 强**。两点边界：① `Process.GetCurrentProcess().MainWindowHandle` 在窗口未就绪时可能为 0，要有 fallback；② 它只能检测"主窗口被禁用"，检测不到"AI 自己触发 `Exit()` 后弹的模态"——那种情况要靠"先问用户再 Exit"而不是检测 |
| N6/N7/N8（`sub_id`、`_TICK_COUNTER` 归零、HUD 泄漏） | **同意**，都是 10 行以内的确定性修复 |
| N3 / N11 只能真机判 | **同意**，这是当前唯一真正的 P0 |

### A.8.4 对"两件最小动作"的意见：方向同意，但探针要先把判据写死

我不反对"停止堆功能、先上真机"，这也是 A.7 的结论。但 `spike_probe.wbjn` 如果只是"打印一堆东西"，跑完仍然无法判定通过与否——**探针的价值 100% 在判据**。建议报告字段与判定标准如下（`spike_report.json`）：

| 字段 | 怎么取 | 通过判据 | 不通过意味着 |
| :--- | :--- | :--- | :--- |
| `tick_lines_5s` | WinForms Timer 每 200ms 追加一行，5 秒后数行数 | ≥ 20 | 消息泵不成立 → 整套 UI 线程调度报废（P0-1 实锤） |
| `globals_has` | `[k for k in ("GetAllSystems","GetTemplate","GetSystem","Save") if k in globals()]` | 4 个全在 | ACT 作用域拿不到 journal 全局函数 → ACT 只能当启动器，不能复用核心逻辑（N3 实锤） |
| `sc_bbox` | SpaceClaim 里打印 body 与 X=0 面的 `GetBoundingBox` 极值 | 约 `0.1 / 0.02 / 0.01`（米） | 若打出 `100 / 20 / 10` → 是毫米，容差与比较式全要改（N11 之一） |
| `sendcmd_sync` | 子脚本先 `time.sleep(2)` 再写文件，记录 `SendCommand` 返回与文件出现的时刻差 | 返回时文件已存在 → 同步 | 返回早于文件 → 异步，则 10s/30s 轮询必须改成分级等分钟级（N9 加重） |
| `ed_reuse` | 用户手动开 Mechanical 后调 `sync_and_open_mechanical` | 无"单元格被锁"错误 | 报错 → 盲区 1 实锤，必须加"检测真实编辑态 + 求用户确认" |

这五项里 1、2 决定"这套架构能不能用"，3、4、5 决定"要改多少代码"。**先只做 1、2，10 分钟；不通过就别做 3、4、5 了。**

### A.8.5 修正后的优先级

| 级别 | 事项 | 成本 |
| :--- | :--- | :--- |
| P0（唯一） | 真机验证 `tick` 与 `globals_has`（A.8.4 第 1、2 项） | 10 分钟 |
| P0' | `bridge_server.wbjn` 路径查找 + `__file__` 保护（A.8.2） | 6 行 |
| P1 | `ping` 旁路、`IsWindowEnabled` 模态检测、`sub_id`、真实编辑态检测 | 每人 10~30 行 |
| P2 | `_TICK_COUNTER` 归零、HUD 释放 | 各 2 行 |
| 待真机定 | SpaceClaim 单位、`SetData` 形状、`SendCommand` 同步性、`CreateMaterial` 签名 | 探针覆盖 |

**一句话**：我的两份 P0 被证伪，说明"离线推断框架行为"这种事我自己也会翻车；但这也正是 A.7 那句"先上真机"更硬的理由——**连审查者都能把两处常识记错，代码里那 1,105 行靠推理写出来的 Ansys 交互就更不该当成已成立。**

## A.9 v2.2 复核（Gemini 落地的 6 项修复 + 真机探针）

复核方式：逐条对着代码核（不看汇报），跑全部测试与语法检查，并对新引入的探针做逻辑推演。

### A.9.1 已核实真正修好的

| 项 | 证据 | 结论 |
| :--- | :--- | :--- |
| N4 / N2'（路径查找） | `_resolve_bridge_path()`：`ExtensionManager.CurrentExtension` → `ExtAPI.Extension` → `__file__` → `%APPDATA%` 四候选，每个候选再试两种相对位置，最后 `IOError` 显式抛出；`__file__` 已在 try 内 | **修好**，且比我建议的写法更稳 |
| N5（ping 被锁挂起） | TCP 线程在入队前直接回包（`action == "ping"` 分支），不经过 UI 队列 | **修好**，但语义变了，见 A.9.3-1 |
| N6（串号） | `System.Guid.NewGuid()` 作 `sub_id`，写进请求 JSON，子进程回写校验，父进程只接受 `sub_id` 匹配的响应 | **修好**（残留见 A.9.3-4） |
| N7（tick 不归零） | `start_bridge()` 里 `global ... _TICK_COUNTER` + `_TICK_COUNTER = 0` | **修好** |
| N8（HUD 双窗） | 重建前 `_HUD_FORM.Dispose()` | **修好** |
| N12（强关 SpaceClaim） | `force_close_spaceclaim` 默认 `False`，只关桥自己开的 | **修好** |
| 我误判的 N1/N2 | `exec(compile(...), globals())` 原样保留；ACT 根层 XML + 同名文件夹布局原样保留 | **没有被改坏** ✔ |

### A.9.2 我差点第三次犯同样的错（留档）

我本来准备把 `ctypes.windll.user32.IsWindowEnabled(...)` 判成"铁定死代码：IronPython 没有 ctypes"。去查了 IronPython 2 源码才收回：`Src/IronPython.Modules/_ctypes/` 是一整套 C# 实现的 ctypes，`NativeFunctions.cs` 里 `LoadLibrary` / `GetProcAddress` 都在，`windll.user32` 大概率可用。**这条不成立，不提。**

教训固定下来：这三轮里我两次错在"用记忆的规范替代一手源码"。凡是 P0 级论断，先拉源码或真实仓库，再下结论。

### A.9.3 仍未闭合 / 本轮新发现

**1【P1】`ping` 旁路之后，健康检查不再证明 UI 线程活着。**
`tick_count` 现在是"后台线程读到的旧值"：UI 冻在 10 分钟求解里时，ping 依然 1ms 秒回，但 tick 不涨。而 `poc_human_ai_collab.py` 阶段 1 还写着"`tick_count > 0` 即证明主线程 Timer 调度正常"——**这句话在旁路后不成立了**。建议：客户端连发两次 ping 比对 Δticks（或桥返回 `ui_alive`），探针判据也从 `tick_count > 0` 改成 `Δticks/Δt`。

**2【P1】`ctypes` 检测失败是静默的。**
`except Exception: pass` 之后，运维无法区分"当前没有模态"与"这台机器根本没有检测能力"。这是本轮唯一能通杀 WPF 模态的手段，建议首次失败时 `log_event("WARN", "ctypes modal probe unavailable: ...")` 一次即可，不要每次 tick 都刷。

**3【P0-残留，也是唯一没闭合的架构问题】盲区 1 没修。**
Gemini 自己把"`_EDITOR_SESSION` 看不见用户手动打开的窗口"列为最深刻的一条，并说"非 AI 打开的会话应返回可读提示"。实际代码里 `tool_sync_and_open_mechanical` 仍然是无条件 `model_comp.Refresh()`（只改了 SpaceClaim 那半边的强制关闭）。也就是说：**用户手动双击打开 Mechanical → 改材料 → 让 AI 接管 → 仍然是原来那个撞锁场景**。最小改法：Refresh 包 try/except，捕获后返回"疑似 Mechanical 已打开，请先关闭并保存后重试"的可读错误 + 日志，别只抛 traceback。

**4【P2】`sub_id` 已防串号，但"删旧文件再改名"的窗口期仍在。**
`_write_resp` 先删 `current_sub_resp.json` 再 `File.Move`。若上一轮超时的子进程此刻才写回，它会**删掉本轮刚写好的响应**，本轮就只能等到超时。彻底解法是按 sub_id 命名文件（`current_sub_resp_<sub_id>.json`），连删都不用删。

**5【P1】SpaceClaim 构建的轮询仍偏短。**
`build_demo_beam_in_spaceclaim` 用默认 `poll_timeout_sec=30`，而冷启动 SpaceClaim 30~60s 是常态。若 `RunScript` 是异步的（这恰好是探针要回答的问题之一），这里会在 SC 还没起来时超时。建议 SC 单独给 180s。

**6【P0-探针】`spike_probe.wbjn` 有三处会让它"测不出真东西"**

a. **测错了上下文（最严重）。** 探针是日志脚本（`-I -R` / File→Run Script），而在日志上下文里 `GetAllSystems` 必然为 True、`ExtAPI` 必然为 False。**N3 问的是"ACT 回调里能不能拿到这些全局函数"**，用日志脚本测等于没测，还会给出"符号都在"的错觉。必须在 ACT 扩展里加一个工具栏入口，把同一份探针跑一遍，并在报告里记 `context: "act" | "journal"`。

b. **SpaceClaim 读取竞态。** `geo.RunScript(...)` 之后立刻 `File.Exists(sc_out)`，然后立刻 `geo.Exit()`。大概率读不到；更糟的是会在 SC 还没执行脚本时把它关掉，甚至弹保存框卡住 UI。**这正是桥里刚用"轮询 + 超时"修掉的坑，探针又写回去了。** 必须轮询（≤120s）确认文件出现且大小稳定，再读、再 Exit。

c. **`material_api_ok` 只证明"没抛异常"**，不证明 `Values=[[E],[nu]]` 的形状对。建议把材料属性读回写进报告；读不回来就把字段改成 `"created_only"`，别给 `True`（否则这份"铁证"会骗人）。

另：探针会在用户工程里留下 `Spike_Test_Mat` 和一套系统（建议用完删掉或明确要求新工程）；报告字段 `spaceclaim_bbox_min_x` 实际存的是 `MaxCorner.X`，现场读报告容易误判单位。

**7【P2】A.8.4 的 5 项判据只落了 3 项。** 缺 `sendcmd_sync`（决定 30s 轮询够不够）与 `ed_reuse`（盲区 1）。后者恰好是唯一未闭合的架构问题，值得进探针。

**8【P2】新文件没进文档。** `ARCHITECTURE_AND_GUIDE.md` §5.1 目录树、§6 验收表、README 都没提 `spike_probe.wbjn`；运维拿到仓库不知道该先跑探针。

### A.9.4 现在能不能上真机

**能，而且应该马上。** 代码层面已经不存在"确定会挂"的阻断点了；剩下的未知全部是环境事实，而探针就是为了把它们变成事实。但**先跑探针、再跑 PoC**，否则 PoC 一失败会同时有五个可能原因。

建议顺序：
1. 新建工程，从 ACT 工具栏跑探针，再 `-I -R` 跑一遍，对比 `context` 字段；
2. 看四个值：`timer_ticks_in_2s ≥ 10`、`journal_symbols` 在 **ACT** 上下文里是否全 True、`spaceclaim_bbox_max_x` 是 `0.1` 还是 `100`、`material_api_ok` 是否真能读回；
3. 只有前两项过，才去跑 PoC。

**当前状态判断**：这轮把代码从"未验证原型"推进到了"待真机验证的工程件"。剩下的问题里，只有 A.9.3-3（手动打开的 Mechanical）和 A.9.3-6a（探针测错上下文）值得在跑真机前修掉，其余可以带着上机。
