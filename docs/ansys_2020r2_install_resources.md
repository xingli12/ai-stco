# Ansys 2020 R2 安装目录示例与 API 文档资源清单

> 探索对象：`D:\ProgramData\ANSYS Inc\v202`（Ansys 2020 R2 / Release 20.2 windows x64 安装目录）
> 探索日期：2026-12-27
> 定位：本项目为人机共建验证工程（Workbench + IronPython 2.7 桥接），本文档回答一个问题——**安装目录里到底藏着哪些可用的 examples 和 API 文档，以及它们各自在什么位置、什么格式、怎么用**。

---

## 1. 结论速览

| # | 资源 | 路径 | 类型 | 对本项目的价值 |
|---|------|------|------|----------------|
| 1 | **APDL 宏库（358 个 .MAC）** | `ansys\apdl\` | 源码级 API 示例 | ★★★★★ 直接可读的 APDL 代码 |
| 2 | **Mechanical Toolbar 导览脚本（31 个 .rc）** | `ansys\docu\en-us\tours\` | GUI 工作流教程 | ★★★★☆ Workbench/Mechanical 全流程步骤 |
| 3 | **命令帮助文本库（约 12.5 万行）** | `ansys\docu\en-us\msgtxt` | **可读的**命令级 API 文档 | ★★★★★ 纯文本，无需解压即可检索命令语义 |
| 4 | **示例模型数据集** | `ansys\data\models\` | inp/iges/mac/db | ★★★★☆ 可直接喂给求解器的输入样例 |
| 5 | **验证案例库（VM）** | `ansys\data\verif\` | dat 脚本 | ★★★☆☆ 标准算例与参考值 |
| 6 | **GUI 定制脚本** | `ansys\gui\scripts\` + `gui\en-us\resources\*.hlp` | Tcl / EUI 源码 | ★★★☆☆ GUI 对话框与定制机制源码 |
| 7 | **CAD 导入测试文件** | `ansys\ac4\examples\` | par/sat/catia/ug/para | ★★☆☆☆ 各 CAD 格式互导测试 |
| 8 | LS-DYNA 三卷手册 PDF | `ansys\docu\` | PDF | ★☆☆☆☆ 仅 LS-DYNA，与主线无关 |

**关键发现**：ANSYS 官方帮助系统是编译的二进制索引（`msgcat`/`msgidx`/`msgfnm` 为二进制），但 **`msgtxt` 是纯文本**——每个命令的帮助说明以 `命令名.编号 {{ 文本 }}` 的格式存储，可直接用 `rg`/`grep` 检索，是本地可用的"离线命令词典"。详见第 4.1 节。

**关键缺失**：Fluent 安装目录中**没有** UDF C 头文件（`udf.h` 不在安装目录，`fluent\include\` 下只有 `string_safe.h`）；也没有 PyWorkbench/PyMechanical 官方 Python API 文档（2020 R2 不提供）。若需要 UDF API，请从 ANSYS 官网获取 `udf.inc`/`udf.h`。

---

## 2. 安装目录顶层结构（节选）

```
D:\ProgramData\ANSYS Inc\v202\
├── ANSYS 主产品族
│   ├── ansys\                ← Mechanical APDL 全家桶（重点探索对象）
│   │   ├── apdl\             ★ 358 个 APDL 宏源码
│   │   ├── docu\             ★ 帮助系统 + 导览脚本
│   │   ├── data\             ★ 模型样例 + 验证案例
│   │   ├── gui\              ★ GUI 定制脚本（EUI/Tcl）
│   │   ├── bin\winx64\       ANSYS 命令行可执行程序
│   │   ├── ac4\              AC4 模块（含 examples 测试文件）
│   │   ├── customize\        用户定制文件目录
│   │   └── Lib\ matlib\ mced\  材料库/用户材料数据
│   ├── Framework\            Workbench 平台（bin\Win64 全是 .NET 程序集）
│   ├── ACP\                  Composite PrepPost（自带 Python 3 运行时与 numpy）
│   └── Electronics\Win64\    Maxwell/HFSS 等（含 IronPython 2.7 运行时）
├── Fluent\                   fluent20.2.0\ 子目录，无独立 examples
├── CFX\ CFD-Post\            仅有 mpeg 编码工具的参数样例（无业务价值）
└── Icepak\ Shercod… 等其他产品
```

---

## 3. 示例资源详单

### 3.1 APDL 宏库 —— `ansys\apdl\`（358 个文件）

这是安装目录里**最有价值的源码级示例集**。全部为标准 APDL 文本，可直接阅读、改写、进版本库。按用途分组：

| 组 | 宏 | 说明 |
|----|----|------|
| **启动定制** | `start.ans`、`start.dsp`、`info.ans`、`exunit.ans` | ANSYS 启动时自动执行的定制脚本。`start.ans` 官方样例演示了工具栏缩写（`*ABBR,ISO,/VIEW,,1,1,1`）等启动配置写法 |
| **性能计时** | `_SOLVE.MAC`、`_SET.MAC`、`_MSOLVE.MAC`、`_SLVEND.MAC`、`_MSHEND.MAC`、`_MODEND.MAC`、`_TIMSTR.MAC`、`_BENCHRP.MAC`、`_BENCHWEBRP.MAC` | 以 `*get,active,,time,cpu/wall` 包裹各阶段计时的基准宏。`_SOLVE.MAC` 全文仅 10 行，是计时宏的标准范式 |
| **GUI 包装宏（MT* 系列）** | `MTLOAD.MAC`、`MTENVADD.MAC`、`MTCHGMSH.MAC`、`MTREPORT.MAC`、`MTRESUME.MAC`、`MTPLOT.MAC` 等 | Mechanical Toolbar 模式下被 GUI 内部调用的宏，桥接 Mechanical GUI 与 APDL 内核的"胶水层" |
| **循环/动力分析** | `CYCSUP*.MAC`（约 25 个）、`MODCYC.MAC`、`CSOLVE.MAC`、`CYCGEN.MAC` | 循环对称 (Cyclic Symmetry) 全链路：准备、求解、扩展、力转换、用户求解器 |
| **谐响应/瞬态** | `ANBUILD.MAC`、`ANDISP.MAC`、`ANSANIM.MAC`、`ANSANIM.MAC`、`ANTIME.MAC`、`ANPOST.MAC` | 任意谐波分析链 |
| **电磁场** | `MAGSOLV.MAC`、`ESSOLV.MAC`、`EMAGERR.MAC`、`EMFN.MAC`、`EMFT.MAC`、`FMAGBC.MAC`、`FMAGSUM.MAC`、`MAGLIB.MAC` | Maxwell 磁场求解器链 |
| **热/高频** | `HF*.MAC`（HFSWEEP、HFPOWER、HFPARM 等）、`FOR2D.MAC`、`FIELD.MAC` | 高频电磁与热 |
| **接触/疲劳** | `BFIELD.MAC`、`FORCES.MAC`、`FSELECT.MAC`、`AREMESH*.MAC`、`CHKMODAL.MAC` | 后处理选择宏 |
| **转换/桥梁** | `ANSTOAQWA.MAC`、`ANSTOASAS.MAC`、`ASECTTOASAS.MAC`、`ADAMS.MAC` | ANSYS 与 Aqwa/ASAS/Adams 互导 |
| **网格** | `ANADAPT.MAC`、`ADAPT.MAC`、`ADAPTD.MAC`、`CLRMSHLN.MAC`、`AREMESH.MAC` | 自适应网格 |
| **绘图/后处理** | `_EPLOT.MAC`、`_GPLOT.MAC`、`_PLDISP.MAC`、`_PLSIGE.MAC`、`_PLTEMP.MAC`、`CRPLOT.MAC`、`MDPLOT.MAC` | 绘图子例程 |

> 完整文件名清单见 [apdl_examples_and_macros.md](apdl_examples_and_macros.md) 附录 A。

### 3.2 Mechanical Toolbar 导览 —— `ansys\docu\en-us\tours\`（31 个 .rc）

ANSYS Workbench 2020 R2 内置的"教程"以 `.rc`（Tour Page）脚本形式存储，每个文件描述一个 GUI 页面或工作流步骤。**这是官方对 Workbench 全流程的分步教学**，内容与本项目桥接所操作的 GUI 完全对应：

| 导览文件 | 覆盖内容 |
|----------|----------|
| `mt_mt_home.rc` / `mt_mt_construc.rc` | 主页：运行分析的 5 大步骤总览（设置分析 → 导入定义模型 → 施加载荷 → 求解 → 查看结果） |
| `mt_mo_*.rc` | **Model 页**：导入模型 → 去除特征（Defeature）→ 设置模型属性（单元形状、赋单元、选材、整体尺寸、网格）→ 高级网格设置 |
| `mt_lo_*.rc` | **Load 页**：新建/复制/删除/重命名环境（Environment）、施加各类边界条件、模型对称性 |
| `mt_se_*.rc` | **Settings 页**：分析类型、单元类型、材料、单元尺寸（System/Setup/Environment 分层） |
| `mt_so_*.rc` | **Solve 页**：点击 Solve 求解；未划网格会自动先划网格；结束后自动打开 Results |
| `mt_re_*.rc` | **Results 页**：绘制云图、查询、动画、列表结果 |

`.rc` 文件为自制 DSL，规则：`*mt_xxx*title: 标题`、`*mt_xxx*headingText: ".." HEADING2`、`\t` 制表符、`\n` 换行、`\` 续行、`\i` 图片占位。完整提取的工作流文本见 [apdl_examples_and_macros.md](apdl_examples_and_macros.md) 第 2 节。

### 3.3 示例模型数据集 —— `ansys\data\models\`（18 个文件）

| 文件 | 说明 |
|------|------|
| `plate.mac` | **完整的单文件 APDL 示例**：参数化定义（LENGTH/YOUNG/FORCE）→ /PREP7 建网格（SHELL181）→ /SOLU 约束+集中力 → SOLVE → /POST1 提取最大挠度/最大应力。全文见 [apdl_examples_and_macros.md](apdl_examples_and_macros.md) 附录 B |
| `tutor1_carrier_win.inp` / `tutor2_carrier_modal.inp` | 官方 Workbench 教程模型（Carrier：静力 + 模态），可直接拖进 Workbench |
| `CrankSlot_Flexible.inp` / `CrankSlot_Rigid.inp` / `CrankSlot_FlexibleCMS.inp` | 官方接触教程：柔性体/刚体/CMS 缩减三种建模路径对照 |
| `bracket.iges` / `actuator.iges` / `h_latch.igs` | CAD 导入几何样例（IGES/ Parasolid） |
| `block.inp`、`casting.inp`、`container.inp`、`wing.inp`、`solenoid.inp`、`pump_housing.db`、`piezo.inp` | 各类输入样例 |
| `tutor1_carrier_linux.inp` | Linux 版教程模型（Win/Linux 命名区分的是字符编码习惯） |

### 3.4 验证案例库 —— `ansys\data\verif\`（VM）

`vm-nr1677-*.dat` 为 ANSYS Verification Manual 的标准案例脚本（直接以 `/verify,vm-xxx` 开头），覆盖 NRC 管道基准、接触、热等官方验证算例，含参考值与误差比对说明。适合作为**求解器精度回归测试的素材**。

### 3.5 CAD 互导测试 —— `ansys\ac4\examples\`

| 子目录 | 内容 |
|--------|------|
| `pro\` `sat\` `ug\` `catia\` `catiav5\` | Parasolid/SAT/Unigraphics/CATIA 各格式的实体测试件（.prt/.sat/.CATPart） |
| `para\` | Parasolid 中性格（.x_t / .xmt_txt） |

用途：测试 SpaceClaim/DesignModeler 的 CAD 互导功能，与本项目 SpaceClaim 桥接链路相关但非核心。

---

## 4. API 文档资源详单

### 4.1 命令帮助文本库 —— `ansys\docu\en-us\msgtxt` ★★★★★

**这是本次探索最意外的收获**：ANSYS 帮助系统 95% 是二进制（`msgcat` 11MB、`msgidx`/`msgfnm` 二进制索引），但 `msgtxt`（3.2MB）是**纯文本命令帮助库**，约 **12.5 万行**，格式：

```
AGraphDisplay.5000
{{
No areas selected to display.  The %C1 command is ignored.
}}
```

即 `命令名.消息编号` + `{{ 帮助文本 }}` 成对出现，每个编号对应一条命令说明/错误提示。检索方法：

```bash
# 查某命令的帮助文本
rg "^SOLID185\." "D:/ProgramData/ANSYS Inc/v202/ansys/docu/en-us/msgtxt"

# 统计命令条目数
rg "^[A-Z][A-Za-z0-9]*\.[0-9]+ \{" msgtxt | wc -l

# 全文可检索的"离线命令词典"——无需打开 ANSYS Help 即可查命令语义
```

配套文件：`ansys.def`（消息类别定义：Information/Note/Warning/Error）、`msgidx`（二进制索引，二进制不可读）、`msgcat`（二进制）。

### 4.2 GUI 源码 —— `ansys\gui\scripts\` 与 `gui\en-us\resources\`

- `scripts\*.eui`（EUI 框架脚本，如 `AnsysGUI.eui` 定义 `::AnsysGUI` 命名空间）、`ansys.tcl`（ANSYS GUI 入口 Tcl）——**GUI 定制机制的完整源码**
- `en-us\resources\*.hlp`（AnalysisSettings.hlp、AnsysFunctions.hlp、GraphicSettings.hlp 等）——**同为文本源码**（非 Windows 帮助格式），描述对话框对象模型与函数命名空间

对理解 `ExtAPI`/`GetAllSystems()` 之外的**传统 ANSYS GUI 层**有价值；本项目走的是 Mechanical/Workbench 的 IronPython API，此目录参考权重中等。

### 4.3 Workbench .NET 程序集 —— `Framework\bin\Win64\`

目录下为数百个 `Ans.*.dll`（如 `Ans.CCLAPI.dll`、`Ans.Core.CodeGeneration.dll`、`Ans.Chart.*.dll`、`ActiproSoftware.Python.xml`——注意这个 .xml 是 Python 编辑器组件的 XML 文档）。这些是桥接服务器 `bridge_server.wbjn` 所依赖的底层对象模型的编译产物。**没有官方 XML 文档随附**，如需查 API 签名可用反编译工具（Ilspy/dnSpy）查看。这也从侧面证实：安装目录只给二进制，不给 .NET API 文档。

### 4.4 LS-DYNA 手册 —— `ansys\docu\`

`LS-DYNA_Manual_Volume_I/II/III_R10.0.pdf`：LS-DYNA 三卷手册 PDF。仅对 LS-DYNA 求解器用户有用，与本项目主线（Workbench+Mechanical）无关。

### 4.5 其他产品附带物（低相关，列出备查）

- `Electronics\Win64\common\IronPython\Doc\IronPython.chm`：IronPython 2.7 帮助——**与本项目的 IronPython 运行时直接相关**，可作桥接脚本写法的参考
- `ACP\lib\numpy\...`：ACP 自带 numpy 头文件（ACP 有独立 Python 3 运行时，与本项目 Python 3 控制器无关联）
- `fluent\include\`：仅 `string_safe.h`；`libudf*.dll` 已编译但**`udf.h`/`udf.inc` 头文件不在安装目录**，UDF 开发需另行获取官方头文件

---

## 5. 与本项目（ai-stco）的结合建议

按优先级：

1. **`msgtxt` 作为 AI 控制器的"命令语义知识库"**：LLM 驱动 APDL/Mechanical 命令时，可先 `rg` 查 `msgtxt` 获取命令的官方说明文本，拼进 prompt 或 Function Calling 描述，提升命令生成准确率。
2. **`ansys\apdl\` 宏库作为代码生成模板库**：`_SOLVE.MAC` 的计时范式、MT* 宏的 GUI-APDL 桥接范式、`start.ans` 的启动定制范式，都是 AI 写桥接代码时可直接参考的官方实现。
3. **`tours\` 工作流作为 Agent 任务分解蓝图**：`mt_mt_construc.rc` 给出的 5 步（设置分析→导入定义→载荷→求解→查看结果）与本项目五阶段验证向导天然对应，可作为 prompt 中任务规划的官方依据。
4. **`data\models\` 的 `plate.mac`/`CrankSlot_*.inp` 作为冒烟测试素材**：桥接打通后可先用 `plate.mac`（最小单文件闭环）验证 APDL 通道，再上 Workbench 全流程。
5. **`data\verif\` 作精度回归测试集**：AI 自动求解后可将结果与 VM 参考值比对，形成自动化验收闭环。

> 详细示例代码与提取内容见 [apdl_examples_and_macros.md](apdl_examples_and_macros.md)。
