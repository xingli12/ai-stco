# ai-stco 独立代码审查回应报告

- 回应日期：2027-01-01
- 对应审查文档：`docs/PROJECT_CODE_REVIEW_2027-01-01.md`（审查基线提交 `79c9facde7ab3544905d6d307ffa19c34ddd4f64`）
- 本次修复提交：`1b481ba`（`1b481bab0d3340e39112b4d3fab73a1a92ba8ed5`），4 个 skill 源文件与 `.agents/skills/` 安装副本均已通过 `sync_install.py` 同步并校验。

## 1. 总体结论与处置口径

感谢本次高质量、带复现证据的审查。23 项发现经对照源码逐条核实后，处置如下：

- **已修复并验证：21 项**（P0 6 项、P1 12 项、P2 3 项——其中 `#14` 采取最小超时加固而非多线程重写，`#16` 采取状态诚实化而非接入真实 SIwave 导出）。
- **暂缓 / 待业务策略确认：2 项**
  - `#11`（活动实体全覆盖配材判据）：待确认真实工程是否允许显式“白名单沿用 `.scdoc` 原材料”。
  - `#14` 的 IronPython 多线程网络队列重写：已在本次加 `ReceiveTimeout`/`SendTimeout=30000` 兜底；在 Ansys 2020 R2 IronPython 2.7 + WinForms 下改写多线程 socket 队列风险较高，暂不重写架构。

> 说明：本次修复为离线代码加固与门禁验证，**未启动 Ansys 2020 R2 / SIwave 真机环境**。所有 `real_solve` 相关结论均基于源码、替身回调与离线测试。

## 2. 逐条回应清单（23 项）

### P0（6 项）

| 编号 | 状态 | 改动文件 | 实现摘要 |
|---|---|---|---|
| **01** 桥脚本执行权限 | **已修复（保留原子执行能力）** | `ansys_bridge/bridge_server.wbjn` | `BRIDGE_HOST` 默认值由 `0.0.0.0` 改为 `127.0.0.1`；绑定非回环地址时若未配置 `ANSYS_BRIDGE_TOKEN`，启动阶段直接抛出 `REFUSE_REMOTE_BIND_WITHOUT_TOKEN` 拒绝启动。`run_mech_slot` 仍保留动态脚本执行能力以支持 2020 R2 原子槽位编排，远程场景必须显式配置 token。 |
| **02** mock 缓存混入 real + 默认 Q3 | **已修复** | `skills/warpage-study/scripts/calib_direct.py`、`skills/warpage-study/scripts/report.py`、`skills/warpage-study/scripts/test_project_w_fixture.py` | `--mock` 设置 `data_status="MOCK"` 并写入独立缓存 `resume_state_mock.json`；真实模式读 `resume_state.json` 且仅接受 `source=="real_solve"` 的缓存条目。`report.py` 优先根据 `summary["data_status"]`/`source` 计算 `effective_source`，`MOCK` 报告即使不传 `--source` 也降为 `Q0`；`Q3` 要求 `overall=="PASS"`、`clean_saved=True`、`verify_ok=True`。 |
| **03** 空验证集 / 单温筛选放行 DOE | **已修复** | `skills/warpage-study/scripts/calib_direct.py`、`skills/warpage-study/scripts/test_warpage_study.py` | `verify_ok` 改为 `bool(verify_legs) and len(set(verify_legs) & set(cal_legs)) == 0`（空验证集或与标定集重叠均不能通过）；`--temps` 筛选前保存 `full_temps_c` 并用于 `merge_calib_state()`，避免将单温筛选覆盖成全量温度列表。 |
| **04** 无快照 `clean_saved=True` + 异常跳过恢复 | **已修复** | `skills/warpage-study/scripts/calib_direct.py` | `clean_saved` 改为 `bool(restore_ok and save_ok and verify_ok_restore and checked_mats)`，无快照时不再标记 `clean_saved=True`；未捕获异常路径补齐基线恢复与保存动作。正常收尾时 `not clean_saved` 置 `overall="RESTORE_MISMATCH"`；若已有 `aborted_reason`（如 `BUDGET_EXHAUSTED` / `BLOCKED_LICENSE`）则保留原中断原因不掩盖。 |
| **05** 保存失败仍强杀 Workbench | **已修复** | `skills/warpage-atoms/scripts/wb_lifecycle.py` | `save_before_close=True` 且 `shutdown()` 失败时默认**不强杀进程**，返回 `kill_blocked_reason="SAVE_OR_SHUTDOWN_FAILED_KEEP_PROCESS"`；仅显式传 `allow_force_kill_on_save_error=True` 才允许强杀自身 PID 树。同时检查 `taskkill` 返回码为 `0` 后才标记 `force_killed=True`。 |
| **06** `warpage-tune` 未操作 Mech 报 OK / 拒绝 rc=0 | **已修复** | `skills/warpage-tune/scripts/session.py`、`skills/warpage-tune/scripts/warpage_tune.py` | 真实桥缺少对应 mock 属性时（`set_env_temp`、`set_cores`、`set_dd_scope`、`set_body_material`、`set_mesh_size`、`regen_mesh`、`solve`、`read_result`）不再静默成功，改为抛出 `NotImplementedError("LIVE_BRIDGE_UNSUPPORTED: ...")`。CLI 返回状态为 `REJECTED`/`FAIL`/`ERROR`/`BLOCKED` 时退出码改为 `2`。 |

### P1（14 项）

| 编号 | 状态 | 改动文件 | 实现摘要 |
|---|---|---|---|
| **07** 工程锁与双开检查 | **已修复** | `skills/warpage-study/scripts/calib_direct.py`、`skills/warpage-study/scripts/guard.py` | 存在 `02_state/lock.json` 且未显式设置 `allow_unlocked=True` 时，开跑前强制 `O.verify_lock(project_dir)`，校验失败直接返回 `LOCK_MISMATCH`。`guard.py` 在 PowerShell 进程探测返回非零退出码时返回 `WARN`（含 `rc` 与 stderr），不再误判为 `OK`。 |
| **08** 续跑忽略待处理调参 | **已修复** | `skills/warpage-study/scripts/calib_direct.py` | 查缓存前先读取 `interrupts.jsonl` 未消费事件；命中 `set_mesh_size`/`regen_mesh`/`set_body_material`/`set_dd_scope` 或 `mesh`/`prep`/`geometry`/`material` 失效域时，清除对应 `leg`（或全局）的 `prepped_legs` 与 `done_solves` 缓存。 |
| **09** `planbuild` ↔ `pipeline` 字段不一致 | **已修复** | `skills/warpage-study/scripts/planbuild.py` | 对齐为 `warpage_pipeline.py` 规范字段：`materials.body_map`、`boundary_and_load.temp_c`、`metrology.measure_surface`、`geometry.source`/`scdoc_path`、`solver.cores`/`large_deflection`。已通过 `build_plans_for_project() -> validate_and_normalize_plan()` 直连验证。 |
| **10** `apply_materials_spec` 字段不匹配 | **已修复** | `skills/warpage-atoms/scripts/warpage_pipeline.py` | 按 `name` 合并、输出 `youngs_mpa`（`E * 1e-6`）与标准 `table` 结构，并在覆盖后清除 `_boundary_converted_materials` 强制重算边界单位转换。 |
| **11** 未配材实体仍判 `VERIFIED` | **暂缓待确认** | — | 需业务侧确认：真实工程中是否允许“显式白名单沿用 `.scdoc` 自带材料”，还是严格要求全部活动实体必须在 `body_map` 中显式映射。确认后补齐共享审计逻辑。 |
| **12** 真实路径缺 3D 网格回退 mock | **已修复** | `skills/warpage-atoms/scripts/warpage_pipeline.py` | `real_solve` 路径缺失 `warpage_mesh_3d.json` 时不再调用 `build_mock_mesh_3d` 伪造 3D 网格与 VTU，改为记录 `mesh_3d_status="MESH_3D_MISSING"`。 |
| **13** 非有限数值被判健康 | **已修复** | `skills/warpage-atoms/scripts/metrics_atoms.py` | `evaluate_solve_health()` 增加 `math.isfinite()` 校验，`temp_c`/`tref_c` 非有限返回 `NON_FINITE_TEMPERATURE`，`uz_range_um` 为 `NaN`/`Inf` 返回 `ZERO_OR_NOISE_WARPAGE`。 |
| **14** 单监听线程阻塞 | **部分加固（不重写多线程）** | `ansys_bridge/bridge_server.wbjn` | 为 TCP 客户端设置 `ReceiveTimeout = 30000` 与 `SendTimeout = 30000`，防止半包长期占死监听线程。暂不在 IronPython 2.7 + WinForms 下重写为多线程网络队列，避免引入宿主机并发稳定性风险。 |
| **15** Mechanical 异步投递缺 `req_id` | **已修复** | `skills/warpage-atoms/scripts/ws_inject.py` | `inject_mech_slot_direct_tcp()` 每次投递生成唯一 `req_id`（`uuid.uuid4().hex[:12]`）及独立脚本/结果/哨兵路径（`slot_{slot}_{req_id}_*`），收到本次结果后才镜像写回标准路径，并在返回值与异常中附带 `req_id`。 |
| **16** `sip-to-anf` 正式分支只做探测 | **已修复（状态诚实化）** | `skills/sip-to-anf/scripts/sip_export.py` | 未实际调用导出生成 `.anf` 时，状态改为 `ENV_READY_NOT_EXPORTED` 并显式写入 `"exported": False`，不再产生“已导出”误解。真实 SIwave/pyedb 导出仍待许可环境验证。 |
| **17** `sync_install.py` 先删后拷无回滚 | **已修复** | 4 个 skill 的 `scripts/sync_install.py` | 统一改为：先复制到同级 `.staging.<pid>` 校验 MD5 → 若存在旧版则改名为 `.bak.<pid>` → `os.replace` 切换并运行目标端 `check_all.py` → 任意步骤失败自动回滚 `.bak.<pid>` 并清理临时目录。`warpage-atoms` 同时拒绝源/目标目录重叠。 |
| **18** Windows 大小写工况冲突 | **已修复** | `skills/warpage-atoms/scripts/cases_build.py` | `preflight_check_cases_spec()` 中 `case_id` 去重改为 `cid.lower()` 大小写不敏感校验，拦截 `A` 与 `a` 在 Windows 下的覆盖冲突。 |
| **19** 预算可被负数增加 | **已修复** | `skills/warpage-study/scripts/orchestrator.py` | `consume_budget()` 强制校验 `count` 为正整数（拒绝 `bool`、`<=0` 及非整数），否则抛出 `ValueError`。 |
| **20** HTML 导出直接拼接输入 | **已修复** | `skills/warpage-atoms/scripts/viewer_3d.py` | `__TITLE__` 使用 `html.escape(title, quote=True)`，嵌入 `<script>` 的 JSON 将 `</` 转义为 `<\/`，并使用单次 `re.sub` 替换避免用户输入与模板占位符二次冲突。 |

### P2（3 项）

| 编号 | 状态 | 改动文件 | 实现摘要 |
|---|---|---|---|
| **21** 槽位顺序与去重预检 | **已修复** | `skills/warpage-atoms/scripts/warpage_pipeline.py` | `validate_and_normalize_plan()` 新增 `DUPLICATE_SLOT` 与 `SLOT_OUT_OF_ORDER` 检查，拒绝如 `["results","solve","solve"]` 的乱序/重复槽位列表。 |
| **22** 旧 `continue_<slot>.flag` 放行下次暂停 | **已修复** | `skills/warpage-atoms/scripts/warpage_pipeline.py` | 进入暂停前清除同名残留 `continue_<slot>.flag`，恢复后同时删除 `waiting_` 与 `continue_` 标记文件。 |
| **23** 混合残差符号诊断相反 | **已修复** | `skills/warpage-study/scripts/calib_direct.py` | `evaluate_round_verdict()` 改为 `any(v > tol_um for v in vals)` 判别超差方向，避免容差内反号数值干扰整体方向判断。 |

## 3. 验证记录

以下检查均在 `1b481ba` 对应源码与镜像上实测通过（Windows，Python `utf8` 模式）：

| 检查项 | 结果 |
|---|---|
| `skills/warpage-atoms/scripts/sync_install.py`（新 staging+rollback 流程） | `rc=0` |
| `skills/warpage-study/scripts/sync_install.py` | `rc=0` |
| `skills/warpage-tune/scripts/sync_install.py` | `rc=0` |
| `skills/sip-to-anf/scripts/sync_install.py` | `rc=0` |
| 独立临时目录隔离 `check_all.py`（无上级仓库、无兄弟 skill、清空 `AI_STCO_REPO_ROOT`） | 4/4 `rc=0` |
| `ai_controller/test_ansys_client.py` | `rc=0` |
| 定向回归：`#02`（MOCK 降级 Q0）、`#05`（保存失败默认不强杀 / 显式授权才强杀）、`#06`（`REJECTED` 退出码 `2`）、`#09`（`build_plans_for_project` → `validate_and_normalize_plan` 零报错且字段逐项一致）、`#10`、`#13`（`NaN` 拦截）、`#18`（`A`/`a` 冲突）、`#19`（负数预算）、`#20`（`</title><script>` 转义）、`#21`（重复/倒序槽位拦截）、`#23`（混合符号） | 全部通过 |

## 4. 同步调整的旧测试断言说明

1. `skills/warpage-atoms/scripts/wb_lifecycle.py` 自测：原断言要求保存/关闭失败时仍强杀 PID，现已拆分为“默认不强杀（`SAVE_OR_SHUTDOWN_FAILED_KEEP_PROCESS`）”与“显式 `allow_force_kill_on_save_error=True` 才强杀”两个分支。
2. `skills/warpage-study/scripts/test_warpage_study.py` 两条空 `verify_legs` 用例：原断言要求 `overall == "PASS"`，现改为验证“标定本身 `CONVERGED`，但因缺少独立验证集 `verify_ok=False`、`overall == 'NOT_CONVERGED'`”。
3. `skills/warpage-study/scripts/test_project_w_fixture.py` 模拟真实求解回调：补充 `"source": "real_solve"` 标记，以符合 `#02` 真实缓存准入要求。
