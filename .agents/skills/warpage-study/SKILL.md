---
name: warpage-study
description: Use when orchestrating an end-to-end SIP package warpage study across material calibration, independent verification, gated DOE comparison, project locking, solve budgeting, or formal Q0-Q4 reporting in Ansys 2020 R2.
---

# warpage-study：端到端封装翘曲标定与 DOE 编排（中文协议与定案口径）

## 实测定案与工程红线
1. **实测定案口径（规则固化）**：
   - T30/T260（或 A-01 的 25 ℃/250 ℃）实测基准取 **15 样品绝对值中值**（且 T30 取**升温起点**，非回程终点）；
   - 量测取**底面内窗口径**，`dd_scope=bottom` 取最大面积底面，单测量面为主口径；
   - **两温度分列不合并、不加权**；标定按温度独立（每温度各自调该温度段 CTE），可选用 `coupling.py` 诊断跨温耦合；
   - 统一残差口径：`residual_um = sim_um - measured_um`；外部 CTE 一律 `ppm/℃`，仅在 ED 写入边界转 `1/℃`。
2. **反循环与材料门禁**：
   - 严禁把仿真结果（`result.json` / `.rst` / `simulated`）充当实测值（`phases.py::evidence_check` 拦截并标 `UNCALIBRATED_EVIDENCE_MISSING`）；
   - 零材料定义或默认 `Structural Steel` 凑数直接拒跑；模型状态漂移写 `MODEL_STATE_CHANGED.flag` 并禁止进入正式报告；
   - 算法 `PASS` ≠ 人工工程批准（签字永远单独记录）。
3. **进程、锁与预算纪律**：
   - `guard.py` 只读 `Win32_Process` 命令行，同工程双开拒启（rc=6），绝不 `taskkill` 非自己进程；
   - `BLOCKED_LICENSE` 既不扣预算也不盲目重试；预算耗尽立即停机出中间报告（`BUDGET_EXHAUSTED`）；
   - 禁止 `Model.RefreshMaterials()`（本机实测 2020 R2 冻死 Mechanical UI），改材料后只在 Workbench 侧 `Model.Refresh()`。

## 标准 CLI 工作流
1. **建档与冻结**：`orchestrator.py init --project <dir> --profile ... --cases ...` → `orchestrator.py lock --project <dir> --signer <name>` → `orchestrator.py plan --project <dir> --phases 23`。
2. **多系统链式建工程**：`direct_build.py --config ... --out ...wbpj`（去重 External Data + 严格 1-to-1 链式 ED 共享 + 真实 Ansys 2020 R2 `.wbpj` XML 拓扑断言）。
3. **直写标定与门禁 DOE**：`calib_direct.py --project <dir> --config ... [--mock] [--force-doe]`，配合 `rounds.py`（轮次台账 + 二次/线性拟合诊断卡）与 `watch_run.py`（置顶进度窗，同时感知 `<direct>/pause_request` 与单跑 `waiting_<slot>.flag`）。
4. **双通道人工介入**：暂停期支持 `warpage-tune` 口述调参或 Workbench GUI 手改材料（恢复时自动 diff 感知、确认补录 `interrupts.jsonl` 并触发 WB 侧刷新）。
5. **正式报告**：`report.py build --project <dir>` 输出含 **§3.5 直写标定与数据状态**、**ppm/℃ 与 1/℃ 并列**、**CALIBRATED / FORCED_BY_USER / UNCALIBRATED 物理隔离 DOE 表** 及 **Q0–Q4 资格声明** 的 Markdown 报告。

## 原三阶段流程 ↔ 本库 CLI 等价映射
| 原三阶段 | 本库对应入口 | 说明 |
|---|---|---|
| 阶段 1：ECAD 前处理 | 外部输入侧 skill（`.sip → .anf` / 材料 / 实测）或 `sip-to-anf` | 直接提供 `.anf`、材料参数与实测数值 |
| 阶段 2：建档、链式建工程与标定 | `orchestrator.py init/lock/plan` → `direct_build.py` → `calib_direct.py` + `rounds.py` | 含 `build_live_solve_fn`、自动 WB 侧 `Model.Refresh()`、预算与锁门禁 |
| 阶段 3：门禁 DOE 与正式报告 | `calib_direct.py`（自动按收敛门禁放行 DOE）→ `report.py build --project <dir>` | `phases.py` 提供 `check-evidence` / `check-materials` 轻量 CLI；`coupling`/`refresh`/`scaffold` 为纯库原语 |
