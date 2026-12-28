# 封装翘曲仿真分析报告

- **总状态**：`PASS` | **DOE 门禁状态**：`FINAL` | **复现资格**：`Q3`
- **残差口径**：`sim_um - measured_um`
- **恢复基线校验**：`clean_saved=True` (`OK`)
- **实测数据来源**：CAD&Graphics 2012 Hanamicro A-01 Shadow Moire Table 5 (29-sample mean: 25C=26.4um, 250C=17.0um)

## 各温度标定摘要（两温度分列、不加权）

| 温度 (℃) | 调参材料 | 最终 CTE (ppm/℃) | 判定 |
|---:|---|---:|---|
| 25 | `EMC_A01` | 11.7289 | `CONVERGED` |
| 250 | `EMC_A01` | 39.2168 | `CONVERGED` |

## DOE 对比表（严格按标定状态与温度物理隔离）

#### CALIBRATED — 25 ℃（按 UZ 极差升序，不与其他标定状态混排）

| Leg | uz_range (µm) | signed_bow (µm) | 标定状态 | forced |
|---|---:|---:|---|---|
| `Core-B` | 20.7080 | -19.4572 | `CALIBRATED` | `False` |
| `Core-A` | 26.4837 | -23.4712 | `CALIBRATED` | `False` |

#### CALIBRATED — 250 ℃（按 UZ 极差升序，不与其他标定状态混排）

| Leg | uz_range (µm) | signed_bow (µm) | 标定状态 | forced |
|---|---:|---:|---|---|
| `Core-B` | 10.9900 | 0.3848 | `CALIBRATED` | `False` |
| `Core-A` | 16.7775 | 8.0798 | `CALIBRATED` | `False` |

## 标准声明与适用边界

- **当前复现资格等级**：**`Q3`** — Full Multi-Temp Calibrated & Verified
- **翘曲主口径**：单测量面（`bottom` / `top`）`Directional Deformation Z` 的 `UZ max − min`（`µm`）；全模型极差仅作诊断参考。
- **带符号翘曲**：`signed_bow = 中心 − 四角均值`（1/4 对称模型严格按全尺寸 5% 内缩 = 半模 10% 内缩外角等价计算）。
- **残差统一定义**：**`residual_um = sim_um − measured_um`**（正值 = 仿真偏高，负值 = 仿真偏低）。
- **标定参数物理性质**：本项目按温度独立调参得到的是**线弹性等效 Secant CTE（Effective CTE）**，仅在各载荷步独立从 `Tref` 出发、无塑性/粘弹性/吸湿历史耦合假设下解耦；若 DOE 变体大幅改变基板厚宽或残铜率，需注意外推风险。
- **网格与审批声明**：客户口径固定 `40 µm` 网格（节点数相近仅为必要条件，不等同于薄层厚向收敛）；**算法 `PASS` ≠ 人工 `engineering_approval` 批准**。

### Q0–Q4 复现资格分级表

| 等级 | 名称 | 准入条件 | 允许结论边界 |
|---|---|---|---|
| `Q0` | Offline / Mock Only | Executed with --mock or missing real solver evidence. | Workflow, schema, and report template validation only. |
| `Q1` | Real Solve (Uncalibrated) | Real Ansys 2020 R2 solve PASS; materials verified; no physical measurement calibration. | Same-material relative DOE ranking only. |
| `Q2` | Calibrated Single-Temp / Partial | Calibrated at one temperature point OR forced DOE override (FORCED_BY_USER). | Calibrated temperature point trend within tested package family. |
| `Q3` | Full Multi-Temp Calibrated & Verified | All profile temps CONVERGED within tolerance (L-inf) AND independent verify leg PASS AND valid measured_source. | Comparative DOE selection and calibrated absolute prediction for same stackup family. |
| `Q4` | Mesh-Convergence & Hysteresis Qualified | Q3 PLUS documented mesh-independence study (<5% delta) AND material viscoelastic/hysteresis correlation. | Production sign-off candidate (still requires human engineering_approval). |
