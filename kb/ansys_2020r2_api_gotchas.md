# Ansys 2020 R2 Workbench / Mechanical API 坑点与替代方案

## 1. `Model.RefreshMaterials()` 会冻死 Mechanical UI（`已真机证实`）

- **现象**：在 Mechanical 2020 R2 内调用 `Model.RefreshMaterials()` 同步 Engineering Data 修改时，UI 直接挂死（本地实测 `25.01s TimeoutError`）。
- **结论与做法**：
  - **严禁**调用 `Model.RefreshMaterials()`。
  - 统一改用 **Workbench 侧** `system.GetComponent(Name="Model").Refresh()`。
  - 在 `ansys_bridge/bridge_server.wbjn` 中已提供专用 `refresh_models` action（`calib_direct.py::_live_refresh()` 优先调用），不打开各 leg Mechanical GUI，且与 `ANSYS_BRIDGE_ALLOW_CUSTOM_EXEC=0` 解耦。
  - 真机证据：`refresh_models(system_names=["SYS"])` 返回 `{"errors": [], "refreshed": ["SYS"], "count": 1}`（commit `5cb9bbf`）。

## 2. `GeoFaceWrapper` 无 `.BoundingBox` 属性（`已真机证实`）

- **现象**：导入不含 `NS_SymX`/`NS_SymY`/`NS_BottomSurface` 的真实 `.scdoc` 时，自动探测对称面或测量面直接抛出：
  `AttributeError: 'GeoFaceWrapper' object has no attribute 'BoundingBox'`。
- **结论与做法**：
  - 全仓禁止裸调 `f.BoundingBox`。
  - 统一复用 `skills/warpage-atoms/scripts/atoms/mech/common.py::_face_bounds_and_area(f)` 的四级安全回退：`Vertices` → `Edges.Vertices` → `BoundingBox` → `Centroid`。
  - 均不可用时返回已尝试属性列表并明确报错，避免裸崩。
  - 主线无 NS 真实 `.scdoc` 真机复测已确认 `import_trace` / `solve` / `results` 均不再崩溃。

## 3. Engineering Data `DataContainerReference` 无 `.Export()` 方法（`已真机证实`）

- **现象**：在 Workbench 2020 R2 中对 `eng_data = system.GetContainer(ComponentName="Engineering Data")` 调用 `eng_data.Export(FilePath=..., Format="AnsysXML")` 抛出：
  `'DataContainerReference' object has no attribute 'Export'`。
- **结论与做法**：
  - `tool_ed_export_xml` / `tool_ed_import_xml` 采用 **原生 API 探测优先 + `xml_snapshot_fallback`**（通过 `_parse_matml_snapshot` 与 .NET `System.Xml.XmlDocument` 读写结构化 XML，支持跨系统往返导出/删除/导入）。
  - 真机证据（commit `5cb9bbf`）：`ed_export_xml` (`exported=true`) → `ed_delete_material` (`deleted=true`) → `ed_import_xml` (`imported=true, added_materials=["LV_TMP_MAT"], total_materials=2`) 往返闭环通过。

## 4. 1/4 对称约束：`AddSymmetryRegion` 可直接原生生效（`已真机证实`）

- **结论**：Ansys 2020 R2 中 `Model.AddSymmetry().AddSymmetryRegion()` 配合 `SymmetryNormalType.XAxis` / `YAxis` 可正常挂载，无需回退 `Frictionless`。
- **真机证据**：主线无 NS 真实 `.scdoc` 复测 `symmetry_supports=["AI_Symmetry_SymX","AI_Symmetry_SymY"]`，`symmetry_fallback_reasons=[]`。

## 5. External Data → Mechanical Imported Trace 连线与诊断（`待主线复测`）

- **现象**：早期将 External Data 的 `Setup` 单元 `TransferData` 到 Static Structural 的 `"Setup"` 且未先 `Update` 源单元，主线真实 `.anf` 复测时 `Model` 子树深度 ≤6 扫描结果为 `trace_candidates=[]`，`trace_status="SKIPPED_NO_TRACE"`。
- **已采取修复**（commit `5cb9bbf`，本机无真实 `.anf` 未伪造实测）：
  1. `tool_transfer_external_data_to_setup` 默认目标组件改为 `"Model"`（并保留 `external_data_target_component` 可配）。
  2. `TransferData` 前先对 External Data 的 `Setup` 单元执行 `Refresh()` + `Update(AllDependencies=True)`。
  3. 传了 `--anf` 但 `trace_status != "IMPORTED"` 时，**提前到 `import_trace` 槽完成瞬间 fail-closed（`rc=3`）**，不再白跑 `mesh/settings/solve/results`。
  4. `slot_receipts/import_trace.json` 新增 `tree_dump`（深度 ≤3，最多 80 条节点 `path/name/type`；真机已采到 33 个 Model 子树节点），便于真实 `.anf` 复测定位对象层级。
  5. 收紧 `"Trace"` 关键字匹配：仅当同时具备 `ImportLoad` 属性（或类型名含 `Imported`/`ExternalData`）时才视为候选，防止误报。

## 6. 真实 `.wbpj` XML 链式共享拓扑格式（`已真机证实`）

- **现象**：简化单测常用的 `<System name="..."><DataSharedFrom System="..."/></System>` 与 Ansys Workbench 2020 R2 实际落盘 `.wbpj` XML 结构不同。
- **真实结构**：2020 R2 `.wbpj` 使用 `<Storage>/<ReferenceCache>/<ProjectReferenceList>`（UUID → 对象路径字典）+ `<Container Name="Schematic">` 内的 `$$<uuid>` 引用字段。
- **做法**：`direct_build.py::verify_chain_topology_xml()` 同时兼容真实 2020 R2 UUID 格式与简化测试 XML。

## 7. 非阻塞桥并发/UI/退出机制（`已真机证实`）

- **快速路径**：`ping` 与 `set_human_hold` 必须直接在 TCP 监听线程处理，**绕开 WinForms UI 队列与 `_HUMAN_HOLD` 锁**，否则人工独占或重算期间无法查询状态或远程解锁。
- **WinForms 编码安全**：IronPython 2.7 下向 WinForms 控件写入非 BMP 字符（如 emoji 代理对）会抛异常；设文案前统一走 `_sanitize_bmp()` 剔除。
- **HUD 滚动日志**：`CopilotHudForm` 在 200ms UI timer 内每 ~600ms 按字节游标增量尾读 `<run_dir>/run_log.txt`（最多 40 行，截断/换文件归零，新轮标记清空，内容变化才重绘），避免重算时冻结或滚动条跳回顶部。
- **退出行为**：`tool_shutdown()` 仅停止 TCP listener / timer / HUD，不会让 `RunWB2.exe` 自行结束；因此 `graceful_close_wb()` 发送 shutdown 后轮询自有 PID 有限时长（默认 `3.0s`），仍存活再仅清理自有 PID 树（`close_report.json` 记录 `shutdown_sent` / `exited_gracefully` / `force_killed` / `terminated_own_pid`）。

## 8. `SendCommand` 同步阻塞 WB UI 线程与 `Solve` 死锁（`已真机证实`）

- **现象**：在 Ansys 2020 R2 真实大模型（1/4 对称、十万级节点）上：
  - 经 Workbench UI 线程 `model_container.SendCommand(...)` 执行 `analysis.Solve(True)` 会**同步阻塞 WB 主 UI 线程**（导致 HUD 定时器停摆、日志无法刷新、`Continue` 按钮无响应），且大模型下可能写完 `.rst` 后永不返回（死锁）；
  - 经 `SendCommand` 执行 `analysis.Solve(False)` 为 no-op，不启动求解器。
- **结论与做法**：
  - `solve` 槽默认脱离 WB UI 线程下发，**绝不经 WB `SendCommand`**（`tool_run_mech_slot` 对含 `Solve(True)` 的 `solve` 槽 fail-closed 返回 `SOLVE_VIA_SENDCOMMAND_FORBIDDEN`）：
    1. 若环境配置了 `ANSYS_MECH_WS_PORT` / `plan.solve.ws_port`，走外部 `ws_inject.py::inject_mech_slot_ws()`；
    2. **本机标准 Ansys 2020 R2 默认无原生 ACT WS 端口**：`warpage_pipeline.py` 自动调用 `bridge.ensure_mech_listener()`，在 Mechanical 进程内以 IronPython 2.7 + .NET `TcpListener` + `WinForms.Timer(150ms)` 启动幂等直连监听（`:19080+`），再通过 `ws_inject.py::inject_mech_slot_direct_tcp(async_ack=True)` 直接下发求解；
  - **真机实测证据**：本机 Ansys 2020 R2 全 6 槽 `rc=0`（`116.98s`），`ensure_mech_listener` `0.3s` 启动，`solve` 执行期间 WB 桥 `ping()` 连续 19 次响应 **`0.7–24.9 ms`**（WB UI 线程 100% 空闲、HUD 与心跳持续刷新），数值精确回归 `uz_range_um=60.6047` / `signed_bow_um=-52.5074` / `fit_r2=0.999339`。

## 9. External Data 传至 `Model` 后 `Model.Geometry.Children` 混入裸 `DataModelObject`（`已真机证实`）

- **现象**：主线真机 `.anf` 将 External Data 传输目标改为 `Model` 后，`Model.Geometry.Children` 中出现无 `.Children` 属性的 `DataModelObject`（占位/导入节点），导致裸遍历 `for body in part.Children:` 抛出 `AttributeError`。
- **结论与做法**：`common.py::_iter_active_solid_bodies_with_diag()` 必须使用 `getattr(node, "Children", None)` 保护递归遍历，按 `hasattr(body, "GetGeoBody")` 与 `"Solid" in str(gb.BodyType)` 过滤，只对未 Suppressed 的 Solid 递增 0-based 序号。

