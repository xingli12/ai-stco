# ai-stco `#04` 默认材料快照覆盖收口回应

- 日期：2027-01-01
- 对应验收文档：`docs/code-review/CODE_REVIEW_CLI_VERIFICATION_2027-01-01.md`
- 本轮修复提交：`eceea6b`（`eceea6b6dd264e98b42c681e94d9103c931705ba`）

## 1. 修复内容（`skills/warpage-study/scripts/calib_direct.py` 及镜像）

先构造 `required_temps_by_mat`（对每个活动温度解析实际材料，覆盖显式 `tunables_by_temp`、配置 `default_material` 和内置默认 `"EMC_A01"`），再直接派生：

```python
required_mats = sorted(required_temps_by_mat.keys())
tracked_set = list(required_mats)
```

显式映射、配置默认材料与内置默认材料现均走同一套快照补采、温度点覆盖检查与保存门禁。

## 2. 三种配置定向验证与门禁

| 配置方式 | 保存次数 | 结果 |
|---|---:|---|
| 显式 `tunables_by_temp`（`SUB_NEG_CTE` 空表） | `0` | `RESTORE_MISMATCH`，退出码 `6` — **PASS** |
| 配置 `default_material="SUB_NEG_CTE"`（空表） | `0` | `RESTORE_MISMATCH`，退出码 `6` — **PASS** |
| 内置默认 `"EMC_A01"`（无 25 ℃ 映射、无 `default_material`，恢复值 `16.0` vs 初始 `15.5`） | `0` | `RESTORE_MISMATCH`，退出码 `6` — **PASS** |

- `skills/warpage-study/scripts/sync_install.py`：`rc=0`
- `warpage-study` 独立临时目录隔离 `check_all.py`（排除 `.repo_root`/缓存、清空 `AI_STCO_REPO_ROOT` 与 `PYTHONPATH`）：`rc=0`
