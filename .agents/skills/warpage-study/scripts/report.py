#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Unified Warpage Study Report Builder (report.py).
Enforces:
- Two temperatures split side-by-side (NO weighted composite score)
- Strict physical table isolation: CALIBRATED vs UNCALIBRATED vs FORCED_BY_USER
- Embedded Q0-Q4 qualification table & standard disclaimer (statement.py)
"""

from __future__ import annotations

import json
import os
import sys
from typing import Any, Dict, List

SCRIPTS_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, SCRIPTS_DIR)

import statement as ST


def _format_file_uri(path_str: str) -> str:
    norm = str(path_str).replace("\\", "/")
    if not norm.startswith("/"):
        return f"file:///{norm}"
    return f"file://{norm}"


def _format_visual_links(vis: Any) -> str:
    if not isinstance(vis, dict):
        return "—"
    parts: List[str] = []
    if vis.get("html_3d"):
        parts.append(f"[warpage_3d.html]({_format_file_uri(vis['html_3d'])})")
    if vis.get("vtu_3d"):
        parts.append(f"[warpage_3d.vtu]({_format_file_uri(vis['vtu_3d'])})")
    pngs = vis.get("png_views") or {}
    for vk in ("iso", "top", "bottom", "side"):
        if pngs.get(vk):
            bname = os.path.basename(str(pngs[vk]))
            parts.append(f"[{bname}]({_format_file_uri(pngs[vk])})")
    return " / ".join(parts) if parts else "—"


def _render_group_table(title: str, rows: List[Dict[str, Any]], temp_c: float) -> List[str]:
    subset = sorted(
        [r for r in rows if abs(float(r["temp_c"]) - float(temp_c)) < 1e-6],
        key=lambda r: float(r["uz_range_um"]),
    )
    if not subset:
        return []
    lines = [
        f"#### {title} — {temp_c:g} ℃（按 UZ 极差升序，不与其他标定状态混排）",
        "",
        "| Leg | uz_range (µm) | signed_bow (µm) | 标定状态 | forced | 3D 交互云图与截图 |",
        "|---|---:|---:|---|---|---|",
    ]
    for r in subset:
        sb = r.get("signed_bow_um")
        sb_str = f"{float(sb):.4f}" if sb is not None else "N/A"
        vlinks = _format_visual_links(r.get("visual_artifacts"))
        lines.append(
            f"| `{r['leg']}` | {float(r['uz_range_um']):.4f} | {sb_str} | `{r.get('calibration_group')}` | `{bool(r.get('forced'))}` | {vlinks} |"
        )
    lines.append("")
    return lines


def build_report_md(summary: Dict[str, Any], source: str = "real_solve") -> str:
    doe_state = str(summary.get("doe_state", "NOT_RUN"))
    temps = summary.get("temps") or {}
    converged_all = bool(temps) and all((v or {}).get("verdict") == "CONVERGED" for v in temps.values())
    q_level = ST.determine_qualification_level(
        source=source,
        converged_all=converged_all,
        verify_ok=(summary.get("overall") == "PASS"),
        doe_state=doe_state,
    )

    lines = [
        "# 封装翘曲仿真分析报告",
        "",
        f"- **总状态**：`{summary.get('overall')}` | **DOE 门禁状态**：`{doe_state}` | **复现资格**：`{q_level}`",
        f"- **残差口径**：`{summary.get('residual_convention', 'sim_um - measured_um')}`",
        f"- **恢复基线校验**：`clean_saved={summary.get('clean_saved')}` (`{summary.get('restore_status')}`)",
        f"- **实测数据来源**：{summary.get('measured_source', '未提供')}",
        "",
        "## 各温度标定摘要（两温度分列、不加权）",
        "",
        "| 温度 (℃) | 调参材料 | 最终 CTE (ppm/℃) | 判定 |",
        "|---:|---|---:|---|",
    ]
    for t_key, info in sorted(temps.items(), key=lambda kv: float(kv[0])):
        lines.append(
            f"| {float(t_key):g} | `{info.get('material')}` | {float(info.get('final_cte_ppm', 0.0)):.4f} | `{info.get('verdict')}` |"
        )
    lines.append("")

    # Physically isolated DOE ranking tables (Review P1 #10)
    doe_rows = list(summary.get("doe_rows") or [])
    if doe_rows:
        unique_temps = sorted({float(r["temp_c"]) for r in doe_rows})
        cal_rows = [r for r in doe_rows if r.get("calibration_group") == "CALIBRATED"]
        forced_rows = [r for r in doe_rows if r.get("calibration_group") == "FORCED_BY_USER"]
        uncal_rows = [r for r in doe_rows if r.get("calibration_group") == "UNCALIBRATED"]

        lines.append("## DOE 对比表（严格按标定状态与温度物理隔离）")
        lines.append("")
        for t_val in unique_temps:
            lines.extend(_render_group_table("CALIBRATED", cal_rows, t_val))
        for t_val in unique_temps:
            lines.extend(_render_group_table("FORCED_BY_USER（未通过门禁强制放行）", forced_rows, t_val))
        for t_val in unique_temps:
            lines.extend(_render_group_table("UNCALIBRATED（未标定）", uncal_rows, t_val))

    lines.append(ST.render_standard_statement_md(q_level))
    return "\n".join(lines)


def _self_test() -> int:
    sample = {
        "overall": "FORCED_COMPLETE",
        "doe_state": "FORCED_BY_USER",
        "clean_saved": True,
        "restore_status": "OK",
        "temps": {"25": {"material": "EMC_A01", "final_cte_ppm": 15.5, "verdict": "ITERATING_SIM_HIGH"}},
        "doe_rows": [
            {"leg": "leg25", "temp_c": 25.0, "uz_range_um": 18.0, "calibration_group": "FORCED_BY_USER", "forced": True},
        ],
    }
    md = build_report_md(sample, source="real_solve")
    assert "FORCED_BY_USER" in md and "Q1" in md
    print("[PASS] report self-test")
    return 0


if __name__ == "__main__":
    if "--self-test" in sys.argv or "self-test" in sys.argv:
        sys.exit(_self_test())
