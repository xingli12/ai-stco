# 子项目 1 设计规格说明：`ansys_bridge` 升级与 `warpage-atoms` 单次翘曲原子层

- **日期**：2026-12-28
- **状态**：待用户审查（Subproject 1 of 4）
- **目标环境**：Windows x64 + Ansys 2020 R2（本地路径 `D:\ProgramData\ANSYS Inc\v202`，IronPython 2.7 服务端 + Python 3 外部控制端）
- **关联背景**：
  - 参考 [封装翘曲仿真审查.md](../../封装翘曲仿真审查.md) 的架构演进形态，将 `ai-stco` 从悬臂梁 PoC 升级为生产级分层 AI Skill 体系的第一层（通信桥扩展 + 单次翘曲五槽位原子层），并从底层架构直接闭环审查收敛清单中的相关 P0/P1/P2 问题；
  - 对齐 [封装翘曲公开测试用例清单.md](../../封装翘曲公开测试用例清单.md) 中的 **B-03（Timoshenko 双层板解析对照）** 与 **A-01（韩美半导体 11×11.5×0.68 mm 超薄封装公开实测算例，`Tref = 175 ℃`）** 作为内置基准几何与材料卡参数源，为后续子项目 3 真实标定闭环提供同源算例。

---

## 1. 目标与边界

### 1.1 本子项目解决的问题
1. **扩充常驻通信桥 `ansys_bridge`**：在保持单一 `:18080` 非阻塞 TCP 队列（`ConcurrentQueue + WinForms.Timer + HUD`）和原有 10 个 PoC Action 100% 向后兼容的前提下，补齐封装翘曲所需的**工程读写、链式 Engineering Data 共享、温变 `E(T)` 与 `Secant CTE(T)` 精确读写与全量快照回读、参数化 1/4 SIP 多层基准几何生成、Mechanical 模块化槽位注入执行**能力。
2. **构建 `skills/warpage-atoms` 单次翘曲原子 Skill**：提供可通过 `--atoms-plan` 驱动且支持按槽位裁剪的五槽位幂等求解通道（`ed_materials → import_trace → mesh → settings → solve → results`），同时支持 `--mock` 零许可离线执行与真机桥接执行。
3. **内置工程质量闸门**：在 `warpage-atoms` 内落地 `check_all.py`（编译闸 + 自测发现性断言 + 单元测试 + 离线 e2e）与 `sync_install.py`（全绿后同步至 `.agents/skills/warpage-atoms` 并做 MD5 与目标复测），并在本机 Ansys 2020 R2 上完成包含 `30 ℃ → 260 ℃` 免重网格温度切换在内的真机闭环验证。

### 1.2 本子项目暂不包含的内容（归属后续子项目）
- 运行时挂靠命令 CLI 与 `interrupts.jsonl` 台账生产器（归属 **子项目 2：`skills/warpage-tune`**）；
- 多轮标定迭代状态机、`pause_request` 检查点调度、预算台账、`direct_build.py` / `calib_direct.py` 与正式项目报告（归属 **子项目 3：`skills/warpage-study`**）；
- `.sip → .anf` SIwave/pyedb 层叠探针转换（归属 **子项目 4：`skills/sip-to-anf`**）。

### 1.3 本子项目直接闭环的审查问题清单
| 审查编号 | 原问题描述 | 本子项目落地设计 |
|---|---|---|
| **P0 #1** | 对外 `ppm/℃` 与 `1/℃` 混用，负 CTE 无范围告警 | 全链路配置、CLI、产物 JSON 对外统一使用 **`ppm/℃`**；仅在写 Ansys ED 底层边界做 `× 1e-6` 转 `1/℃`；超出 `[-200, +200] ppm/℃` 产出 `OUT_OF_PHYSICAL_RANGE` 显式告警 |
| **P0 #2** | `dd_scope=all` 混入厚度热膨胀与侧边奇异点，污染单面实测口径 | `solve/results` 强制按 `measure_surface`（`bottom` 对应 `NS_BottomSurface`、`top` 对应 `NS_TopSurface`，无命名面时按外表面拓扑过滤）提取**主口径 `uz_range_um`**；全模型 `dd_all_uz_range_um` 仅作辅助诊断字段单列 |
| **P0 #3** | `signed_bow` 在 1/4 对称模型上按四角点云取点失真 | 节点指标模块内置 `quarter_symmetry=True` 模式：在 1/4 象限模型下显式以对称中心 `(x_min, y_min)` 邻域中位数减唯一真外角 `(x_max, y_max)` 内缩 5% 邻域中位数计算（与四象限镜像严格等价），同时保留全模型 `quarter_symmetry=False` 四角模式 |
| **P1 #8** | 1/4 模型靠弱弹簧约束 Z 向刚体位移，缺反力/刚体漂移健康检查 | `results` 槽位采集结构支反力/弱弹簧平衡指标与 Z 向刚体偏移告警，超阈值写入 `health_warnings` 并标记健康状态 |
| **P1 #9** | `autofix(set_cores)` 自动重试与“失败不自动重跑”纪律冲突 | 默认 `allow_safe_core_fallback=False`（失败保留 `fail_diag.json` 立即退出，绝不静默重跑）；仅显式传 `--allow-safe-core-fallback` 且错误匹配 HPC 核数许可超限时回落 `4` 核重试 1 次，并落盘 `autofix_note.json` |
| **P1 #10** | `add_thermal_condition` 删多余项 `except: pass` 静默吞错且未真机复验 | 删除多余 `ThermalCondition` 失败时记录失败对象并立即抛错阻断（绝不吞错）；在本子项目真机验收中执行 `30 ℃ → 260 ℃` 连续切换并核验模型树仅存单一温度载荷 |
| **P1 #12** | 基线核对仅查 CTE 表，漏查 `E(T)`、`ν`、`Tref` | `bridge_server.wbjn` 提供 `ed_get_material_snapshot`，完整回读 `tref_c`、`elasticity_table`（温度/杨氏模量/泊松比）与 `secant_cte_table` |
| **P2 #13** | 零翘曲防线阈值 `1e-9 μm` 过小，拦不住数值噪声 | 前置校验 `abs(temp_c - tref_c) > 1e-6`，后置要求 `uz_range_um >= 1e-3 μm`，否则判 `ZERO_OR_NOISE_WARPAGE` 拒信 |

---

## 2. 目录与模块划分

```text
ai-stco/
├── start_ansys_2020r2_bridge.bat          # 自动发现 RunWB2.exe（AWP_ROOT202 -> D:\ProgramData\ANSYS Inc\v202 -> C:\Program Files\...）
├── ansys_bridge/
│   ├── bridge_server.wbjn                 # Workbench 2020 R2 IronPython 2.7 常驻非阻塞通信桥
│   └── templates/
│       ├── sc_create_beam.py              # 既有悬臂梁模板（保留）
│       ├── mech_setup_solve.py            # 既有悬臂梁求解模板（保留）
│       └── sc_create_sip_1q.py            # 新增：SpaceClaim V20 参数化多层 SIP 1/4 对称封装生成脚本
├── ai_controller/
│   ├── ansys_client.py                    # 外部 Python 3 强类型客户端 SDK + Function Calling Schema
│   └── poc_human_ai_collab.py             # 既有五阶段验证向导（保留兼容）
├── skills/
│   └── warpage-atoms/
│       ├── SKILL.md                       # warpage-atoms 技能规范与 CLI 契约说明
│       ├── templates/
│       │   ├── default_plan.json          # 单次翘曲标准五槽位 atoms_plan 模板
│       │   └── sample_sip_materials.json  # SIP 基准材料库（Substrate / Die / EMC 温变 E + Secant CTE，Tref=175℃）
│       └── scripts/
│           ├── warpage_pipeline.py        # 单次/裁剪槽位求解主入口（real 桥接模式 & --mock 离线模式）
│           ├── cases_build.py             # 批量 case 配置展开为独立 atoms_plan.json + preflight 强类型检查
│           ├── metrics_atoms.py           # 表面极差、1/4 与全模型 signed_bow、最佳拟合平面 RMS、健康度与配材四态查表
│           ├── slot_bundler.py            # 将 atoms/mech/*.py 原子与 plan 参数编译为 IronPython 单次执行脚本
│           ├── verify_real_ansys.py       # 本地 Ansys 2020 R2 真机端到端验收脚本（建模 + T30/T260 温度切换复验）
│           ├── check_all.py               # 单一零许可自测闸（compileall + 自测发现性断言 + 全模块自测 + 离线 e2e）
│           ├── sync_install.py            # 源 check_all -> 同步至 .agents/skills/warpage-atoms -> MD5 核对 -> 目标 check_all
│           └── atoms/
│               └── mech/
│                   ├── common.py          # Mechanical IronPython 公共序列化、单位、对象查找辅助代码段
│                   ├── import_trace.py    # 环境温度 Tref、分析步、弱弹簧、1/4 对称、可选走线导入、赋材质与四态回读、唯一温度载荷
│                   ├── mesh.py            # 抑制非实体体、网格尺寸/阶次控制、网格生成与节点/单元指纹采集
│                   ├── settings.py        # Mechanical 单位制与求解核数配置
│                   ├── solve.py           # 挂载测量面主探针 AI_DDZ_Surface 与全模型诊断探针 AI_DDZ_All、执行 Solve
│                   └── results.py         # 提取测量面节点点云 (x,y,z,uz)、极值、反力/刚体漂移指标、导出云图截图
└── .agents/
    └── skills/
        └── warpage-atoms/                 # 由 sync_install.py 自动同步生成的工作区生效副本
```

---

## 3. 组件接口与数据流契约

### 3.1 `bridge_server.wbjn` 与 `ansys_client.py` 新增 Action 契约

所有请求继续采用单行 UTF-8（无 BOM）JSON：`{"id": "<hex>", "action": "<name>", "params": {...}}`，响应为 `{"id": "<hex>", "ok": bool, "action": "<name>", "data": {...}}`（失败含 `"error"` 与 `"traceback"`）。

新增 Action 详单：

1. **`open_project`**
   - 入参：`{"wbpj_path": "F:/.../proj.wbpj"}`
   - 行为：校验文件存在后在 WB 主线程调用 `Open(FilePath=wbpj_path)`。
   - 返回：`{"opened": True, "wbpj_path": "...", "systems": [...]}`

2. **`save_project`**
   - 入参：`{"wbpj_path": None | "F:/.../proj.wbpj", "overwrite": True}`
   - 行为：传入 `wbpj_path` 时执行 `Save(FilePath=wbpj_path, Overwrite=overwrite)`，未传时对已保存工程执行原地 `Save(Overwrite=True)`。
   - 返回：`{"saved": True, "wbpj_path": "..."}`（显式包含布尔 `"saved"` 键，与上层恢复检查契约严格一致）

3. **`reset_project`**
   - 入参：`{}`
   - 行为：调用 `Reset()` 清空当前未保存会话，供干净新建测试工程使用。
   - 返回：`{"reset": True}`

4. **`share_ed_chain`**
   - 入参：`{"system_names": ["SYS", "SYS 1", "SYS 2"]}`（长度 ≥ 2）
   - 行为：严格建立 **1 连 1 链式共享**——对 `i = 1..N-1`，令 `system_names[i]` 的 `Engineering Data` 组件共享自 `system_names[i-1]`（`ReplaceWithShare`）。
   - 返回：`{"links": [{"from": "SYS", "to": "SYS 1"}, ...]}`

5. **`create_external_data` & `transfer_external_data_to_setup`**
   - `create_external_data` 入参：`{"display_name": "ED_Trace", "file_path": "F:/.../trace_map.csv"}`，返回 `{"system_name": "SYS 1", "display_text": "ED_Trace"}`。
   - `transfer_external_data_to_setup` 入参：`{"source_system_name": "SYS 1", "target_system_name": "SYS"}`，将 `External Data` 的 `Setup` 连接到目标静力学系统的 `Setup`（或 `Model`）单元格并返回连接回执 `{"linked": True}`。

6. **`ed_upsert_material`**
   - 入参：
     ```json
     {
       "system_name": "SYS",
       "material_name": "EMC_SG8900",
       "density_kg_m3": 1950.0,
       "tref_c": 175.0,
       "temps_c": [25.0, 30.0, 125.0, 175.0, 260.0],
       "youngs_modulus_pa": [2.2e10, 2.15e10, 1.4e10, 2.5e9, 1.2e9],
       "poissons_ratio": [0.30, 0.30, 0.32, 0.35, 0.35],
       "secant_cte_per_c": [1.4e-5, 1.4e-5, 1.8e-5, 3.5e-5, 5.2e-5]
     }
     ```
   - 行为：在目标系统 `Engineering Data` 中幂等创建或更新材料，写入 `Density`、温变 `Isotropic Elasticity`、参考温度 `Zero-Thermal-Strain Reference Temperature = tref_c` 以及温变 `Isotropic Secant Coefficient of Thermal Expansion`（单位 `C^-1`）。写入后立即调用内部快照读取并返回实际生效表。

7. **`ed_get_material_snapshot`**
   - 入参：`{"system_name": "SYS", "material_name": "EMC_SG8900"}`
   - 返回：`{"material_name": "...", "density_kg_m3": ..., "tref_c": 175.0, "elasticity_table": [{"temp_c": ..., "youngs_pa": ..., "poissons_ratio": ...}], "secant_cte_table": [{"temp_c": ..., "cte_per_c": ...}]}`。

8. **`ed_set_cte_point`**
   - 入参：`{"system_name": "SYS", "material_name": "EMC_SG8900", "temp_c": 30.0, "cte_per_c": 1.55e-5}`
   - 行为：先读取当前完整 `secant_cte_table`，仅替换匹配 `abs(t - temp_c) < 1e-6` 的那一列（若该温度点不存在且 `allow_insert=False` 则报错拒写，防误插列改变插值形状），重新写回完整温变表并回读校验 `abs(readback - cte_per_c) <= 1e-12`。
   - 返回：`{"updated": True, "temp_c": 30.0, "old_cte_per_c": 1.4e-5, "new_cte_per_c": 1.55e-5, "verified_readback": True, "secant_cte_table": [...]}`。

9. **`import_geometry_file`**
   - 入参：`{"system_name": "SYS", "geometry_path": "F:/.../staged_pkg.scdoc"}`
   - 行为：设置 `Geometry` 容器文件路径并开启无前缀过滤的 `Named Selection` 导入。

10. **`build_parametric_sip_1q`**
    - 入参（默认值直接对齐公开算例 **A-01：11.0 × 11.5 × 0.68 mm 封装** 的 1/4 象限 `X ∈ [0, 5.5]`, `Y ∈ [0, 5.75]`，原点 `(0, 0)` 为整颗封装中心；同时支持 `die_half_x_mm=0` 退化为双层双金属板以跑 **B-03 Timoshenko 解析解对照**）：
      ```json
      {
        "system_name": "SYS",
        "half_pkg_x_mm": 5.5,
        "half_pkg_y_mm": 5.75,
        "substrate_thk_mm": 0.14,
        "die_half_x_mm": 4.241,
        "die_half_y_mm": 4.247,
        "die_thk_mm": 0.22,
        "total_thk_mm": 0.68,
        "share_topology": true
      }
      ```
    - 行为：前台打开 SpaceClaim V20 构建共节点（Share Topology）多层实体：
      - `Substrate`：`Z ∈ [0, 0.14] mm`，`X ∈ [0, 5.5]`, `Y ∈ [0, 5.75]`；
      - `Die`（当 `die_half_x_mm > 0` 时）：`Z ∈ [0.14, 0.36] mm`，`X ∈ [0, 4.241]`, `Y ∈ [0, 4.247]`；
      - `EMC`：包覆 `Die` 四周及顶盖至总厚 `Z = 0.68 mm` 的单连通塑封体（通过布尔减 `EMC_Envelope - Die_Clone` 生成，零几何干涉）；当 `die_half_x_mm == 0` 时退化为铺满基板上方的均匀第二层（双层板 B-03 模式）；
      - 自动创建 4 个标准命名面：`NS_SymX`（所有体在 `X=0` 上的面）、`NS_SymY`（所有体在 `Y=0` 上的面）、`NS_BottomSurface`（`Z=0` 底面）、`NS_TopSurface`（`Z=total_thk_mm` 顶面）。
    - 返回：实体清单、包围盒尺寸与已创建 `Named Selections` 列表。

11. **`run_mech_slot`**
    - 入参：`{"system_name": "SYS", "slot_name": "import_trace", "script_code": "...", "result_file": "...", "refresh_model": False, "open_interactive": True}`
    - 行为：按需执行 `model_comp.Refresh()`（绝不调 Mechanical 内 `RefreshMaterials()`），确保 Mechanical 打开后通过 `model_container.SendCommand(Language="Python", Command=script_code)` 执行，并读取 `result_file` 返回结构化 JSON。

---

### 3.2 `atoms_plan.json` 与 `warpage_pipeline.py` 数据流

#### 输入契约（`atoms_plan.json` 核心结构）
```json
{
  "schema_version": "1.0",
  "case_id": "sip_1q_T30",
  "system_name": "SYS",
  "mode_hint": "single_or_direct",
  "slots": ["ed_materials", "import_trace", "mesh", "settings", "solve", "results"],
  "geometry": {
    "source": "parametric_sip_1q",
    "scdoc_path": null,
    "quarter_symmetry": true,
    "nominal_half_xy_mm": [5.0, 5.0]
  },
  "materials": {
    "tref_c": 175.0,
    "definitions": [
      {
        "name": "SUB_CORE",
        "density_kg_m3": 1900.0,
        "temps_c": [30.0, 175.0, 260.0],
        "youngs_mpa": [24000.0, 21000.0, 16000.0],
        "poissons_ratio": [0.28, 0.28, 0.30],
        "secant_cte_ppm": [15.0, 15.0, 17.0]
      }
    ],
    "body_map": {
      "Substrate": "SUB_CORE",
      "Die": "SI_DIE",
      "EMC": "EMC_SG8900"
    },
    "trace_material": null
  },
  "boundary_and_load": {
    "tref_c": 175.0,
    "temp_c": 30.0,
    "weak_springs": "On",
    "sym_x_ns": "NS_SymX",
    "sym_y_ns": "NS_SymY"
  },
  "mesh": {
    "element_size_mm": 0.25,
    "element_order": "Quadratic",
    "suppress_non_solid": true
  },
  "solver": {
    "cores": 4,
    "unit_system": "mm",
    "allow_safe_core_fallback": false
  },
  "metrology": {
    "measure_surface": "bottom",
    "surface_ns_map": {
      "bottom": "NS_BottomSurface",
      "top": "NS_TopSurface"
    }
  }
}
```
> 注：生产真实封装推荐 `element_size_mm = 0.04`（40 μm）；内置基准冒烟算例支持可配尺寸（如 `0.25 mm` 约数千至数万节点，数十秒内完成真机快速验证）。`warpage_pipeline.py` 在调用底层通信桥 `ed_upsert_material` / `ed_set_cte_point` 前，统一完成边界单位换算：`youngs_mpa × 1e6 → youngs_modulus_pa (Pa)`，`secant_cte_ppm × 1e-6 → secant_cte_per_c (1/℃)`。

#### 输出产物契约（`<out_dir>/`，不可变单次运行目录）
- `request_plan.json`：执行前冻结的完整规范化计划（含 `ppm/℃` 原始值与底层换算后的 `1/℃` 对照）。
- `slot_receipts/<slot>.json`：每个槽位在 Mechanical/WB 内执行的原始回执与耗时。
- `actual_model_state.json`：配材四态核对详情（`material_audit_verdict` → `material_audit_status`）、实际环境温度 `Tref`、激活的唯一 `ThermalCondition` 列表、网格节点/单元数。若发现非预期漂移，同目录生成 `MODEL_STATE_CHANGED.flag`。
- `surface_nodes.json`：测量面节点采样点云 `{"measure_surface": "bottom", "quarter_symmetry": true, "nodes": [[x_mm, y_mm, z_mm, uz_um], ...]}`。
- `result.json`：
  ```json
  {
    "schema_version": "1.0",
    "case_id": "sip_1q_T30",
    "status": "PASS",
    "source": "real_solve",
    "tref_c": 175.0,
    "temp_c": 30.0,
    "measure_surface": "bottom",
    "uz_max_um": 12.345,
    "uz_min_um": -3.210,
    "uz_range_um": 15.555,
    "signed_bow_um": 15.120,
    "best_fit_plane_rms_um": 1.842,
    "diagnostic_all_bodies": {
      "dd_all_uz_max_um": 12.401,
      "dd_all_uz_min_um": -4.102,
      "dd_all_uz_range_um": 16.503
    },
    "mesh_fingerprint": {
      "nodes": 12450,
      "elements": 2480
    },
    "material_audit": {
      "verdict": "VERIFIED",
      "status": "PASS"
    },
    "health_check": {
      "verdict": "HEALTHY",
      "status": "PASS",
      "thermal_condition_count": 1,
      "reaction_force_z_n": 1.2e-7,
      "warnings": []
    }
  }
  ```

---

## 4. 关键算法与 Fail-Closed 规则细则

### 4.1 结论函数封闭查表（禁止默认放行）
1. **配材核对 `audit_material_status(verdict)`**：
   ```python
   _MAT_STATUS_TABLE = {
       "VERIFIED": "PASS",
       "PARTIAL": "MATERIAL_PARTIAL",
       "UNVERIFIED": "MATERIAL_UNVERIFIED",
       "NOT_READ_BACK": "MATERIAL_UNVERIFIED",
       "MISMATCH": "MATERIAL_MISMATCH",
   }
   def audit_material_status(verdict: str | None) -> str:
       return _MAT_STATUS_TABLE.get(verdict or "") or "MATERIAL_UNVERIFIED"
   ```
2. **求解健康度 `evaluate_solve_health(...)`**：
   - `thermal_condition_count != 1` → `LOAD_STACK_OR_MISSING`（不放行）；
   - `abs(temp_c - tref_c) <= 1e-6` 或 `uz_range_um is None` 或 `uz_range_um < 1e-3` → `ZERO_OR_NOISE_WARPAGE`（不放行）；
   - 测量面无节点或配材 `status != "PASS"` → 顶层 `result.json["status"]` 降级为对应未通过状态（绝不标 `"PASS"`）。

### 4.2 1/4 对称与全模型通用的 `signed_bow` 算法（`metrics_atoms.py`）
- 输入：`nodes: list[tuple[float, float, float, float]]`（`(x_mm, y_mm, z_mm, uz_um)`）、`quarter_symmetry: bool`、`nominal_xy_mm: tuple[float, float] | None`。
- 当 `quarter_symmetry=True` 时（象限覆盖 `[x0, x0+Hx] × [y0, y0+Hy]`，`x0≈0, y0≈0` 为封装对称中心）：
  - 对称中心目标点：`center = (x0, y0)`（邻域半径 `r = 0.04 * min(Hx, Hy)`，无点回退最近点，取中位数）；
  - 真外角目标点（内缩 5% 防边缘倒角/毛刺）：`outer_corner = (x0 + 0.95 * Hx, y0 + 0.95 * Hy)`（同半径 `r` 取邻域中位数）；
  - 因 X/Y 严格对称，四个外角 `uz` 恒等于 `outer_corner`，故 `signed_bow_um = uz(center) - uz(outer_corner)`（正值 = 哭脸/中心凸起 Crying，负值 = 笑脸/四角翘起 Smiling）。
- 当 `quarter_symmetry=False` 时（整颗全尺寸模型 `[x0, x0+Lx] × [y0, y0+Ly]`）：
  - 取 `center = (x0 + 0.5*Lx, y0 + 0.5*Ly)` 与四个 5% 内缩角 `c1..c4` 的邻域中位数，返回 `uz(center) - mean(c1..c4)`。

### 4.3 退出码契约（`warpage_pipeline.py`）
- `0`：求解与全部核对显式 `PASS`；
- `2`：输入契约 / `atoms_plan.json` 校验失败或目标输出目录非空（拒绝覆盖）；
- `3`：物理/模型核对未通过（配材不符、载荷清理失败、零翘曲等）；
- `4`：Ansys 求解器报错（已生成 `fail_diag.json`）；
- `5`：检测到 Ansys 许可被占用（`BLOCKED_LICENSE`，不重试）；
- `6`：无法连接 Workbench 通信桥。

---

## 5. 测试与真机验证方案

### 5.1 离线零许可全套自测（`skills/warpage-atoms/scripts/check_all.py`）
1. **语法编译闸**：`compileall.compile_dir` + `-W error::SyntaxWarning` 覆盖 `skills/warpage-atoms/scripts` 与 `ai_controller`。
2. **发现性断言**：遍历 `scripts/`（含 `atoms/`）全部 `*.py`，每个文件必须要么在 `SELF_TESTS` 注册并执行自测，要么在 `NO_SELF_TEST` 显式登记原因（如纯 IronPython 代码段模块由 `slot_bundler` 做 AST 语法校验），漏登直接报错退出。
3. **核心单测覆盖**：
   - `ppm/℃ ↔ 1/℃` 换算及超物理走廊告警；
   - `signed_bow` 在二次曲面解析点云 $u_z(x,y) = a - b(x^2 + y^2)$ 下：验证 1/4 象限（`quarter_symmetry=True`）与全尺寸四象限（`quarter_symmetry=False`）算出的 `signed_bow` 数值完全一致；
   - 四态配材查表与未知值默认不放行断言；
   - `slot_bundler` 打包出的 5 个槽位脚本全部通过 Python 2/3 兼容语法树解析，且校验 `add_thermal_condition` 不含静默吞错分支；
   - `warpage_pipeline.py --mock` 端到端产出全部契约文件，二次重跑同一 `--out-dir` 触发退出码 `2` 不可变目录保护。
4. **安装同步验证**：运行 `sync_install.py` 将 `skills/warpage-atoms` 同步至 `.agents/skills/warpage-atoms`，校验全部文件 MD5 一致并在目标目录复跑 `check_all.py` 全绿。

### 5.2 本地 Ansys 2020 R2 真机闭环验收（`verify_real_ansys.py`）
1. 通过增强后的 `start_ansys_2020r2_bridge.bat`（或进程拉起 `D:\ProgramData\ANSYS Inc\v202\Framework\bin\Win64\RunWB2.exe -I -R bridge_server.wbjn`）启动 Workbench 2020 R2 通信桥；
2. **物理基准快检（对齐公开清单 B-03 + A-01）**：自动创建静力学系统，调用 `build_parametric_sip_1q` 生成 **A-01 量级**（`5.5 × 5.75 × 0.68 mm` 1/4 象限）`Substrate + Die + EMC` 封装模型并确认 4 个 `Named Selections`；
3. 调用 `ed_upsert_material` 写入对齐 **A-01 表 2** 的温变材料（`Tref = 175 ℃`；`EMC`: `25/260 ℃` 模量 `21183/1483 MPa`, `ν=0.235`, `Secant CTE = 9.0 / 42.0 ppm/℃`；`SI_DIE`: `160000 MPa, ν=0.28, CTE=2.49 ppm/℃`；`SUB_CORE_A`: `32000/17000 MPa, ν=0.19`），再调用 `ed_set_cte_point` 单点直写并用 `ed_get_material_snapshot` 验证其余温度列零漂移；
4. 调用 `warpage_pipeline.py` 跑第一轮 **室温工况（`25 ℃` 或 `30 ℃`）完整五槽位求解**（含网格划分），同时对比 `bottom`、`top` 与 `diagnostic_all_bodies` 三个范围的 UZ 极差（响应公开清单 A-06 测量面对比要求），验证 `result.json` 状态为 `PASS`、`uz_range_um >= 1e-3`、`surface_nodes.json` 非空；
5. 在同一系统上跑第二轮 **高温回流工况（`250 ℃` / `260 ℃`）免重网格裁剪槽位求解**（`--slots import_trace,settings,solve,results`），真机验证：
   - 网格节点数不变（免重网格生效）；
   - Mechanical 模型树中 `ThermalCondition` 数量严格为 `1`（无 `Thermal Condition 2` 叠加）；
   - 低温（`< Tref`）与高温（`> Tref`）两工况的翘曲与 `signed_bow_um` 符合物理热失配方向，量级与公开算例 A-01（`~10–40 µm`）同阶；
6. 保存测试工程 `.wbpj` 到临时验证目录，验证 `save_project` 回执 `{"saved": True}`。
