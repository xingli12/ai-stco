# 子项目 3 设计规格说明：`skills/warpage-study` 项目编排、直写标定引擎与报告层

- **日期**：2026-12-29
- **状态**：已批准并实施（Subproject 3 of 4）
- **依赖**：复用 `skills/warpage-atoms`（单次求解/指标/单位）与 `skills/warpage-tune`（`interrupts.jsonl` 台账与 `MATH_WRITE_OPS`）。

---

## 1. 目标与审查问题全量闭环

构建生产级项目编排层 **`skills/warpage-study`**，把封装翘曲工作组织为三段可选、任意入口的项目流程（`① ECAD` / `② 材料标定` / `③ DOE 批量`），并将审查收敛清单中所有项目编排/状态机/报告级问题一次性从设计上清零：

- **P0 #1**：全链路对外统一 `ppm/℃`（`contract.py` + `calib_direct.py` + `report.py`）；
- **P0 #3B**：`RoundInvalidated` 重跑根据 `interrupt_ledger.summarize_invalidation_scopes` 清理 `_prepped_legs`（含 `"mesh"` 或 `"prep"` 作用域时必清）；
- **P0 #4**：全项目统一残差定义 **`residual_um = sim_um - measured_um`**（正值=仿真偏高、负值=仿真偏低）；
- **P0 #5**：在 `statement.py`、`report.py` 与 `SKILL.md` 完整定义 **Q0~Q4 复现资格分级表**；
- **P1 #6**：`calib_direct.py` 强制接入统一预算门（`max_solves` 扣减，超限 `BUDGET_EXHAUSTED`）与许可门（`BLOCKED_LICENSE` 不扣预算、不重试）；
- **P1 #7**：`resume` 缓存键绑定参数指纹 `sha256(leg, temp_c, round, material, cte_ppm, tref_c)[:10]`；
- **P1 #10（分组隔离）**：`FORCED_BY_USER`、`FORCED_BY_USER(VERIFY_FAIL)`、`UNCALIBRATED` 与 `CALIBRATED` 在 `report.py` 排序表中物理隔离禁混排；
- **P1 #12（基线全量核对）**：`verify_baseline()` 核对 `Tref`、`E(T)`、`ν(T)` 与 `Secant CTE(T)` 全部快照字段；
- **RESTORE 阻断**：`clean_saved = bool(restore_ok and save_ok and verify_ok)`；回对不符时显式记 `RESTORE_MISMATCH`；
- **`verify_lock` 全文件哈希复核**：不仅核对 `profile.json`/`cases.json`，同时逐文件复核 `lock.inputs` 中所有输入文件 SHA-256；
- **反循环论证**：`measured_source` 含 `sim`/`mock`/`result.json`/`rst`/`copy` 等字样时拒载或标 `UNCALIBRATED_EVIDENCE_MISSING`；
- **P2 #14**：`RoundInvalidated` 达重试上限记录显式状态 `ABORTED_TOO_MANY_INTERRUPTS`（不抛裸异常、不混用 `INFEASIBLE`）。

---

## 2. 模块结构

```text
skills/warpage-study/
├── SKILL.md
└── scripts/
    ├── contract.py             # 强类型校验、反循环论证 evidence_check、ppm/C 校验、参数指纹
    ├── guard.py                # 只读进程检查同工程双开（绝不 taskkill）
    ├── orchestrator.py         # init / lock / verify_lock / budget / plan 状态机
    ├── calib_direct.py         # 直写标定引擎（CAL -> VERIFY -> DOE门禁 -> RESTORE；iteration_plan.csv；pause_gate；RoundInvalidated）
    ├── statement.py            # Q0~Q4 复现资格判定表 + 固定声明段落（含线弹性等效 CTE 与两温度分列说明）
    ├── report.py               # 统一报告生成器（CALIBRATED / UNCALIBRATED / FORCED_BY_USER 物理隔离、两温度分列不加权）
    ├── test_warpage_study.py   # 全覆盖单元测试（契约、指纹锁、预算/许可门、残差统一符号、RoundInvalidated 清 _prepped_legs、RESTORE_MISMATCH、Q0~Q4 分级、报告隔离）
    ├── check_all.py            # 单一自测闸（compileall + 发现性断言 + 全模块单测 + 离线 e2e）
    └── sync_install.py         # 先测 -> 复制到 .agents/skills/warpage-study -> MD5 核对 -> 目标复测
```
