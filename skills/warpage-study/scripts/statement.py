#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Q0-Q4 Reproduction Qualification Table & Standard Disclaimers (statement.py).
Closes Review P0 #5 (missing Q0-Q4 definitions) and P1 #11 (effective linear-elastic CTE assumptions).
"""

from __future__ import annotations

import sys
from typing import Dict

# Authoritative Q0-Q4 qualification table
Q_QUALIFICATION_TABLE: Dict[str, Dict[str, str]] = {
    "Q0": {
        "name": "Offline / Mock Only",
        "criteria": "Executed with --mock or missing real solver evidence.",
        "allowed_claims": "Workflow, schema, and report template validation only.",
        "prohibited": "Zero engineering or physical warpage claims.",
    },
    "Q1": {
        "name": "Real Solve (Uncalibrated)",
        "criteria": "Real Ansys 2020 R2 solve PASS; materials verified; no physical measurement calibration.",
        "allowed_claims": "Same-material relative DOE ranking only.",
        "prohibited": "Absolute warpage comparison against measured parts.",
    },
    "Q2": {
        "name": "Calibrated Single-Temp / Partial or Forced DOE",
        "criteria": "Calibrated at one temperature point OR forced DOE override (FORCED_BY_USER; 未通过门禁，仅相对比较).",
        "allowed_claims": "Calibrated temperature point trend or relative DOE comparison (forced override must disclose gate bypass).",
        "prohibited": "Cross-temperature or unverified substrate extrapolation.",
    },
    "Q3": {
        "name": "Full Multi-Temp Calibrated & Verified",
        "criteria": "All profile temps CONVERGED within tolerance (L-inf) AND independent verify leg PASS AND valid measured_source.",
        "allowed_claims": "Comparative DOE selection and calibrated absolute prediction for same stackup family.",
        "prohibited": "Unvalidated claims outside tested geometry/CTE corridor.",
    },
    "Q4": {
        "name": "Mesh-Convergence & Hysteresis Qualified",
        "criteria": "Q3 PLUS documented mesh-independence study (<5% delta) AND material viscoelastic/hysteresis correlation.",
        "allowed_claims": "Production sign-off candidate (still requires human engineering_approval).",
        "prohibited": "Automated release without human sign-off.",
    },
}


def determine_qualification_level(
    source: str,
    converged_all: bool,
    verify_ok: bool,
    doe_state: str,
    has_mesh_convergence: bool = False,
) -> str:
    """Fail-closed qualification classifier (never over-promises)."""
    if source != "real_solve":
        return "Q0"
    if doe_state in ("FORCED_BY_USER", "FORCED_BY_USER(VERIFY_FAIL)"):
        return "Q2"
    if converged_all and verify_ok:
        return "Q4" if has_mesh_convergence else "Q3"
    if converged_all:
        return "Q2"
    return "Q1"


def render_standard_statement_md(q_level: str = "Q1") -> str:
    lines = [
        "## 标准声明与适用边界",
        "",
        f"- **当前复现资格等级**：**`{q_level}`** — {Q_QUALIFICATION_TABLE.get(q_level, Q_QUALIFICATION_TABLE['Q0'])['name']}",
        "- **翘曲主口径**：单测量面（`bottom` / `top`）`Directional Deformation Z` 的 `UZ max − min`（`µm`）；全模型极差仅作诊断参考。",
        "- **带符号翘曲**：`signed_bow = 中心 − 四角均值`（1/4 对称模型严格按全尺寸 5% 内缩 = 半模 10% 内缩外角等价计算）。",
        "- **残差统一定义**：**`residual_um = sim_um − measured_um`**（正值 = 仿真偏高，负值 = 仿真偏低）。",
        "- **标定参数物理性质**：本项目按温度独立调参得到的是**线弹性等效 Secant CTE（Effective CTE）**，仅在各载荷步独立从 `Tref` 出发、无塑性/粘弹性/吸湿历史耦合假设下解耦；若 DOE 变体大幅改变基板厚宽或残铜率，需注意外推风险。",
        "- **网格与审批声明**：客户口径固定 `40 µm` 网格（节点数相近仅为必要条件，不等同于薄层厚向收敛）；**算法 `PASS` ≠ 人工 `engineering_approval` 批准**。",
        "",
        "### Q0–Q4 复现资格分级表",
        "",
        "| 等级 | 名称 | 准入条件 | 允许结论边界 |",
        "|---|---|---|---|",
    ]
    for qk in ("Q0", "Q1", "Q2", "Q3", "Q4"):
        info = Q_QUALIFICATION_TABLE[qk]
        lines.append(f"| `{qk}` | {info['name']} | {info['criteria']} | {info['allowed_claims']} |")
    return "\n".join(lines) + "\n"


def _self_test() -> int:
    assert determine_qualification_level("mock", True, True, "FINAL") == "Q0"
    assert determine_qualification_level("real_solve", True, True, "FINAL") == "Q3"
    assert determine_qualification_level("real_solve", True, False, "FORCED_BY_USER(VERIFY_FAIL)") == "Q2"
    assert determine_qualification_level("real_solve", False, False, "FORCED_BY_USER") == "Q2"
    assert "Q0" in render_standard_statement_md("Q1") and "Q4" in render_standard_statement_md("Q1")
    print("[PASS] statement self-test")
    return 0


if __name__ == "__main__":
    if "--self-test" in sys.argv or "self-test" in sys.argv:
        sys.exit(_self_test())
