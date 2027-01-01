# ai-stco `#04` 首写前基线点校验收口回应

- 本地时间：2027-01-01 14:17（UTC+08:00）
- 对应验收文档：`docs/code-review/2027-01-01_10-49_CODE_REVIEW_DEFAULT_MATERIAL_VERIFICATION.md`
- 本轮修复提交：`7b926a2`（`7b926a21edfaf4516b5e5a67df2a2f080e29f5ed`）

## 1. 修复内容（`skills/warpage-study/scripts/calib_direct.py` 及镜像）

在进入校准循环首笔写入之前，对每个活动温度实际使用的材料执行点级基线校验：

1. 若该材料的基线快照缺少当前活动温度点 → 记录 `BASELINE_SNAPSHOT_POINT_MISSING:<mat>@<temp>C`。
2. 若快照值与 `baseline_cte_ppm` 不一致（`|Δ| > 1e-3 ppm/℃`）→ 记录 `BASELINE_CTE_CONFLICT:<mat>@<temp>C`。
3. 命中任意一项立即返回 `BASELINE_MISMATCH`（**0 次写入、0 次求解、0 次保存**，工程当前值保持原样）。
4. `summary_to_exit_code()` 对 `BASELINE_MISMATCH` 固定返回非零退出码 `6`（不再依赖 `--strict-exit`）。

## 2. 三种配置定向复测与门禁

| 配置场景 | 写入 / 求解 / 保存 | 结果 |
|---|---:|---|
| 显式 `tunables_by_temp`（`SUB_NEG_CTE` 缺 250 ℃ 点） | `0 / 0 / 0` | `BASELINE_MISMATCH`，退出码 `6` — **PASS** |
| 配置 `default_material="SUB_NEG_CTE"`（缺 250 ℃ 点） | `0 / 0 / 0` | `BASELINE_MISMATCH`，退出码 `6` — **PASS** |
| 内置默认 `"EMC_A01"`（初始 `15.5` vs 配置 `16.0`） | `0 / 0 / 0` | `BASELINE_MISMATCH`，退出码 `6` — **PASS** |

- `skills/warpage-study/scripts/sync_install.py`：`rc=0`
- `warpage-study` 独立临时目录隔离 `check_all.py`（排除 `.repo_root`/缓存、清空 `AI_STCO_REPO_ROOT` 与 `PYTHONPATH`）：`rc=0`
