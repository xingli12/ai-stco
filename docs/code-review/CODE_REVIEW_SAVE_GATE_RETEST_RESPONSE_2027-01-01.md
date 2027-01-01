# ai-stco `#04` CLI 扩展测试回应

- 日期：2027-01-01
- 对应验收文档：`docs/code-review/CODE_REVIEW_SAVE_GATE_RETEST_2027-01-01.md`
- 本轮修复提交：`6a14b11`（`6a14b11172ab41c5b8c78a78f8a4d77bcabf77ba`）

## 1. 修复内容（`skills/warpage-study/scripts/calib_direct.py` 及镜像）

1. **A：单温运行只恢复本次触及的温度**：`_restore_verify_and_save()` 遍历 `baseline_cte_ppm` 时跳过不在 `active_temp_keys` 中的温度点，`--temps 25` 不再写入 250 ℃ 的 `SUB_NEG_CTE`。
2. **B：按“材料 + 温度点”检查基线快照完整性**：新增 `_snap_has_temp()` 与 `required_temps_by_mat`，若已有快照的 `secant_cte_table` 缺少本次需要核对的温度点（例如 `[]`），自动补采最新快照；若仍缺目标温度点则 `coverage_ok=False`，禁止保存并返回 `RESTORE_MISMATCH`（`rc=6`）。
3. **对齐 `--mock` 初始材料表**：`if args.mock:` 预填 `baseline_cte_ppm` 对应的初始 `cte_state`，模拟真实 Workbench Engineering Data 已有基线表的行为。

## 2. 验证结果

| 场景 | 结果 |
|---|---|
| A：单温 25 ℃ 运行（配置同时含 250 ℃ `SUB_NEG_CTE`） | 250 ℃ 写入次数为 `0`，保持 `-100.0`，`restore_status=OK` — **PASS** |
| B：双温运行但 `SUB_NEG_CTE` 快照 `secant_cte_table: []` | 自动补采并检出 `-100` vs `-120`，`save=0`、`RESTORE_MISMATCH`、`rc=6` — **PASS** |

- `skills/warpage-study/scripts/sync_install.py`：`rc=0`
- `warpage-study` 独立临时目录隔离 `check_all.py`（排除 `.repo_root`/缓存、清空 `AI_STCO_REPO_ROOT` 与 `PYTHONPATH`）：`rc=0`
