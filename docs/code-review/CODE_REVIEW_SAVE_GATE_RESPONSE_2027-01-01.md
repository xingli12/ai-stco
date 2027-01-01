# ai-stco `#04` 保存门禁复核回应

- 日期：2027-01-01
- 对应复核文档：`docs/code-review/CODE_REVIEW_SAVE_GATE_VERIFICATION_2027-01-01.md`
- 本轮修复提交：`d3b6c7b`（`d3b6c7b542d6b0b1278e72f00a6f154992ba264f`）

## 1. 修复摘要（`skills/warpage-study/scripts/calib_direct.py`、`test_warpage_study.py` 及镜像）

1. **部分快照自动补齐 + 完整材料覆盖校验**：按本次 `temps_c` 实际涉及的可调材料计算 `required_mats`，逐项检查并自动补采缺失的基线快照（不再因已有一份快照就跳过其他材料）；保存前要求 `checked_mats` 覆盖全部 `required_mats`。
2. **正常收尾与异常退出共用恢复/回读/保存门禁**：抽成 `_restore_verify_and_save()` 统一执行完整基线检查 → 回写 CTE → 快照比对 → 覆盖率校验 → 通过才调用 `save_project_fn()`，同时移除重复恢复代码。
3. **预算中断不掩盖恢复失败退出码**：`summary_to_exit_code()` 在 `overall == "RESTORE_MISMATCH"` 或 `restore_status == "RESTORE_MISMATCH"` 时均返回 `6`（`summary["overall"]` 仍保留原中断原因如 `BUDGET_EXHAUSTED`）。
4. **测试夹具对齐**：`test_warpage_study.py` 中双温用例 `test_full_cal_verify_doe_restore_order_and_unified_residual` 补齐 `SUB_NEG_CTE` 基线快照。

## 2. 定向复测与门禁

| 场景 | 保存次数 | 结果 |
|---|---:|---|
| 双温仅提供 `EMC_A01` 快照，`SUB_NEG_CTE` 初始 `-100` / 恢复 `-120` | `0` | 自动补采 `SUB_NEG_CTE` 并检出不一致，`RESTORE_MISMATCH` — **PASS** |
| 异常路径恢复值 `16.0` vs 初始快照 `15.5` | `0` | 共用快照回读拦截并保留原异常 — **PASS** |
| 预算耗尽（`max_solves=0`）+ 恢复写入抛错 | `0` | `overall=BUDGET_EXHAUSTED`、`restore_status=RESTORE_MISMATCH`、默认/严格退出码 `6 / 6` — **PASS** |

- `skills/warpage-study/scripts/sync_install.py`：`rc=0`
- `warpage-study` 独立临时目录隔离 `check_all.py`（排除 `.repo_root`/缓存、清空 `AI_STCO_REPO_ROOT` 与 `PYTHONPATH`）：`rc=0`
