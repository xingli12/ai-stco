# 自测用例输入与真机验证产物总目录

> 本目录归档了 **Ansys 2020 R2** 上 A-01 公开基准封装算例（`11.0 × 11.5 × 0.68 mm`，1/4 对称，`Tref = 175 ℃`）的**完整输入配置、求解输出、3D 可拖拽交互云图（含同步 X/Y/Z 坐标轴与原点参考线）、VTK `.vtu` 及 Mechanical 原生四视角截图**，方便离线复核与检查。

## 1. 测试用例输入（`inputs/`）

- [default_plan.json](inputs/default_plan.json)：默认 6 槽位标准输入计划模板
- [sample_sip_materials.json](inputs/sample_sip_materials.json)：A-01 温变材料库（`SUB_CORE_A` / `SUB_CORE_B` / `SI_DIE` / `EMC_A01`）
- [A01_T25C_request_plan.json](inputs/A01_T25C_request_plan.json)：`25 ℃` 真机求解冻结输入计划（含 `ppm/℃` 与底层 `1/℃` 对照）
- [A01_T250C_request_plan.json](inputs/A01_T250C_request_plan.json)：`250 ℃` 免重网格切换冻结输入计划

## 2. 真机三维输出与截图（已标定 `Core-A`）

### 室温 `25 ℃`（`uz_range = 26.5716 µm`, `signed_bow = -23.8051 µm`）
- 3D 交互云图（含右下角同步 **X/Y/Z** 坐标轴指示器 + 模型空间原点参考轴）：[A01_T25C/warpage_3d.html](A01_T25C/warpage_3d.html)
- ParaView 通用格式：[A01_T25C/warpage_3d.vtu](A01_T25C/warpage_3d.vtu)
- 数值与状态：[result.json](A01_T25C/result.json) | [actual_model_state.json](A01_T25C/actual_model_state.json) | [surface_nodes.json](A01_T25C/surface_nodes.json) | [warpage_mesh_3d.json](A01_T25C/warpage_mesh_3d.json)
- Mechanical 原生四视角截图：[iso](A01_T25C/views/contour_iso.png) / [top](A01_T25C/views/contour_top.png) / [bottom](A01_T25C/views/contour_bottom.png) / [side](A01_T25C/views/contour_side.png)

### 高温 `250 ℃`（`uz_range = 16.5673 µm`, `signed_bow = +8.4024 µm`）
- 3D 交互云图（含右下角同步 **X/Y/Z** 坐标轴指示器 + 模型空间原点参考轴）：[A01_T250C/warpage_3d.html](A01_T250C/warpage_3d.html)
- ParaView 通用格式：[A01_T250C/warpage_3d.vtu](A01_T250C/warpage_3d.vtu)
- 数值与状态：[result.json](A01_T250C/result.json) | [actual_model_state.json](A01_T250C/actual_model_state.json) | [surface_nodes.json](A01_T250C/surface_nodes.json) | [warpage_mesh_3d.json](A01_T250C/warpage_mesh_3d.json)
- Mechanical 原生四视角截图：[iso](A01_T250C/views/contour_iso.png) / [top](A01_T250C/views/contour_top.png) / [bottom](A01_T250C/views/contour_bottom.png) / [side](A01_T250C/views/contour_side.png)

## 3. 标定与门禁 DOE 报告

- A-01 `Q3` 完整标定与 `Core-A` vs `Core-B` DOE 报告：[A01_Q3_DOE/report_Q3_full_doe.md](A01_Q3_DOE/report_Q3_full_doe.md) | [A01_Q3_DOE/summary.json](A01_Q3_DOE/summary.json)
- 子项目 1 端到端 7/7 真机验收回执：[SP1_live/live_verification_report.json](SP1_live/live_verification_report.json)
