# ai-stco `#04` 非有限回读与过期摘要收口回应

- 本地时间：2027-01-01 18:21（UTC+08:00）
- 对应复测文档：`docs/code-review/2027-01-01_18-15_CODE_REVIEW_BASELINE_PREWRITE_RETEST.md`
- 本轮修复提交：`4c2d264`（`4c2d26428eacf47b76533f547099e5d7c2ca54e2`）

## 1. 修复内容

1. **快照比对双边有限性校验**（`skills/warpage-study/scripts/contract.py` 及镜像）
   - `compare_material_snapshots()` 对 `tref_c`、`density_kg_m3`、`youngs_pa`、`poissons_ratio`、`cte_per_c` 全部新增 `math.isfinite()` 校验；恢复回读出现 `NaN`/`Inf` 时直接报告 mismatch 并阻止保存。
2. **基线拒绝后持久化失败摘要**（`skills/warpage-study/scripts/calib_direct.py` 及镜像）
   - `baseline_mismatches` 分支返回前写入 `03_runs/direct/summary.json`（含 `overall="BASELINE_MISMATCH"`、`clean_saved=False`、`restore_status="NOT_RUN"` 与 `data_status`），避免 `report.build_report_from_project()` 沿用上次 `PASS` / `Q3`。

## 2. 定向验证与门禁

| 场景 | 结果 |
|---|---|
| 恢复回读 `cte_per_c=NaN` | `CTE@25.0C mismatch: expected=1.55e-05, actual=nan` — **PASS** |
| 同项目先 `PASS` 后 `BASELINE_MISMATCH` | 报告显示 `BASELINE_MISMATCH`，不再残留 `PASS`/`Q3` — **PASS** |

- `skills/warpage-study/scripts/sync_install.py`：`rc=0`
- `warpage-study` 独立临时目录隔离 `check_all.py`（排除 `.repo_root`/缓存、清空 `AI_STCO_REPO_ROOT` 与 `PYTHONPATH`）：`rc=0`
