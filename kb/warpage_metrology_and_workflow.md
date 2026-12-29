# 翘曲指标口径、工作流与消费链审计经验

## 1. 底面双共面（内窗 vs 外框 rim）选面口径（`已真机证实`）

- **场景**：真实 SiP 封装底面在测量窗边缘常被分为两个 z=0 平面——例如大面积内窗（1/4 模型 `6.65×6.65 mm` ≈ `44.2225 mm²`）与窄外框带（约 `0.35 mm` 宽 ≈ `4.78 mm²`）。
- **规范**：
  - 主口径只取 **面积最大的单个共面 (`single_largest`)**，自动排除外框 rim。
  - 主线真机无 NS `.scdoc` 复测收据：`surface_scope_source="auto_z_largest_face:bottom:id=164:area=44.2225:excluded=1"`，936 节点精确落在 `x/y ∈ [0, 6.65], z=0`。
  - 3D 云图 HTML 必须显式区分 **“全模型诊断参考”** 与 **“单测量面主口径 KPI”**；支持 `--clim-min`/`--clim-max` 固定色阶与 `--unit`（`display_unit`）。

## 2. 1/4 对称 `signed_bow` 与二元二次曲面拟合（`已真机证实`）

- **1/4 对称外角内缩口径**：`metrics_atoms.py::compute_surface_metrics()` 实现为 `inset_1q = 2 * 0.05 = 0.10`，即外角采样点取 **`(0.90*Hx, 0.90*Hy)`**（中心 `(0, 0)` vs 外角）。
- **二元二次拟合 (`fit.json`)**：纯 stdlib 最小二乘拟合 `A x² + B y² + C xy + D x + E y + F`，在 `results` 后处理自动落盘 `fit.json` 并写入 `result.json["fit"]`（2020 R2 真机 A-01 实测 `R²=0.999339`, `RMS=0.362069 μm`），供每轮 `round_report.md` 直接引用。

## 3. 大网格保护与断点续跑（`已真机证实`）

- **WebGL 降采样**：`viewer_3d.py::downsample_mesh_3d_for_html()` 默认上限 `max_faces=25000`（优先保留 `on_measure` 测量面），避免 40 μm 真实网格（数万至数十万节点）卡死浏览器；完整精度始终保存在 `.vtu`。
- **`--resume` 工程恢复**：`checkpoint_manifest.json` 必须持久化 `wbpj_path`；`--resume` 时自动传给 `launch_managed_wb` / `open_project`，缺失时在 `--manage-wb` 模式下 fail-closed 报 `RESUME_WBPJ_NOT_FOUND`，禁止静默重建空白工程重跑。
- **停滞看门狗**：长 `solve` 期间由后台守护线程监控 `solve.out` 字节增长，超时无变化仅向 `run_log.txt` 与 stdout 写 `[WARN] PROGRESS_STALL`，**不杀进程**。

## 4. `warpage-tune` 安全边界

- **严禁修改 `Tref`**：`session.py` 强制拦截任何含 `tref_c` / `set_tref` 的指令（`TREF_FORBIDDEN`）。
- **反向恢复范围**：standalone `close_session()` 仅反向回放 `source=="user"` 的写入（以 `source="restore"` 留痕），保存一次后关闭自有进程；`attach` 模式 `detach()` 只写台账，绝不碰主线工程。
- **读回可信度提示**：`commands.json` 中 `readback` 为 `{"reliable": bool, "note": str}`，`reliable=false` 的命令在 `exec_command()` 返回中附带 `readback_warning`。

## 5. 常见“写入-读取断链”排查清单（自审计经验）

在多文件 / 多 skill 协同演化中，以下几类断链最易出现，修改参数或新增功能后应做一次成对 grep 检查：

1. **同名不同键**：例如 `body_material_map` vs `body_map`、`solve.cores` vs `solver.cores`、`results.measure_surface` vs `metrology.measure_surface`。
2. **注册了但未消费**：例如 `registry.json` 参数（曾发现 `trace_material`/`trace_discretization`/`trace_scope_all_bodies`、`large_deflection`、`add_equivalent_stress` 未被 `atoms/mech/*.py` 读取）。
3. **产物只写不读 / 只写一半**：例如 `request_plan.json` 此前仅在 `owns_wb and not wbpj_hint` 分支回写 `wbpj_path`；`run_log.txt` 只打 stdout 未落盘导致 HUD 无法尾读。
4. **单装隔离被破坏**：4 个 skill 均需在**无父仓库、无兄弟 skill、无 `AI_STCO_REPO_ROOT`** 的临时目录中独立跑通 `check_all.py` (`rc=0`)。
