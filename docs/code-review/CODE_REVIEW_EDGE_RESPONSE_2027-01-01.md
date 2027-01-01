# ai-stco `#04` 保存门禁收口回应

- 日期：2027-01-01
- 对应验收文档：`docs/code-review/CODE_REVIEW_EDGE_VERIFICATION_2027-01-01.md`
- 本轮修复提交：`d5bd027`（`d5bd027411946fc3340d64a10dba1a03cc40f764`）

## 1. 修复内容（`skills/warpage-study/scripts/calib_direct.py` 及 `.agents/skills/` 镜像）

1. **正常收尾先回读校验、再保存**：计算 `all_temps_have_baseline = bool(baseline_cte_ppm) and all(f"{t:g}" in baseline_cte_ppm for t in temps_c)`，先完成回写与 `ed_snapshot_fn()` 回读比对；仅当 `restore_ok and verify_ok_restore and checked_mats` 全真时才调用 `save_project_fn()`，否则跳过保存并记录 `ERROR`。
2. **异常路径同样要求完整基线**：`except RuntimeError:` 与 `except Exception:` 中，`_restore_ok_exc` 初值改为 `bool(baseline_cte_ppm) and all(f"{t:g}" in baseline_cte_ppm for t in temps_c)`，缺基线时不再误调 `save_project_fn()`。
3. **`RESTORE_MISMATCH` 固定返回非零退出码 `6`**：`summary_to_exit_code()` 对 `RESTORE_MISMATCH` 在默认与 `--strict-exit` 模式下统一返回 `6`（与既有退出码表一致）。

## 2. 四场景定向复测与门禁

| 场景 | `save_project_fn` 调用次数 | 结果 |
|---|---:|---|
| 求解完成，恢复回写抛出异常 | `0` | `RESTORE_MISMATCH`，默认退出码 `6` — **PASS** |
| 求解完成，恢复调用返回但材料值未改变 | `0` | `RESTORE_MISMATCH`，默认退出码 `6` — **PASS** |
| 求解完成，配置缺少 `baseline_cte_ppm` | `0` | `RESTORE_MISMATCH`，默认退出码 `6` — **PASS** |
| 首次求解抛出异常，配置缺少 `baseline_cte_ppm` | `0` | 保留原异常抛出 — **PASS** |

- `skills/warpage-study/scripts/sync_install.py`：`rc=0`
- `warpage-study` 独立临时目录隔离 `check_all.py`（排除 `.repo_root`/缓存、清空 `AI_STCO_REPO_ROOT` 与 `PYTHONPATH`）：`rc=0`

> 至此，二次复测与边界验收所列 `#02`、`#04`、`#05`、`#07`、`#10`、`#13`、`#15`、`#17` 的指定与边界用例已全部收口。后续暂缓事项（`#11`、`#14`、`#16` 及深层增强）维持此前文档说明。
