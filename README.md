# Ansys 2020 R2 封装翘曲仿真自动化与 AI Skill 体系 (`ai-stco`)

面向 **Ansys 2020 R2（Workbench + Engineering Data + SpaceClaim + Mechanical）** 的非阻塞人机共建通信桥与分层封装翘曲（SIP Warpage）AI Agent Skill 体系。

> 底层通信桥（早期悬臂梁 PoC 原理）见 **[docs/ARCHITECTURE_AND_GUIDE.md](docs/ARCHITECTURE_AND_GUIDE.md)**；当前翘曲仿真重构与架构演进记录见 **[docs/rebuild/REBUILD_OPTIMIZATION_REPORT_2026-12-29.md](docs/rebuild/REBUILD_OPTIMIZATION_REPORT_2026-12-29.md)** 与 **[kb/](kb/README.md)**。

## 分层 Skill 架构（源在 `skills/`，经 `sync_install.py` 校验同步至 `.agents/skills/`）

| 层级 | Skill 目录 | 职责 | 状态 |
|---|---|---|---|
| **通信桥与 SDK** | `ansys_bridge/` + `ai_controller/` | 非阻塞 TCP JSON 桥（`:18080`）、温变 `E(T)/ν(T)/Secant CTE(T)` 精确读写与回对、1 连 1 链式 ED 共享、SpaceClaim V20 A-01 1/4 封装建模、Mechanical 槽位执行器 | 已真机验证 |
| **ECAD 前置转换** | [`skills/sip-to-anf/`](skills/sip-to-anf/SKILL.md) | 只读 `.sip → .anf` 导出，显式 `ecad_python` 解释器解析（拒盲调 `sys.executable`） | 离线 `check_all` 绿灯（真实 `.sip/.anf` 待主线复测） |
| **单次翘曲原子层** | [`skills/warpage-atoms/`](skills/warpage-atoms/SKILL.md) | 6 槽位幂等求解（支持免重网格裁剪）、`ppm/℃` 统一外口、单测量面主口径、1/4 对称 `signed_bow`、四态配材核对、唯一 `ThermalCondition` | 已真机验证（25℃/250℃） |
| **运行时调参层** | [`skills/warpage-tune/`](skills/warpage-tune/SKILL.md) | 活桥原子调参 CLI 与单调 `seq` 的 `interrupts.jsonl` 台账；`set_cores` 与数学写严格分离，附精确 `invalidation_scope` | `check_all` 绿灯 |
| **项目编排层** | [`skills/warpage-study/`](skills/warpage-study/SKILL.md) | 输入全文件 SHA-256 `lock` 锁、`guard.py` 只读防双开、直写标定引擎（`CAL → merge → VERIFY → 门禁 DOE → RESTORE`）、统一残差 `sim - meas`、预算/许可门、Q0–Q4 复现资格与分组隔离报告 | `check_all` 绿灯 |

## 快速开始

1. **启动 Workbench 2020 R2 通信桥**（自动探测 `AWP_ROOT202` / `D:\ProgramData\ANSYS Inc\v202`）：
   ```bat
   start_ansys_2020r2_bridge.bat
   ```
2. **零许可离线全量自测与同步**：
   ```powershell
   python -X utf8 ai_controller/test_ansys_client.py
   python -X utf8 skills/warpage-atoms/scripts/sync_install.py
   python -X utf8 skills/warpage-tune/scripts/sync_install.py
   python -X utf8 skills/warpage-study/scripts/sync_install.py
   python -X utf8 skills/sip-to-anf/scripts/sync_install.py
   ```
3. **本机 Ansys 2020 R2 真机端到端验收**（A-01 1/4 封装建模 + `25 ℃` 全流程 + `250 ℃` 免重网格切换 + 链式 ED + `.wbpj` 保存）：
   ```powershell
   python -X utf8 -u skills/warpage-atoms/scripts/verify_real_ansys.py --port 18085
   ```
