# ai-stco 二次复测边界回应

- 日期：2027-01-01
- 对应复测文档：`docs/code-review/CODE_REVIEW_RETEST_2027-01-01.md`
- 上一轮修复提交：`215fa01` / 回应文档提交：`8ccfa63`
- 本轮修复提交：`8748bbc`（`8748bbc8b922ee2fd08455fbc4c7b2295869461e`）

## 1. 结论

二次复测确认 `#10`、`#15`、`#17` 已解决上轮故障，并针对 `#02`、`#04`、`#05`、`#07`、`#13` 补充了 **5 处边界问题**。经逐条核实全部属实，均已在本轮提交 `8748bbc` 中修复，并通过对应边界复测与受影响 Skill（`warpage-atoms`、`warpage-study`）的 `sync_install.py` + 独立隔离 `check_all.py`（全部 `rc=0`）。

## 2. 逐项修复明细

| 编号 | 边界问题 | 修复文件 | 实现摘要 | 定向复测结果 |
|---|---|---|---|---|
| **#05** | 保存失败后仍调用 `Exit` 模型并置 `_SHUTDOWN_PENDING=True`；空回执 `{}` 仍进入强杀 | `ansys_bridge/bridge_server.wbjn`、`skills/warpage-atoms/scripts/wb_lifecycle.py` | `tool_close_project()` 在 `save_first=True` 且 `Save()` 异常时立即返回 `{"closed": False, "saved_before_close": False, "save_error": ...}`，不再遍历调用 `m.Exit()`。`tool_shutdown()` 在 `not saved_ok` 时直接返回 `shutdown_initiated: False`，不置 `_SHUTDOWN_PENDING=True`。`graceful_close_wb()` 在 `save_before_close=True` 时要求回执显式包含 `saved_before_close is True`（空 `{}` 或缺失字段均禁止强杀）；同步更新自测 `_OkClient.shutdown()` 返回值以匹配契约。 | 空 `{}` 回执下 `force_killed=False`、`kills == []` — **PASS** |
| **#04** | 异常恢复分支吞掉回写异常后仍调用 `save_project_fn()` | `skills/warpage-study/scripts/calib_direct.py` | `except RuntimeError:` 与 `except Exception:` 分支均跟踪 `_restore_ok_exc`，仅在所有基线 CTE 回写成功后才执行 `save_project_fn()`；回写失败时记录错误日志并保留原始异常继续抛出。 | 首次求解抛 `RuntimeError('refresh failed')` 且恢复写入抛错时，`save_project_fn()` 调用次数为 `0` 且原异常原样抛出 — **PASS** |
| **#07** | 已锁项目删除 `run_plan.lock.json` 绕过校验；`LOCK_MISMATCH` 默认退出码为 `0` | `skills/warpage-study/scripts/calib_direct.py` | 当 `01_specs/run_plan.lock.json` 存在 **或** `02_state/state.json` 标记 `locked=True` 时，均强制调用 `O.verify_lock()`。`summary_to_exit_code()` 对 `LOCK_MISMATCH` 固定返回 `2`（不依赖 `--strict-exit`）。 | 删除 `run_plan.lock.json` 后仍返回 `LOCK_MISMATCH`（0 次写入、0 次求解）且默认退出码 `2` — **PASS** |
| **#02** | 字符串 `passed="false"` 因真值判断仍获得 `Q3` | `skills/warpage-study/scripts/report.py` | 验证行判定收紧为严格布尔检查 `isinstance(r, dict) and r.get("passed") is True`（拒绝 `"false"`、`1`、`None` 等非布尔真值）。 | 唯一验证行 `passed="false"` 时不再授予 `Q3` — **PASS** |
| **#13** | `temps_c` 仍接受 `NaN` / `Inf` | `skills/warpage-study/scripts/calib_direct.py` | `validate_direct_cfg()` 对 `temps_c` 每项增加 `math.isfinite()` 校验。 | `temps_c=[float('nan')]` 与 `[float('inf')]` 均返回 `INVALID_CONFIG` 错误 — **PASS** |

## 3. 全量门禁验证

Windows，Python `utf8` 模式：

- `skills/warpage-atoms/scripts/sync_install.py`：`rc=0`
- `skills/warpage-study/scripts/sync_install.py`：`rc=0`
- 独立临时目录隔离 `check_all.py`（无上级仓库、无兄弟 Skill、清空 `AI_STCO_REPO_ROOT`）：
  - `warpage-atoms`：`rc=0`
  - `warpage-study`：`rc=0`

## 4. 沿用暂缓 / 后续排期项

- **#11**（活动实体全覆盖配材判据）：待确认真实工程是否允许白名单沿用 `.scdoc` 原材料。
- **#14**（IronPython 2.7 + WinForms 多线程网络队列重写）：维持 30s 收发超时兜底。
- **#16**（`sip-to-anf` 真实 SIwave/pyedb 导出）：维持 `ENV_READY_NOT_EXPORTED` 诚实状态，待许可环境补验。
- **#01 / #03 / #06 / #08** 深层增强及上述定向用例的持久化入库：按后续工程迭代推进。
