# ai-stco `#04` 首写前基线校验三缺口收口回应

- 本地时间：2027-01-01 18:00（UTC+08:00）
- 对应验收文档：`docs/code-review/2027-01-01_14-24_CODE_REVIEW_BASELINE_PREWRITE_VERIFICATION.md`
- 本轮修复提交：`b8c8019`（`b8c8019eb41870a651e02fe03c29a1d84e7bd1f7`）

## 1. 修复内容（`skills/warpage-study/scripts/calib_direct.py`、`test_project_w_behavior.py` 及镜像）

1. **整份快照无法取得**：首写前检查中 `_snap is None` 不再跳过，直接记录 `BASELINE_SNAPSHOT_MISSING:<mat>@<temp>C`。
2. **缺少指定温度的恢复值**：`_tk not in baseline_cte_ppm` 时直接记录 `BASELINE_CTE_MISSING:<mat>@<temp>C`，在首次写入前拦截。
3. **非有限恢复值**：
   - `validate_direct_cfg()` 校验 `baseline_cte_ppm` 每项均为有限数值（拒绝 `"NaN"`、`Inf`、`bool`）。
   - 首写前点级检查使用 `math.isfinite()` 校验快照值与配置值（异常记 `BASELINE_CTE_NON_FINITE:<mat>@<temp>C`）。
4. **测试夹具对齐**：`test_project_w_behavior.py` 中 `B6`、`F12`、`F13` 原本使用 `ed_snapshot_fn=lambda *_: {}`，现改为返回与 `baseline_cte_ppm` 一致的初始快照。

## 2. 定向验证与门禁

| 场景 | 结果 |
|---|---|
| 快照读取回调抛 `RuntimeError("unavailable")` | `0 writes / 0 solves / 0 saves`、`BASELINE_MISMATCH`、`rc=6` — **PASS** |
| 缺少 `baseline_cte_ppm["25"]` | `0 writes / 0 solves / 0 saves`、`BASELINE_MISMATCH`、`rc=6` — **PASS** |
| `baseline_cte_ppm["25"] = "NaN"` | `INVALID_CONFIG`、`rc=2` — **PASS** |

- `skills/warpage-study/scripts/sync_install.py`：`rc=0`
- `warpage-study` 独立临时目录隔离 `check_all.py`（排除 `.repo_root`/缓存、清空 `AI_STCO_REPO_ROOT` 与 `PYTHONPATH`）：`rc=0`
