# ai-stco 代码审查二次复核回应

- 日期：2027-01-01
- 对应复核文档：`docs/code-review/CODE_REVIEW_FOLLOWUP_2027-01-01.md`
- 上一轮修复提交：`1b481ba` / 回应文档提交：`f50d8ad`
- 本轮修复提交：`215fa01`（`215fa01c58576dbb86ccb0e4b13102aed4d3b637`）

## 1. 结论

二次复核指出的 **5 个优先缺陷（`#15`、`#17`、`#05`、`#07`、`#10`）** 以及 **3 处漏口（`#02`、`#04`、`#13`）** 经逐条核实全部属实，均已在本轮提交 `215fa01` 中修复，并通过对应定向回归与 4 个 Skill 的 `sync_install.py` + 独立隔离 `check_all.py`（全部 `rc=0`）。

## 2. 本轮修复明细

| 编号 | 原复核结论 | 本轮修复文件 | 修复内容 | 定向验证结果 |
|---|---|---|---|---|
| **#15** | 未通过（直连结果路径断开） | `skills/warpage-atoms/scripts/ws_inject.py` | `inject_mech_slot_direct_tcp()` 在落盘执行前将打包脚本中的 `out_path = "..."` 重写为本次唯一 `req_result_path`，保证发送端、脚本与轮询端指向同一文件；未匹配到 `out_path` 的非打包脚本退回轮询 `result_json_path`。 | 用 `bundle_mech_slot('solve', {}, std_out)` + 模拟 TCP 接收端校验 `out_path == req['result_file']`，返回 `42.0` 并镜像回写 `solve.json` — **PASS** |
| **#17** | 未通过（首次改名失败误删旧安装） | 4 个 Skill 的 `scripts/sync_install.py` | 拆分 `moved_old_to_bak`、`placed_new`、`rollback_failed` 状态：仅当 `placed_new=True` 才清理目标目录；仅当 `moved_old_to_bak=True` 才回滚备份；回滚失败时保留 `.bak` 目录并输出路径。 | 4 个安装器分别模拟首次 `os.replace` 抛 `PermissionError`，均返回 `1` 且旧目录 `f.txt == 'old'` 完好保留 — **PASS** |
| **#05** | 部分通过（桥端保存失败仍返 True 并触发强杀） | `ansys_bridge/bridge_server.wbjn`、`skills/warpage-atoms/scripts/wb_lifecycle.py` | `tool_shutdown()` 改用 `tool_close_project()` 实际返回的 `saved_before_close`；`graceful_close_wb()` 检查回执，若 `save_before_close=True` 且回执 `saved_before_close is False`，拒绝强杀并返回 `kill_blocked_reason="SAVE_OR_SHUTDOWN_FAILED_KEEP_PROCESS"`。 | 模拟回执 `saved_before_close=False` 时 `force_killed=False`、`kills == []` — **PASS** |
| **#07** | 部分通过（锁路径不一致） | `skills/warpage-study/scripts/calib_direct.py` | 锁文件路径由 `02_state/lock.json` 修正为 `orchestrator.py` 的规范路径 `01_specs/run_plan.lock.json`。 | 正常建档上锁后篡改 `01_specs/profile.json`，标定返回 `LOCK_MISMATCH`（0 次写入、0 次求解）— **PASS** |
| **#10** | 未通过（材料覆盖写了 `table` 且清错缓存） | `skills/warpage-atoms/scripts/warpage_pipeline.py` | `apply_materials_spec()` 改回规范 4 数组（`temps_c`、`youngs_mpa`、`poissons_ratio`、`secant_cte_ppm`）；`validate_and_normalize_plan()` 改为每次重算 `plan["_boundary_converted_materials"]`，避免 `setdefault` 旧缓存阻塞覆盖。 | CLI `--mock --materials-spec` 返回 `rc=0`，3 种材料全保留，`EMC_A01` 为 `E=1.2e10 Pa`、`CTE=14e-6/℃` — **PASS** |
| **#02** | 部分通过（缺来源或失败验证行仍可拿 Q3） | `skills/warpage-study/scripts/report.py` | 缺失 `data_status`/`source` 时默认标为 `UNVERIFIED`（降级 `Q0`）；有 `verify` 明细时要求全部 `passed=True` 才允许 `Q3`。 | 缺失来源及含 `passed=False` 验证行的摘要均不再授予 `Q3` — **PASS** |
| **#04** | 部分通过（普通 `RuntimeError` 绕过恢复） | `skills/warpage-study/scripts/calib_direct.py` | 在 `except RuntimeError:`（非 `SOLVE_FAILED`）分支 re-raise 前先执行基线 CTE 恢复与保存；同时补齐遗漏的 `import math`。 | 首次求解抛出 `RuntimeError('refresh failed')`，写入序列为 `[14.0, 15.5]` — **PASS** |
| **#13** | 部分通过（`NaN` 容差仍通过校验） | `skills/warpage-study/scripts/calib_direct.py` | `validate_direct_cfg()` 使用 `math.isfinite()` 校验 `tol_um`。 | `tol_um=float('nan')` 被拒绝 — **PASS** |

## 3. 全量门禁验证

Windows，Python `utf8` 模式：

- `skills/warpage-atoms/scripts/sync_install.py`：`rc=0`
- `skills/warpage-study/scripts/sync_install.py`：`rc=0`
- `skills/warpage-tune/scripts/sync_install.py`：`rc=0`
- `skills/sip-to-anf/scripts/sync_install.py`：`rc=0`
- 4 个 Skill 独立临时目录隔离 `check_all.py`（无上级仓库、无兄弟 Skill、清空 `AI_STCO_REPO_ROOT`）：4/4 `rc=0`

## 4. 明确留待后续讨论的项（本轮未改）

- **#11**（活动实体全覆盖配材判据）：待确认真实工程是否允许显式白名单沿用 `.scdoc` 原材料。
- **#14**（IronPython 2.7 + WinForms 多线程网络队列重写）：维持 30s 收发超时兜底，待真机若复现长任务心跳阻塞再专项评估。
- **#16**（`sip-to-anf` 真实 SIwave/pyedb 导出）：维持 `ENV_READY_NOT_EXPORTED` 诚实状态，待许可环境补验。
- **#01 / #03 / #06 / #08** 的深层增强（统一执行权限模型、跨多次单温运行的验证集合并、快捷命令与 `exec` 统一路径、无台账时的模型指纹缓存键）：按后续工程需求排期推进。
