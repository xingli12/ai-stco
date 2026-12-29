---
name: warpage-tune
description: Use when attaching to a running Ansys 2020 R2 Workbench bridge during a paused checkpoint or interactive session to inspect or adjust CTE, mesh size, core count, environment load temperature, save, pause, resume, or inspect the interrupts.jsonl ledger.
---

# warpage-tune：交互调参与运行中干预（中文口述协议）

## 核心红线
1. **温度三义绝不混用**：
   - **工况载荷温度 `temp_c`**：`set_env_temp` 控制（如 `25 ℃` / `250 ℃`）。
   - **CTE 表温度点 `temp_c`**：`set_cte` 控制（修改某材料在某温度行的割线 CTE）。
   - **无应力参考温度 `Tref`（如 `175 ℃`）**：**严禁通过 `warpage-tune` 修改**；若用户提出改 `Tref`，必须拒止并提示走项目配置修改与重新标定流程。
2. **单位防呆**：外部 CTE 一律按 `ppm/℃` 口述与回读（如“39”= `39.0 ppm/℃`，带 `e-5` 按 `1/℃` 自动换算并念回）；仅在 Workbench ED 写入边界转为 `1/℃`。长度默认 `mm`（`40um` 自动换算 `0.04 mm` 回读）；核数上限 `12`。
3. **禁止 `Model.RefreshMaterials()`**：本机 Ansys 2020 R2 实测确认该函数会导致 Mechanical UI / SendCommand 挂死超时；改材料后一律在 Workbench 侧执行 `Model.Refresh()`。
4. **撤销与收尾纪律**：手工撤销或 `close` 收尾必须带 `--source restore`；`close` 仅回放 `source=user` 的 `before` 值，随后 `save` 一次并仅关闭自身 PID 树（绝不未保存关窗）。

## 口述交互协议（执行 5 步）
1. **查目录**：先读 `commands.json`（或运行 `warpage_tune.py --run-dir <dir> commands`），对照口述别名找候选命令。
2. **消歧**：若涉及“温度 / leg / 单位”二义性，必须先向用户确认，绝不猜测。
3. **回读确认**：列出将要执行的 `cmd_id`、目标 `leg`、参数 `diff` 及级联代价（如“改 CTE 需 WB 侧刷新并重新求解；`set_cores` 非数学写不失效当前标定轮”）。
4. **执行落账**：调用 `warpage_tune.py --run-dir <dir> exec --id <cmd_id> --args '<json>' [--leg <leg>]`，自动记录 `before`/`after` 到 append-only 台账与 `interrupts.jsonl`。
5. **结果念回**：向用户回报读回值（同时给出 `ppm/℃` 与 `1/℃` 换算）、`diff` 与台账行号。

## Attach 模式三级命令门（运行批处理期间随时干预）
- **随时允许（`always`）**：`session_status`, `list_materials`, `get_cte_table`, `set_cte`, `save_wbpj`, `save_mech`, `get_env_temp`, `get_mesh_info`（Mechanical 只读探针仅允许作用于当前已开 leg，判不出则 fail-closed 拒绝）。
- **仅暂停期允许（`paused_only`，存在 `<direct>/pause_request`）**：`set_env_temp`, `set_cores`, `set_dd_scope`, `set_body_material`, `set_mesh_size`, `regen_mesh`。
- **永远拒绝（`forbidden`）**：`solve`, `switch_leg`, `open_wbpj`, `close_wbpj`, `read_result`。
- **PID 树锚定**：attach 前校验主线 `<direct>/_bridge/started_pids.txt`，不在自己启动的进程树内拒绝盲连；`detach` 仅关闭台账，绝不动主线工程。
