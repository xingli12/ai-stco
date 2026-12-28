# 子项目 2 设计规格说明：`skills/warpage-tune` 运行时挂靠调参与中断台账层

- **日期**：2026-12-29
- **状态**：已批准并实施（Subproject 2 of 4）
- **依赖**：复用子项目 1 已真机验证的 `ai_controller.ansys_client.Ansys2020BridgeClient` 与 `skills/warpage-atoms/scripts/metrics_atoms.py` 单位换算函数。

---

## 1. 目标与审查问题闭环

为人工工程师与 AI Agent 提供一套**在 Workbench 活桥运行或检查点挂起期间安全介入**的原子调参 CLI 与 `interrupts.jsonl` 中断台账协议，并为子项目 3（`warpage-study`）提供标准化的中断消费契约。

| 审查编号 | 原问题 | 本子项目落地设计 |
|---|---|---|
| **P0 #1** | 对外 `ppm/℃` 与 `1/℃` 混用 | `set-cte` 对外一律接收 `--cte-ppm`，拒绝原始 `1/℃` 量级（`0 < \|val\| < 0.01`）；仅在调 `ed_set_cte_point` 时换算 `× 1e-6 → 1/℃` |
| **P0 #3B** | `RoundInvalidated` 重跑不知道改了哪一维，漏清 `_prepped_legs` | 每条数学写台账强制带 `invalidation_scope`（`"cte"` / `"mesh"` / `"prep"` / `"post"`），供 `warpage-study` 精确决定是否清 `_prepped_legs` |
| **P1 #9** | `set_cores` 误列入数学写清单导致三方规则冲突 | **`MATH_WRITE_OPS` 显式剔除 `set_cores`**：仅包含 `{set_cte, set_env_temp, set_mesh_size, regen_mesh, set_dd_scope, set_body_material}`；`set_cores` 归入非数学写（不作废当前轮） |
| **P2 #15** | `pause` 交互预期不清 | `pause` 命令明确提示「在下一检查点生效，非立即强停」；写入统一的 `<run_dir>/pause_request` JSON 文件 |

---

## 2. 模块结构

```text
skills/warpage-tune/
├── SKILL.md
└── scripts/
    ├── interrupt_ledger.py     # interrupts.jsonl 单调 seq 写入、游标读取、MATH_WRITE_OPS 与 invalidation_scope 分类
    ├── warpage_tune.py         # CLI 主入口（inspect / get-material / set-cte / set-cores / set-env-temp / set-mesh-size / save / pause / resume / history）
    ├── test_warpage_tune.py    # 单元测试（mock bridge + 台账并发/游标/作用域/单位/暂停协议）
    ├── check_all.py            # 编译闸 + 发现性断言 + 全量单测
    └── sync_install.py         # 先测 -> 复制到 .agents/skills/warpage-tune -> MD5 核对 -> 目标复测
```

---

## 3. `interrupts.jsonl` 台账契约

每行一条 UTF-8 JSON：
```json
{
  "seq": 1,
  "timestamp_utc": "2026-12-28T16:31:00+00:00",
  "op": "set_cte",
  "is_math_write": true,
  "invalidation_scope": "cte",
  "target": {
    "system_name": "SYS",
    "material": "EMC_A01",
    "temp_c": 25.0,
    "leg": null
  },
  "value": {
    "cte_ppm": 14.0,
    "cte_per_c": 1.4e-05
  },
  "applied_to_bridge": true,
  "source": "cli"
}
```
- 消费端（子项目 3 `warpage-study`）调用 `read_interrupts_since(run_dir, cursor_seq)` 严格只前进游标，不漏不重；
- `invalidation_scope` 映射表：
  - `set_cte` → `"cte"`
  - `set_env_temp` → `"cte"`
  - `set_mesh_size` / `regen_mesh` → `"mesh"`
  - `set_body_material` → `"prep"`
  - `set_dd_scope` → `"post"`
  - 其余（`set_cores`, `save`, `inspect`, `get_material`, `pause`, `resume`）→ `None`（`is_math_write=False`）
