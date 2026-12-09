# Ansys 2020 R2 四大模块脚本接口与常用方法详尽参考手册

本文档面向 **Ansys 2020 R2 (v202)**，系统梳理了本方案（`ai-stco`）实际使用的全部底层接口，以及工程二次开发中最常用的核心方法、参数签名、常见坑点与官方帮助文档查找路径。

> **2020 R2 运行时共性前提**：四大模块内部脚本引擎均为 **IronPython 2.7.4（运行于 .NET Framework 4.x CLR）**，不支持 `PyWorkbench` / `PyMechanical`（要求 2024 R2+）。所有脚本均可以直接 `import clr` 调用 `.NET` 标准库（如 `System.IO`、`System.Windows.Forms`、`System.Web.Script.Serialization`）。

---

## 目录
- [1. 官方文档入口与本地离线文档路径](#1-官方文档入口与本地离线文档路径)
- [2. Workbench 2020 R2（Project Schematic 项目流程图层）](#2-workbench-2020-r2project-schematic-项目流程图层)
- [3. Engineering Data 2020 R2（材料库与本构属性层）](#3-engineering-data-2020-r2材料库与本构属性层)
- [4. SpaceClaim 2020 R2（三维几何前处理层 · API V20）](#4-spaceclaim-2020-r2三维几何前处理层--api-v20)
- [5. Mechanical 2020 R2（网格/边界条件/求解/后处理层）](#5-mechanical-2020-r2网格边界条件求解后处理层)
- [6. 四大模块在本方案中的接口映射总表](#6-四大模块在本方案中的接口映射总表)
- [7. Ansys 2020 R2 IronPython 实战避坑速查](#7-ansys-2020-r2-ironpython-实战避坑速查)
- [8. 可直接复用的人机协同高阶代码范式](#8-可直接复用的人机协同高阶代码范式)

---

## 1. 官方文档入口与本地离线文档路径

> **访问说明**：Ansys 在线文档门户需要有效的 Ansys 客户/高校账号登录后才能直接打开具体章节；但只要电脑上安装了 Ansys 2020 R2，安装目录内已自带最权威、与你当前小版本 100% 匹配的离线文档与 `.chm` 类库手册。

### 1.1 官方在线入口（Ansys Help Portal）
* **Ansys Help 官方门户**：https://ansyshelp.ansys.com/ （登录后在顶部版本选择 **2020 R2**，检索以下官方指南名称）：
  * *Workbench Scripting Guide*（Workbench 日志与 IronPython 脚本指南）
  * *ACT Developer's Guide* & *Ansys ACT API and XML Online Reference Guide*（ACT 扩展开发与 XML/API 参考）
  * *Scripting in Mechanical Guide*（Mechanical Python 脚本开发指南）
  * *SpaceClaim Scripting Guide* / *Ansys SpaceClaim API Reference*（SpaceClaim V20 脚本与 API 手册）
* **Ansys Learning Hub（官方培训课程）**：检索课程 *Scripting in Ansys SpaceClaim (2020 R2)* 与 *Automation in Ansys Mechanical*。

### 1.2 本机安装目录离线文档与录制工具（最推荐、免账号）
| 模块 | 本地离线文档 / 帮助位置（默认安装路径 `C:\Program Files\ANSYS Inc\v202\`） | 内置自动生成代码神器（零猜测） |
| :--- | :--- | :--- |
| **Workbench / EngData** | Workbench 菜单 `Help -> Workbench Help` -> 搜索 *Scripting Guide* | `File -> Scripting -> Record Journal...`（实时录制界面操作生成 `.wbjn` 脚本） |
| **ACT 扩展** | `%AWP_ROOT202%\Addins\ACT\`（内含模板与示例插件） | Workbench `Extensions -> ACT Start Page` |
| **SpaceClaim (V20)** | `C:\Program Files\ANSYS Inc\v202\scdm\` 下寻找 `SpaceClaim.Api.V20.chm` 或 `API\` 子目录 | SpaceClaim 内 `File -> New -> Script`，打开 **Record（录制）** 模式 + **Intellisense 自动补全** |
| **Mechanical** | Mechanical 菜单 `Help -> Mechanical Help` -> *Scripting in Mechanical* | Mechanical 顶部 `Automation -> Scripting`（或 `Ctrl+Alt+S` 打开带代码补全的 **Shell** 与 **Script Editor**） |

---

## 2. Workbench 2020 R2（Project Schematic 项目流程图层）

运行环境：Workbench 主进程（`RunWB2.exe` / `AnsysFWW.exe`），全局注入 Journal 函数与系统容器 API。

### 2.1 本方案（`bridge_server.wbjn` / `act_extension`）已使用的接口
| 接口 / 方法 | 所属位置 | 作用与参数说明 |
| :--- | :--- | :--- |
| `GetTemplate(TemplateName="Static Structural", Solver="ANSYS")` | `tool_create_static_structural` | 获取指定分析模板（如 `"Static Structural"`、`"Modal"`、`"Transient Structural"`、`"Steady-State Thermal"`） |
| `template.CreateSystem()` | `tool_create_static_structural` | 在项目流程图（Project Schematic）新建分析系统实例，返回 `System` 对象 |
| `system.DisplayText = "..."` | `tool_create_static_structural` | 设置系统在流程图上的显示名称 |
| `GetAllSystems()` | `tool_inspect_project` 等 | 获取当前工程内所有分析系统列表（`list(GetAllSystems())`） |
| `GetSystem(Name="SYS")` | `_get_target_system` | 按内部唯一系统名（如 `"SYS"`、`"SYS 1"`）精确获取系统对象 |
| `system.GetContainer(ComponentName=...)` | 多处 | 获取组件底层容器，常用 `ComponentName`：`"Engineering Data"`、`"Geometry"`、`"Model"`、`"Setup"`、`"Solution"`、`"Results"` |
| `system.GetComponent(Name=...)` | 多处 | 获取单元格状态控制组件（`Component`），用于查询状态与触发刷新 |
| `comp.State` | `tool_inspect_project` 等 | 读取单元格当前状态（如 `UpToDate`、`RefreshRequired`、`UpdateRequired`、`EditRequired`） |
| `model_comp.Refresh()` | `tool_sync_and_open_mechanical` | 将上游 `Engineering Data` / `Geometry` 变更拉取同步至下游 `Model` 单元格 |
| `geo_container.GetGeometryProperties()` | `tool_create_static_structural` | 获取几何导入属性实体，用于设置 `GeometryImportNamedSelections = True` 与 `GeometryImportNamedSelectionsFilter = ""`（解除默认前缀过滤） |
| `geo_container.Edit(IsSpaceClaimGeometry=True, Interactive=True)` | `tool_build_demo_beam_in_spaceclaim` | 启动 SpaceClaim 前台交互式会话 |
| `geo_container.RunScript(ScriptFile=...)` | `tool_build_demo_beam_in_spaceclaim` | 向 SpaceClaim 进程下发 `.py` 脚本文件并执行 |
| `geo_container.Exit()` / `model_container.Exit()` | `_safe_exit_*` | 保存并退出对应的 SpaceClaim / Mechanical 编辑器会话，释放单元格锁 |
| `model_container.Edit(Interactive=True)` | `tool_sync_and_open_mechanical` | 启动 Mechanical 前台交互式会话 |
| `model_container.SendCommand(Language="Python", Command=...)` | `tool_inspect_mechanical` / `tool_setup_and_solve_beam` | 向已打开的 Mechanical 会话发送 IronPython 脚本执行 |
| `Save(FilePath=..., Overwrite=True)` | `tool_save_project` | 保存 `.wbpj` 工程文件及关联 `_files` 目录 |

### 2.2 Workbench 常用扩展方法（本方案后续可扩展）
| 分类 | 常用接口 / 方法 | 说明与典型代码示例 |
| :--- | :--- | :--- |
| **工程打开、新建与归档** | `Open(FilePath=...)` / `New(Clear=True)`<br/>`Archive(FilePath=..., IncludeExternalFiles=True, IncludeSkippedFiles=False)` | 打开/新建工程，或一键打包为 `.wbpz` 归档（`IncludeSkippedFiles=False` 可剔除大体积 `.rst` 结果文件） |
| **系统连线与共享** | `template.CreateSystem(Position="Right", RelativeTo=sys1)`<br/>`sys2.GetComponent(Name="Geometry").Share(SourceComponent=sys1.GetComponent(Name="Geometry"))`<br/>`modal_sys.GetComponent(Name="Setup").Connect(SourceComponent=static_sys.GetComponent(Name="Solution"))` | 创建带连线的下游系统、共享几何/工程数据，或将静力学 `Solution` 连入模态分析 `Setup` 做预应力模态 |
| **全工程/局部更新** | `Update()` / `system.Update(AllDependencies=True)` / `comp.Update()` | 触发整个工程或指定系统的求解更新 |
| **参数化（Parameters）** | `Parameters.GetParameter(Name="P1")`<br/>`Parameters.GetAllParameters()`<br/>`param.Expression = "120 [mm]"` | 读取/修改 Workbench 级设计参数（Design Points），驱动几何/网格/载荷联动更新 |
| **设计点批算** | `Parameters.CreateDesignPoint()`<br/>`Parameters.UpdateAllDesignPoints()` | 批量创建多组参数组合并自动更新 |
| **命令行启动参数** | `RunWB2.exe -I -R script.wbjn`<br/>`RunWB2.exe -B -R script.wbjn`<br/>`RunWB2.exe -X -R script.wbjn` | `-I` 交互式有界面；`-B` 无界面批处理；`-X` 执行完毕后自动退出 |
| **ACT 生命周期与日志** | `<interface context="Project">` / `<oninit>`<br/>`ExtAPI.Log.WriteMessage(...)` / `ExtAPI.Log.WriteError(...)` | Project 级 ACT 扩展加载与日志输出到 Workbench 控制台 |

### 2.3 常用 `GetTemplate(TemplateName=...)` 模板名速查
| `TemplateName` 参数值 | 对应分析模块 | 常见下游耦合用法 |
| :--- | :--- | :--- |
| `"Static Structural"` | 结构静力学 | 可连向 Modal / Eigenvalue Buckling 做预应力分析 |
| `"Modal"` | 模态分析（固有频率/振型） | 提取各阶频率与振型，可连向 Harmonic Response |
| `"Harmonic Response"` | 谐响应分析 | 频域扫频响应（需共享/连接 Modal 结果） |
| `"Transient Structural"` | 瞬态动力学 | 时域积分载荷响应 |
| `"Steady-State Thermal"` | 稳态热分析 | 可将 `Solution` 温度场导入 `Static Structural` 的 `Setup` 做热应力 |
| `"Transient Thermal"` | 瞬态热分析 | 时变温度场计算 |
| `"Eigenvalue Buckling"` | 线性特征值屈曲 | 需接在 Static Structural 的 `Solution` 后计算临界屈曲载荷因子 |
| `"EngData"` / `"Geometry"` | 独立材料 / 独立几何组件 | 用于多系统共享同一份材料库或 CAD 模型 |

---

## 3. Engineering Data 2020 R2（材料库与本构属性层）

运行环境：**直接运行在 Workbench IronPython 2.7 宿主内**，无需跨进程。

### 3.1 本方案已使用的接口
| 接口 / 方法 | 说明与注意事项 |
| :--- | :--- |
| `eng_data = system.GetContainer(ComponentName="Engineering Data")` | 获取当前分析系统的材料容器 |
| `eng_data.GetMaterials()` | 获取当前工程已加载的全部材料集合（可实时感知用户在 GUI 中手动新建或增删的材料） |
| `mat.Name` / `mat.Description` | 读取材料名称与描述 |
| `eng_data.CreateMaterial(Name=mat_name)` | 新建空材料对象 |
| `mat.CreateProperty(Name="Density")` | 为材料添加密度属性 |
| `mat.CreateProperty(Name="Elasticity", Behavior="Isotropic", Qualifiers={"Definition": "", "Behavior": "Isotropic"})` | 添加各向同性线弹性属性 |
| `prop.SetData(Index=-1, Variables=[...], Values=[[...], ...])` | 写入材料参数。**重要**：同属一个属性表的多列必填参数（如 `Young's Modulus` 与 `Poisson's Ratio`）应一次传入同一个 `SetData` 调用中 |

### 3.2 Engineering Data 常用扩展方法
| 分类 | 常用接口 / 方法 | 典型代码示例 |
| :--- | :--- | :--- |
| **从材料库导入** | `EngData.OpenLibrary(Name=..., Source=...)`<br/>`eng_data.ImportMaterial(Name=..., Source=...)` | `lib = EngData.OpenLibrary(Name="General Materials", Source="General_Materials.xml")`<br/>`mat = eng_data.ImportMaterial(Name="Aluminum Alloy", Source="General_Materials.xml")` |
| **按名查询材料** | `eng_data.GetMaterial(Name="Structural Steel")` | 精确获取工程中已有的材料对象（大小写不敏感，不存在则抛异常） |
| **常用材料库收藏夹** | `EngData.LoadFavoriteItems()` | 加载用户 Favorites 列表中的常用材料 |
| **非线性/热/屈服属性** | `mat.CreateProperty(Name="Isotropic Hardening", Definition="Multilinear")`<br/>`mat.CreateProperty(Name="Thermal Conductivity", Behavior="Isotropic")`<br/>`mat.CreateProperty(Name="Tensile Yield Strength")` | 支持多线性随动/等向硬化（塑性本构）、热导率、热膨胀系数、S-N 疲劳曲线等，写入方式均为 `SetData(SheetName=..., Variables=[...], Values=[...])` |
| **导出/导入 XML 材料库** | `EngData.WriteMaterials(MaterialList=..., FilePath=..., Format="MatML31", UnitSystem="MKS_STANDARD", ReplaceMaterial=True)` | 将当前工程材料导出为标准 `MatML31` XML 文件，便于团队共享或版本化管理 |
| **删除材料与参数化暴露** | `mat.Delete()`<br/>`prop.CreateParameter(Name="Elasticity", ...)` | 删除指定材料，或将杨氏模量/密度等材料属性暴露为 Workbench 全局设计参数（`Parameters`） |
| **修改已有属性单元格** | `prop = mat.GetProperty(Name="Elasticity")`<br/>`prop.SetData(...)` | 读取并修改已有材料的杨氏模量/泊松比等数值 |

---

## 4. SpaceClaim 2020 R2（三维几何前处理层 · API V20）

运行环境：SpaceClaim 独立进程内的 IronPython（脚本首行建议固定声明 `# Python Script, API Version = V20`）。  
**单位黄金法则**：**SpaceClaim 内核与 API 内部永远强制使用 SI 国际单位制（米 `m`、弧度 `rad`）**，与界面显示单位（mm/inch）无关。传入毫米时需用 `MM(100)` 辅助函数（返回 `0.1` 米）。

### 4.1 本方案已使用的接口
| 接口 / 方法 | 说明 |
| :--- | :--- |
| `ClearAll()` | 清空当前 SpaceClaim 文档中的所有实体与草图 |
| `Point.Create(MM(x), MM(y), MM(z))` | 创建三维空间点（自动将毫米转换为内部米制） |
| `BlockBody.Create(p1, p2)` | 通过两个对角点直接生成长方体实体 |
| `GetRootPart().Bodies` / `body.SetName("...")` | 获取根部件下的所有实体并重命名 |
| `body.Faces` / `face.Shape.GetBoundingBox(Matrix.Identity)` | 遍历实体的面，并获取其在世界坐标系下的轴对齐包围盒（`MinCorner.X` / `MaxCorner.X` 等，单位：米） |
| `FaceSelection.Create(face)` / `Selection.Empty()` | 创建面选择集与空选择集 |
| `res = NamedSelection.Create(sel, Selection.Empty())` | 创建命名选择（对应 Workbench/Mechanical 的 Named Selection） |
| `res.CreatedNamedSelection.SetName("NS_FixedFace")` | 直接通过创建返回的句柄改名（**避开中英文界面默认 `"组1"`/`"Group1"` 差异**） |
| `GetRootPart().Groups` | 获取当前文档中的所有 Named Selection 组集合（`g.GetName()`） |

### 4.2 SpaceClaim 常用扩展方法
| 分类 | 常用接口 / 方法 | 典型代码示例 |
| :--- | :--- | :--- |
| **文件导入导出 (STEP/IGES/SCDOC)** | `DocumentOpen.Execute(file_path, ImportOptions.Create())`<br/>`DocumentInsert.Execute(file_path)`<br/>`DocumentSave.Execute(export_path)` | 打开、插入外部 STEP/IGES/Parasolid 模型，或按扩展名（`.step`/`.scdoc`）导出保存 |
| **选择集高级构造** | `Selection.Create(bodies)` / `Selection.CreateByGroups("NS_Name")`<br/>`Selection.Clear()` / `Selection.GetActive()` | 按体、面、边、现有 Named Selection 组构造选择集，或读取用户在界面中手动框选的对象 |
| **草图绘制 (Sketch)** | `plane = Plane.Create(Frame.Create(Point.Origin, Direction.DirX, Direction.DirY))`<br/>`SketchLine.Create(p1, p2)` / `SketchCircle.Create(frame, r)` | 在指定平面上进入草绘模式绘制直线、矩形、圆弧 |
| **拉伸/旋转/倒角 (Pull)** | `ExtrudeFaces.Execute(FaceSelection.Create(face), Direction.DirZ, MM(25), ExtrudeFacesOptions())`<br/>`Pull.Execute(...)` | 对草图面或实体面执行拉伸（Pull）、加厚、倒圆角（Fillet）或倒斜角（Chamfer） |
| **布尔运算 (Combine)** | `Combine.Merge(BodySelection.Create(b1, b2))`<br/>`Combine.Intersect(...)` / `SplitBody.ByCutter(...)` | 多体合并、布尔相减（开孔/切槽）或用平面/曲面分割实体 |
| **拓扑遍历与几何查询** | `face.Area` / `body.Edges` / `edge.EvalMidPoint()`<br/>`isinstance(face.Shape.Geometry, Cylinder)` | 按面积、法向、圆柱/平面类型自动筛选孔壁面或加载面 |
| **修复工具（CAE 前处理）** | `FixDuplicateFaces.FindAndFix()` / `FixSmallFaces.FindAndFix()` / `ShareTopology.FindAndFix()` | 自动修复重复面、微小碎面，并对多体装配体执行**共享拓扑（Share Topology）**以保证共节点网格 |
| **驱动参数（Driving Dimensions）** | `Parameters.GetAll()` / `param.SetValue(MM(50))` | 修改 SpaceClaim 中创建的标尺驱动尺寸，实现参数化变体建模 |

---

## 5. Mechanical 2020 R2（网格/边界条件/求解/后处理层）

运行环境：Mechanical 进程内的 IronPython（通过 `ExtAPI` 和 `Model` 全局根对象访问整棵仿真树）。  
**单位黄金法则**：所有物理量赋值必须使用 **`Quantity("数值 [单位]")`** 或 `Quantity(数值, "单位")`，例如 `Quantity("5.0 [mm]")`、`Quantity("-1000 [N]")`。

### 5.1 本方案已使用的接口
| 接口 / 方法 | 说明 |
| :--- | :--- |
| `Model.Geometry.Children` | 遍历几何结构树中的 Part 与 Body |
| `body.Material = target_mat` / `body.Suppressed` | 为几何体赋予 `Engineering Data` 中存在的材料名称，或判断是否被抑制 |
| `Model.NamedSelections.Children` | 遍历同步过来的所有 Named Selections |
| `ExtAPI.DataModel.GetObjectsByName("NS_FixedFace")` | 按名称在模型树中检索对象（返回匹配列表，常用于获取 `NamedSelection` 作为载荷作用域 `Location`） |
| `Model.Mesh.ElementSize = Quantity("5.0 [mm]")` | 设置全局网格单元尺寸 |
| `Model.Mesh.GenerateMesh()` | 生成有限元网格 |
| `Model.Mesh.Nodes` / `Model.Mesh.Elements` | 读取生成后的总节点数与总单元数 |
| `analysis = Model.Analyses[0]` | 获取第一个分析分支（如 Static Structural） |
| `fixed = analysis.AddFixedSupport()`<br/>`fixed.Location = ns_obj` | 添加固定约束并绑定作用域 |
| `force = analysis.AddForce()`<br/>`force.DefineBy = LoadDefineBy.Components`<br/>`force.ZComponent.Output.DiscreteValues = [Quantity("-1000 [N]")]` | 添加力载荷，按分量定义 Z 向集中力 |
| `child.Delete()` | 删除模型树子节点（本方案用于幂等清理带 `AI_` 前缀的节点） |
| `analysis.Solution.AddTotalDeformation()`<br/>`analysis.Solution.AddEquivalentStress()` | 插入总变形与等效应力（Von-Mises）结果探针 |
| `analysis.Solve(True)` | 同步求解当前分析分支（`True` 表示等待求解结束） |
| `total_def.Maximum` / `eqv_stress.Maximum` / `eqv_stress.Minimum` | 读取后处理结果极值（返回 `Quantity` 对象） |
| `eqv_stress.Activate()` | 在 Mechanical 前台图形窗口激活显示该结果的彩色云图 |

### 5.2 Mechanical 常用扩展方法
| 分类 | 常用接口 / 方法 | 典型代码示例 |
| :--- | :--- | :--- |
| **通用模型树检索** | `ExtAPI.DataModel.GetObjectsByType(DataModelObjectCategory.ContactRegion)`<br/>`ExtAPI.DataModel.GetObjectById(id)` | 按类型枚举批量抓取所有接触对、几何体、载荷或结果对象 |
| **网格局部控制** | `sizing = Model.Mesh.AddSizing()`<br/>`sizing.Location = body_or_face`<br/>`sizing.ElementSize = Quantity("1 [mm]")`<br/>`Model.Mesh.AddMethod()` / `Model.Mesh.AddInflation()` | 局部加密（Sizing）、扫掠/四面体主导方法（Method）、边界层膨胀（Inflation） |
| **接触与连接 (Connections)** | `Model.Connections.Children`<br/>`contact.ContactType = ContactType.Frictional`<br/>`contact.FrictionCoefficient = 0.2`<br/>`contact.Behavior = ContactBehavior.Symmetric` | 修改自动识别的接触类型（绑定 Bonded / 摩擦 Frictional / 无摩擦）、摩擦系数与算法公式（Augmented Lagrange / Pure Penalty） |
| **分析步与非线性设置** | `settings = analysis.AnalysisSettings`<br/>`settings.NumberOfSteps = 2`<br/>`settings.LargeDeflection = True`<br/>`settings.AutomaticTimeStepping = AutomaticTimeStepping.On` | 开启大变形（几何非线性）、配置多载荷步与子步收敛控制 |
| **更多常用边界条件** | `analysis.AddPressure()`（均布压强）<br/>`analysis.AddRemoteForce()`（远程力）<br/>`analysis.AddMoment()`（弯矩/扭矩）<br/>`analysis.AddDisplacement()`（指定方向位移约束）<br/>`analysis.AddBoltPretension()`（螺栓预紧力）<br/>`analysis.AddThermalCondition()`（温度载荷） | 结构静力学/装配体接触/热力耦合高频载荷接口 |
| **更多后处理与探针** | `solution.AddDirectionalDeformation()`<br/>`solution.AddPrincipalStress()`<br/>`solution.AddReactionForce()`（支反力探针）<br/>`solution.AddContactTool()`（接触压力/状态）<br/>`solution.EvaluateAllResults()` | 插入并仅刷新评估新加的结果探针（无需重新求解求解器） |
| **插入 APDL 命令流** | `cmd = analysis.AddCommandSnippet()`<br/>`cmd.Input = "/POST1\n..."` | 当 GUI/IronPython 未暴露特定冷门功能时，直接插入原生 MAPDL 命令流 |
| **导出云图图片与数据** | `ExtAPI.Graphics.ExportImage(r"C:\Temp\stress.png")`<br/>`result_obj.ExportToTextFile(r"C:\Temp\nodal.txt")` | 自动导出高亮云图截图或将节点/单元结果表导出为文本供 AI 分析 |
| **直接读取内存物理场 (`PlotData`)** | `res.PlotData["Nodes"]` / `res.PlotData["Values"].Value` / `res.PlotData["Values"].Unit`<br/>`res.Maximum.Value` / `res.Maximum.Unit` | **免写磁盘**：直接在内存中读取节点编号数组与各节点物理量数值；用 `.Value` 和 `.Unit` 分离纯浮点数与单位 |
| **人机协同鼠标选区 (`SelectionManager`)** | `cur = ExtAPI.SelectionManager.CurrentSelection` (`cur.Ids`)<br/>`sel = ExtAPI.SelectionManager.CreateSelectionInfo(SelectionTypeEnum.GeometryEntities)`<br/>`sel.Ids = [25, 28]; bc.Location = sel` | **核心人机接口**：直接读取用户在 Mechanical 图形区鼠标框选的面/体 ID，或由脚本按 ID 组装选区赋值给 `Location` |
| **批处理防重绘加速 (`Suspend`)** | `with ExtAPI.DataModel.Tree.Suspend():`<br/>`with ExtAPI.Graphics.Suspend():`<br/>`with Transaction():` / `ExtAPI.DataModel.Tree.Refresh(True)` | 批量增删几十个载荷/接触或批量导出截图时，挂起模型树与视口重绘，执行速度可提升数倍 |
| **UI 线程与日志消息** | `ExtAPI.Application.InvokeUIThread(fn, args)`<br/>`ExtAPI.Application.Messages.Add(...)` | 在 Mechanical 插件后台线程中安全切回 UI 线程或向左下角 Messages 面板写入告警 |
| **坐标系与远程点** | `cs = Model.AddCoordinateSystem()`<br/>`rp = Model.AddRemotePoint()`<br/>`rp.Behavior = LoadBehavior.Deformable`（或 `Rigid`） | 创建局部柱/笛卡尔坐标系，或在孔轴心/质心建立远程点（用于施加远程力或耦合约束） |
| **多物理场分析分支（Modal / 热 / 屈曲）** | `analysis.AnalysisSettings.MaxModesToFind = 10`<br/>`reader = analysis.GetResultsData(); freqs = reader.ListTimeFreq; reader.Dispose()`<br/>`thermal.AddConvection()` / `AddTemperature()` / `AddHeatFlux()` | 设置模态提取阶数并通过 `GetResultsData()` 直接读取各阶固有频率；或施加稳态热对流/热流密度边界条件 |

### 5.3 Mechanical `DataModelObjectCategory` 高频枚举表（配合 `GetObjectsByType`）
```python
# 批量抓取模型树中同类型对象（无需硬编码名称）
objs = ExtAPI.DataModel.GetObjectsByType(DataModelObjectCategory.ContactRegion)
```
常用枚举值：`Body`、`Part`、`Mesh`、`MeshControl`、`NamedSelection`、`CoordinateSystem`、`RemotePoint`、`ContactRegion`、`Joint`、`FixedSupport`、`Force`、`Pressure`、`Displacement`、`TotalDeformation`、`EquivalentStress`、`DirectionalDeformation`。

---

## 6. 四大模块在本方案中的接口映射总表

| 阶段 | 用户/AI 动作 | 调用客户端方法（`ansys_client.py`） | 实际触发的 2020 R2 底层脚本通道 |
| :--- | :--- | :--- | :--- |
| 1 | 健康检查与心跳 | `ping()` | TCP 后台线程旁路读取 `_TICK_COUNTER`（不阻塞 UI 队列） |
| 2 | 感知项目与材料 | `inspect_project()` / `list_materials()` | Workbench IronPython (`GetAllSystems` + `GetMaterials`) |
| 3 | 建系统 / 建材料 | `create_static_structural()` / `create_isotropic_material()` | Workbench + Engineering Data (`CreateSystem` + `CreateMaterial` + `SetData`) |
| 4 | 前台几何建模 | `build_demo_beam_in_spaceclaim()` | Workbench `geo_container.Edit` + `RunScript()` -> SpaceClaim V20 (`BlockBody` / `NamedSelection`) |
| 5 | 同步并开仿真器 | `sync_and_open_mechanical()` | Workbench `geo_container.Exit()` -> `Model.Refresh()` -> `model_container.Edit()` |
| 6 | 读树 / 求解 / 出图 | `inspect_mechanical()` / `setup_and_solve_beam()` | Workbench `model_container.SendCommand()` -> Mechanical (`Model` / `ExtAPI` + `Solve`) |

---

## 7. Ansys 2020 R2 IronPython 实战避坑速查

| 坑点 | 原因 | 2020 R2 推荐规避写法 |
| :--- | :--- | :--- |
| **`import json` 报 `No module named json`** | 标准安装的 2020 R2 IronPython 往往未挂载 CPython 标准 `Lib` | 改用 `.NET` 原生 `clr.AddReference("System.Web.Extensions")` + `JavaScriptSerializer`（注意先将 Python `dict` 转为 `.NET Dictionary`） |
| **`.NET Encoding.UTF8` 带 BOM 头** | `.NET` 默认 `Encoding.UTF8` 会写 `0xEF 0xBB 0xBF`，导致 Python 3 解析报错 | 显式使用 `System.Text.UTF8Encoding(False)` |
| **`Quantity` 无法直接与 `float` 运算** | `total_def.Maximum` 返回的是 `Quantity` 对象而非纯浮点数 | 取 `.Value`（如 `total_def.Maximum.Value`）与 `.Unit` 分离计算 |
| **SpaceClaim 中文版组名硬编码失效** | 中文界面新建组默认叫 `"组1"` 而非 `"Group1"` | 用 `res = NamedSelection.Create(...)` 返回的句柄 `res.CreatedNamedSelection.SetName(...)` 直接改名 |
| **ACT 2020 R2 加载本地图片/HTML 失败** | 从 2020 R2 起，ACT HTML 组件强制要求显式 `file:///` 协议前缀 | 绝对路径必须写成 `file:///C:/path/to/img.png` |
| **Project 级 ACT 读取扩展目录** | Project 作用域下 `__file__` 可能未注入，且 `ExtAPI.Extension` 属 Mechanical 概念 | 优先读 `ExtAPI.ExtensionManager.CurrentExtension.InstallDir` 并做好标准目录兜底 |

---

## 8. 可直接复用的人机协同高阶代码范式

### 8.1 读取用户在 Mechanical GUI 鼠标框选的面，自动建组并施加均布压强
> **适用场景**：工程师在 Mechanical 视口里用鼠标点选几个不规则曲面后，直接对 AI 说“把我刚才选中的面设为 `NS_PressureFaces` 并施加 `0.5 MPa` 压强”。

```python
# Mechanical IronPython (2020 R2)
cur_sel = ExtAPI.SelectionManager.CurrentSelection
if not cur_sel or not cur_sel.Ids:
    raise RuntimeError("请先在 Mechanical 图形窗口中用鼠标选中至少一个几何面。")

# 1. 基于当前 GUI 选区创建永久 Named Selection
ns = Model.AddNamedSelection()
ns.Name = "AI_NS_PressureFaces"
sel_info = ExtAPI.SelectionManager.CreateSelectionInfo(SelectionTypeEnum.GeometryEntities)
sel_info.Ids = list(cur_sel.Ids)
ns.Location = sel_info

# 2. 施加均布压强载荷
analysis = Model.Analyses[0]
press = analysis.AddPressure()
press.Name = "AI_UserSelectedPressure"
press.Location = ns
press.Magnitude.Output.DiscreteValues = [Quantity("0.5 [MPa]")]
```

### 8.2 模态分析（Modal）：提取前 6 阶固有频率并批量导出各阶振型截图
```python
# Mechanical IronPython (2020 R2)
import os

modal = Model.Analyses[0]
modal.AnalysisSettings.MaxModesToFind = 6
modal.Solve(True)

# 1. 直接通过 ResultsData 读取精确固有频率列表 (Hz)
reader = modal.GetResultsData()
freqs_hz = list(reader.ListTimeFreq)
reader.Dispose()

# 2. 挂起视图重绘，批量插入 1~6 阶总变形振型并导出高清白底 PNG
out_dir = r"C:\Temp\modal_modes"
if not os.path.exists(out_dir):
    os.makedirs(out_dir)

settings = Ansys.Mechanical.Graphics.GraphicsImageExportSettings()
settings.Background = GraphicsBackgroundType.White
settings.Resolution = GraphicsResolutionType.EnhancedResolution

with ExtAPI.DataModel.Tree.Suspend():
    for idx, freq in enumerate(freqs_hz):
        mode_num = idx + 1
        mode_def = modal.Solution.AddTotalDeformation()
        mode_def.Name = "AI_Mode_{0}_{1:.2f}Hz".format(mode_num, freq)
        mode_def.SetNumber = mode_num
        modal.Solution.EvaluateAllResults()
        mode_def.Activate()
        img_path = os.path.join(out_dir, "mode_{0:02d}_{1:.1f}Hz.png".format(mode_num, freq))
        Ansys.Mechanical.Graphics.Graphics.ExportImage(img_path, GraphicsImageExportFormat.PNG, settings)

print("Extracted frequencies (Hz):", freqs_hz)
```
