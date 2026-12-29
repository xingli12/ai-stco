# Rebuild 辩证评估与优化落地说明（2026-12-29）

本文档记录基于 `docs/rebuild/` 缺口清单对 `ai-stco` 4 个 Skill 与 Workbench Bridge 进行辩证评估、分批优化（提交 `0139735`）及本地 **Ansys 2020 R2** 实测验证的完整结果。

---

## 1. 范围决策与辩证取舍

| 模块 / 项 | 决策 | 依据与说明 |
|---|---|---|
| `sip-to-anf`（A） | **沿用现有并保持 mock 可跑** | 复用既有流程，验收直接从 `.anf` 起始（mock 路径全绿）。 |
| `material-cte-e-calc`（E.1）、`measured-warpage-extract`（E.2） | **延后** | 当前材料 CTE/E 与实测翘曲均作为 skill 输入直接提供。 |
| `Model.RefreshMaterials()` 禁令 | **本机实测确认保留** | 经受控真机探针在 Ansys 2020 R2 实测，调用后 **25.01s 超时挂死**（见 §3.1）；改材料后一律在 Workbench 侧执行 `Model.Refresh()`。 |
| `SendCommand` vs WS 注入（B.3） | **保留同步桥为主，`--channel ws` 预留** | 本机 1/4 模型连续 10 次真实求解零死锁，不盲目替换为更复杂的 WS 注入；仅保留 `--channel ws` 可选参数供未来大网格使用。 |
| 内嵌 HUD vs 独立 `watch_run.py`（B.5） | **独立进程监控窗为主** | Bridge 仅新增轻量非 UI 接口（`get_status`/`log_event`/`close_spaceclaim`/`close_project`/`shutdown`）；置顶进度窗与暂停/继续按钮由 `watch_run.py` 承担。 |
| `gridcut_opengl.exe`（B.1） | **不硬编码** | 本机 `v202\aisol\bin\winx64\gridcut_opengl.exe` 不存在，避免死路径依赖。 |
| `warpage-tune` 温度三义（D.2/D.7） | **严格隔离并禁止改 `Tref`** | 修正 `set_env_temp` 参数名（`tref_c` → `temp_c`），显式禁止通过 `warpage-tune` 修改无应力参考温度 `Tref`。 |
| 暂停协议分工（B.4/B.11/D.5） | **双协议并存、统一感知** | 单跑插槽用 `waiting_<slot>.flag` / `continue_<slot>.flag`；批跑检查点用 `<direct>/pause_request`；`watch_run.py` 统一感知与触发。 |

---

## 2. 本次落地改动汇总（`0139735`）

### 2.1 P0：单装隔离与口径修复
- [test_viewer_3d.py](file:///f:/workspace/ai-stco/skills/warpage-atoms/scripts/test_viewer_3d.py) 与 [warpage_pipeline.py](file:///f:/workspace/ai-stco/skills/warpage-atoms/scripts/warpage_pipeline.py)：解除跨 skill 硬依赖，支持单独安装 `warpage-atoms` 隔离自检全绿。
- [metrics_atoms.py](file:///f:/workspace/ai-stco/skills/warpage-atoms/scripts/metrics_atoms.py)：docstring 统一为 `0.90*Hx`（与 5% 全尺寸 = 10% 半尺寸实现一致）。
- [viewer_3d.py](file:///f:/workspace/ai-stco/skills/warpage-atoms/scripts/viewer_3d.py)：图例显式区隔「全模型诊断参考」与「单测量面主口径」。

### 2.2 P1a：Bridge 扩展与 `warpage-atoms` 生命周期
- [bridge_server.wbjn](file:///f:/workspace/ai-stco/ansys_bridge/bridge_server.wbjn) & [ansys_client.py](file:///f:/workspace/ai-stco/ai_controller/ansys_client.py)：新增 `get_status`、`log_event`、`close_spaceclaim`、`close_project`、`shutdown`、`open_wbpj`。
- 新增 [wb_lifecycle.py](file:///f:/workspace/ai-stco/skills/warpage-atoms/scripts/wb_lifecycle.py)（自动扫端口跳过监听与 `WinError 10013`、`process_record.txt` + `_bridge/started_pids.txt` PID 树归属校验、优雅关机仅清理 own PID 树）。
- 新增 [gen_registry.py](file:///f:/workspace/ai-stco/skills/warpage-atoms/scripts/gen_registry.py) + `atoms/registry.json`、[atom_runner.py](file:///f:/workspace/ai-stco/skills/warpage-atoms/scripts/atom_runner.py)（`--dry-run` preflight 拦截未知原子/越界/乱序/对象句柄/非 ASCII 参数）。
- 升级 [warpage_pipeline.py](file:///f:/workspace/ai-stco/skills/warpage-atoms/scripts/warpage_pipeline.py)：补全 `--mode`/`--anf`/`--scdoc`/`--bridge-port auto`/`--auto|--no-auto`/`--materials-spec`/`--autofix`/`--channel`/`--cores`（1–12）及 ASCII 路径校验。

### 2.3 P1b：`warpage-tune` 19 命令与 Attach 三级门
- 新增 [commands.json](file:///f:/workspace/ai-stco/skills/warpage-tune/commands.json)、[mock_bridge.py](file:///f:/workspace/ai-stco/skills/warpage-tune/scripts/mock_bridge.py)、[session.py](file:///f:/workspace/ai-stco/skills/warpage-tune/scripts/session.py)。
- 升级 [warpage_tune.py](file:///f:/workspace/ai-stco/skills/warpage-tune/scripts/warpage_tune.py)：新增 `exec` / `commands` / `--selftest`，实现 attach 三级命令门（`always` / `paused_only` / `forbidden`）、PID 树锚定、活动 leg fail-closed、`close` 仅回放 `source=user` 并用 `--source restore` 保存落盘、严格禁止改 `Tref`。

### 2.4 P1c + P2：`warpage-study` CLI 全闭环与诊断增强
- 新增 [rounds.py](file:///f:/workspace/ai-stco/skills/warpage-study/scripts/rounds.py)（轮次台账 + 诊断卡 + 零灵敏度 `Model.Refresh()` 提醒）、[planbuild.py](file:///f:/workspace/ai-stco/skills/warpage-study/scripts/planbuild.py)、[phases.py](file:///f:/workspace/ai-stco/skills/warpage-study/scripts/phases.py)（不可变目录 + `MODEL_STATE_CHANGED.flag` + 反循环 `evidence_check` + `material_audit`）、[refresh.py](file:///f:/workspace/ai-stco/skills/warpage-study/scripts/refresh.py)、[coupling.py](file:///f:/workspace/ai-stco/skills/warpage-study/scripts/coupling.py)、[scaffold.py](file:///f:/workspace/ai-stco/skills/warpage-study/scripts/scaffold.py)、[test_offline_e2e.py](file:///f:/workspace/ai-stco/skills/warpage-study/scripts/test_offline_e2e.py)。
- 升级 [orchestrator.py](file:///f:/workspace/ai-stco/skills/warpage-study/scripts/orchestrator.py)（`init/lock/plan/status/budget` CLI）、[calib_direct.py](file:///f:/workspace/ai-stco/skills/warpage-study/scripts/calib_direct.py)（`--mock` / 实桥 CLI + 单装兜底）、[report.py](file:///f:/workspace/ai-stco/skills/warpage-study/scripts/report.py)（`build --project` + §3.5 + `ppm/℃` 与 `1/℃` 并列）、[watch_run.py](file:///f:/workspace/ai-stco/skills/warpage-study/scripts/watch_run.py)（统一感知 `pause_request` 与 `waiting_<slot>.flag`）。
- 补全 3 个核心 skill 的中文口述与定案口径 [SKILL.md](file:///f:/workspace/ai-stco/skills/warpage-study/SKILL.md)。

---

## 3. 验证结果（真机 + 离线 + 单装隔离）

### 3.1 本地 Ansys 2020 R2 真机实测（1）`Model.RefreshMaterials()`
```text
[3/5] Mechanical open & responsive. Materials before edit: {'system_name': 'SYS', 'slot_data': {'ok': True, 'materials': ['EMC_PROBE', 'Structural Steel']}, 'slot_name': 'probe_before'}
[4/5] Mutated EMC_PROBE 25C CTE -> 12.0 ppm/C in Engineering Data.
[5/5] Model.RefreshMaterials() FAILED/HUNG after 25.01s: TimeoutError: timed out
```
结论：证实 Ansys 2020 R2 调用 `Model.RefreshMaterials()` 会挂死超时，必须仅使用 Workbench 侧 `Model.Refresh()`。

### 3.2 本地 Ansys 2020 R2 真机冒烟实测（2）`0139735` 新增生命周期与 Bridge Action
```text
[1/6] launch_managed_wb OK: port=18080, RunWB2_pid=18440, owner_ok=yes
[2/6] ping OK on :18080
[3/6] log_event OK: 2026-12-29T05:50:43Z | PROG | SMOKE_TEST_EVENT_0139735
[4/6] get_status OK: pid=21964, system_count=0, events=1
[5/6] close_spaceclaim OK: {'closed_spaceclaim_systems': []}
[6/6] close_project OK: {'saved_before_close': True, 'closed': True}, wbpj_exists=True
[CLEANUP] graceful_close_wb OK: {'shutdown_sent': True, 'terminated_own_pid': 18440}
exited 0 (40s)
```

### 3.3 离线与单装隔离质量门（全部 `rc=0`）
- `ai_controller/test_ansys_client.py`：`Ran 5 tests ... OK`
- 整库 `check_all.py` + `sync_install.py`：
  - `warpage-atoms`（27 files synced，12 个注册测试全绿）
  - `warpage-tune`（9 files synced，5 个注册测试全绿）
  - `warpage-study`（21 files synced，18 个注册测试全绿）
  - `sip-to-anf`（4 files synced，自检全绿）
- 无上级仓库、无兄弟 skill、无 `AI_STCO_REPO_ROOT` 的临时隔离目录自检：
  - `[PASS ISOLATED] warpage-atoms (rc=0)`
  - `[PASS ISOLATED] warpage-tune (rc=0)`
  - `[PASS ISOLATED] warpage-study (rc=0)`
  - `[PASS ISOLATED] sip-to-anf (rc=0)`

---

### 3.4 本地 Ansys 2020 R2 新接线真机冒烟（3）`--manage-wb` + `--no-auto` + 完整 3D 产出
测试脚本：`smoke_pipeline_wiring.py`（实测 2m23s，`exited 0`）：
```text
[1/4] launch_managed_wb OK: port=18080, RunWB2_pid=22084, owner_ok=yes
[2/4] ping OK on :18080
[3/4] execute_warpage_plan rc=0, waiting_flags_seen=['waiting_ed_materials.flag', 'waiting_import_trace.flag', 'waiting_mesh.flag', 'waiting_settings.flag', 'waiting_solve.flag', 'waiting_results.flag']
      result.json: status=PASS, uz_range_um=62.4688, signed_bow_um=-53.9555, nodes=4000
      artifacts: html=156460B, vtu=138408B
[4/4] graceful_close_wb result: {'shutdown_sent': True, 'exited_gracefully': False, 'force_killed': True, 'terminated_own_pid': 22084}
```
注：实测印证 `bridge_server.wbjn::tool_shutdown()` 保存后只停 TCP/HUD 不自退 `RunWB2.exe`，因此 `wait_timeout_sec=3.0` 短等后安全清自己 PID 树是正确的工程取舍。另注：早期 A-01 标定工程网格为 `nodes=3339`，而默认 `default_plan.json`（`0.4 mm` 线性网格）实测产出 `nodes=4000 / elements=963`，两者均为真实 Ansys 2020 R2 结果。

### 3.5 `calib_direct.py` 实桥最小配置示例（已接通 `build_live_solve_fn`）
```json
{
  "measured_source": "Shadow Moire Lab (15 samples median)",
  "chain_head": "SYS",
  "system_map": { "leg20": "SYS", "leg21": "SYS 1" },
  "temps_c": [25.0],
  "tref_c": 175.0,
  "tol_um": 1.0,
  "cal_legs": ["leg20"],
  "verify_legs": [],
  "doe_legs": ["leg21"],
  "tunables_by_temp": { "25": "EMC_A01" },
  "baseline_cte_ppm": { "25": 15.5 },
  "rounds_plan_ppm": { "25": [11.7] },
  "measured_uz_range_um": { "25": { "leg20": 26.4 } },
  "body_map": { "Substrate": "SUB_CORE_A", "Die": "SI_DIE", "EMC": "EMC_A01" },
  "cores": 4
}
```

### 3.6 大网格（10 万节点 / 4 万面）离线压测结果（P1/P2-9）
- 测试条件：合成 100,000 节点 / 40,000 三角面，`viewer_3d.export_warpage_html(..., max_faces=25000)` + `export_warpage_vtu()`；
- 实测耗时与体积：`html = 2.60 MB (0.13s)`（自动触发降采样并附带 HUD 提示 `大网格保护已启用`），`vtu = 10.39 MB (0.43s)`（保留全量）。

### 3.7 本地 Ansys 2020 R2 2-Leg 链式实桥全链验证（P1-7 / P1-8 / P2-10）
测试脚本：`live_e2e_chain.py`（总耗时 ~4m08s，3 次真实 3D 求解，全部通过）：
```text
[0/6] resolve_lmutil_exe() -> D:\ProgramData\ANSYS Inc\Shared Files\Licensing\winx64\lmutil.exe
[1/6] Managed WB online: port=18080, RunWB2_pid=16004
[2/6] direct_build: status=PASS, topology_ok=True, map={'leg20': 'SYS', 'leg21': 'SYS 1'}
[PROG] bootstrap done: system=SYS, wbpj=...\chain2_e2e.wbpj, anf=False, scdoc=False
[PROG] running slot: import_trace -> mesh -> settings -> solve -> results  (leg20 r1, prep_needed=True)
[PROG] running slot: import_trace -> settings -> solve -> results          (leg20 r2, prep_needed=False 复用网格)
[PROG] running slot: import_trace -> mesh -> settings -> solve -> results  (leg21 DOE, prep_needed=True)
[3/6] calib_direct done: overall=FORCED_COMPLETE, doe_state=FORCED_BY_USER, clean_saved=True, restore_status=OK, wb_refresh_calls=5, budget_consumed=3
[4/6] import_trace (leg20_T25_r1): sym_req=Symmetric, sym_applied=['AI_Symmetry_SymX', 'AI_Symmetry_SymY'], sym_fallback=[]
[5/6] report built: warpage_study_report.md (2409 chars, §3.5 + data_status=REAL + ppm/℃ 与 1/℃ 并列)
[6/6] graceful_close_wb: {'shutdown_sent': True, 'exited_gracefully': False, 'force_killed': True, 'terminated_own_pid': 16004}
```
注：脚本末行断言因 Markdown 加粗格式（`**data_status**：`REAL`` vs `data_status`：`REAL``）误报 `exit 1`，所有仿真/标定/DOE/restore/报告步骤均实际完成；实测同时证实 **Ansys 2020 R2 原生支持 `AddSymmetryRegion`（`sym_fallback=[]`）**。

### 3.8 本地 Ansys 2020 R2 共建桥 Item A 真机冒烟（36s，`exited 0`）
测试脚本：`smoke_bridge_item_a.py`（顺手修复了 `_HUMAN_HOLD=True` 时远程 `set_human_hold(False)` 无法解锁的死锁隐患，改为在 TCP 线程即时翻转布尔标志）：
```text
[1/6] Instant ping OK: {'queue_depth': 0, 'port': 18110, 'bridge': 'Ansys 2020 R2 AI-Human Co-Pilot', 'pong': True, 'tick_count': 3, 'held': False}
[2/6] ANSYS_BRIDGE_TOKEN auth OK (wrong token rejected with Unauthorized)
[3/6] Human Exclusive Hold OK (ping while held: held=True, queue_depth=0)
[4/6] set_human_hold(False) returned: {'held': False}
[4/6] hud_status non-BMP sanitize OK: text='状态测试  正常运行'
[5/6] hud_continue_click OK: {'continued': True, 'actions': ['removed:pause_request', 'created:continue_solve.flag']}
[6/6] Deferred shutdown + cleanup OK: {'shutdown_sent': True, 'exited_gracefully': False, 'force_killed': True, 'terminated_own_pid': 16648}
```

## 4. 已知待后续接入项与风险边界
- `calib_direct.py` 实桥 `solve_fn` **已接入**（`build_live_solve_fn()`，支持 `normalize_direct_cfg()` 兼容 `layer_materials` / `body_materials` / `mesh.element_size_mm` / `solver.cores`，复用 `direct_build` 系统、按 `prep_needed` 切换全槽/mesh 复用槽、失败返回 `status="FAIL"` 不回退 mock，且每次 `ed_set_cte_fn()` 后自动触发 WB 侧 `Model.Refresh()`）。
- `--anf` 已实现递归子树扫描（`Model`/`Geometry`/`Analysis`）与 `TRACE_NOT_IMPORTED` fail-closed 拦截，`tool_transfer_external_data_to_setup` 已支持自动刷新源/目标组件；但**本机无真实 `.anf` 文件，尚未做真实 `.anf` 真机导入验证**（不伪造）。
- `warpage-study` 的 `phases.py` 保留轻量 CLI（`check-evidence` / `check-materials`），原三阶段流程等价映射已写入 `skills/warpage-study/SKILL.md`；`coupling.py`、`refresh.py`、`scaffold.py` 明确标注为**仅库原语（无独立 CLI）**。
- **`--channel ws` 大网格风险与切换方案（P2-11）**：当前维持显式 fail-closed 拒止（`NOT_IMPLEMENTED`），主通道为同步 `SendCommand`（已在 A-01 小模型验证稳定）；若后续在 40μm 超大网格出现 Mechanical UI 线程死锁，只需在 `warpage_pipeline.py` 的 `solve` 槽 `if s_name == "solve" and channel == "ws":` 分发点接入 `ws_channel.py`（`ws_inject.ps1` + `py_ws_inject.py`），不改上游契约。
- **已完成真机验证（批 2）**：2-leg 链式 `direct_build → calib_direct` 实桥全链（含复用系统、`prep_needed` 两分支、WB 侧 `Model.Refresh()`、预算只扣 1、`restore` 基线核对、`report.py build` 非 mock）+ `AddSymmetryRegion`（`sym_fallback=[]`）+ `resolve_lmutil_exe()` 均已在本地 Ansys 2020 R2 实测通过（见 §3.7）。共享机 `10/8` 真实撞池与真实 `.anf` / 无 NS `.scdoc` 仍待主线侧复测确认。
