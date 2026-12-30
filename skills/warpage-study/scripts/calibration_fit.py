#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Secondary Calibration & Sensitivity Curve Fitting (calibration_fit.py).
Provides zero-dependency linear (2+ points) and quadratic (3+ points) response fitting
for warpage-study calibration rounds, plus human-readable diagnosis_card text generation.

Unified residual convention (Review P0 #4):
    residual_um = sim_um - measured_um
"""

from __future__ import annotations

import math
import sys
from typing import Any, Dict, List, Optional, Sequence, Tuple


def _solve_linear_system(a: List[List[float]], b: List[float]) -> Optional[List[float]]:
    """Gaussian elimination with partial pivoting for small (2x2 or 3x3) dense systems."""
    n = len(b)
    mat = [list(a[i]) + [b[i]] for i in range(n)]
    for col in range(n):
        piv = max(range(col, n), key=lambda r: abs(mat[r][col]))
        if abs(mat[piv][col]) < 1e-15:
            return None
        mat[col], mat[piv] = mat[piv], mat[col]
        div = mat[col][col]
        for j in range(col, n + 1):
            mat[col][j] /= div
        for r in range(n):
            if r != col:
                fac = mat[r][col]
                for j in range(col, n + 1):
                    mat[r][j] -= fac * mat[col][j]
    return [mat[i][n] for i in range(n)]


def fit_linear_sensitivity(points: Sequence[Tuple[float, float]]) -> Optional[Dict[str, float]]:
    """Fit uz_um = slope * cte_ppm + intercept. Returns dict with slope, intercept, r2."""
    if len(points) < 2:
        return None
    xs = [float(p[0]) for p in points]
    ys = [float(p[1]) for p in points]
    n = float(len(points))
    mx = sum(xs) / n
    my = sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    if sxx < 1e-15:
        return None
    sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    slope = sxy / sxx
    intercept = my - slope * mx
    ss_tot = sum((y - my) ** 2 for y in ys)
    ss_res = sum((y - (slope * x + intercept)) ** 2 for x, y in zip(xs, ys))
    r2 = 1.0 - (ss_res / ss_tot) if ss_tot > 1e-15 else 1.0
    return {"slope_um_per_ppm": slope, "intercept_um": intercept, "r2": r2}


def fit_quadratic_response(points: Sequence[Tuple[float, float]]) -> Optional[Dict[str, float]]:
    """Fit uz_um = a * cte_ppm^2 + b * cte_ppm + c using 3+ distinct calibration rounds."""
    if len(points) < 3:
        return None
    xs = [float(p[0]) for p in points]
    ys = [float(p[1]) for p in points]
    if len({round(x, 6) for x in xs}) < 3:
        return None

    s0 = float(len(xs))
    s1 = sum(xs)
    s2 = sum(x * x for x in xs)
    s3 = sum(x ** 3 for x in xs)
    s4 = sum(x ** 4 for x in xs)
    t0 = sum(ys)
    t1 = sum(x * y for x, y in zip(xs, ys))
    t2 = sum((x * x) * y for x, y in zip(xs, ys))

    coeffs = _solve_linear_system(
        [
            [s4, s3, s2],
            [s3, s2, s1],
            [s2, s1, s0],
        ],
        [t2, t1, t0],
    )
    if coeffs is None:
        return None
    a, b, c = coeffs
    my = t0 / s0
    ss_tot = sum((y - my) ** 2 for y in ys)
    ss_res = sum((y - (a * x * x + b * x + c)) ** 2 for x, y in zip(xs, ys))
    r2 = 1.0 - (ss_res / ss_tot) if ss_tot > 1e-15 else 1.0
    return {"a": a, "b": b, "c": c, "r2": r2}


def diagnose_and_suggest_next_cte(
    points: Sequence[Tuple[float, float]],
    measured_um: float,
    tol_um: float = 1.0,
    cte_bounds_ppm: Tuple[float, float] = (-200.0, 200.0),
) -> Dict[str, Any]:
    """
    Analyze historical (cte_ppm, sim_uz_range_um) rounds against measured_um and return:
    - status: 'PASS' | 'HOLD' | 'FEASIBLE' | 'MARGINAL' | 'MODEL_REVIEW' | 'INFEASIBLE'
    - suggested_cte_ppm: recommended CTE for secondary calibration round (never auto-approved)
    - fit_model: 'linear' | 'quadratic' | 'none'
    - feasible_interval_ppm: [low, high] or None
    """
    if not points:
        return {"status": "HOLD", "fit_model": "none", "suggested_cte_ppm": None, "feasible_interval_ppm": None, "note": "No points."}

    last_cte, last_sim = float(points[-1][0]), float(points[-1][1])
    last_res = round(last_sim - float(measured_um), 4)
    if abs(last_res) <= tol_um:
        return {
            "status": "PASS",
            "fit_model": "none",
            "last_residual_um": last_res,
            "suggested_cte_ppm": last_cte,
            "feasible_interval_ppm": None,
            "note": "Within tolerance (script suggests; human engineering_approval still required).",
        }

    lin = fit_linear_sensitivity(points)
    if lin is None:
        return {
            "status": "HOLD",
            "fit_model": "none",
            "last_residual_um": last_res,
            "suggested_cte_ppm": round(last_cte + (-1.0 if last_res > 0 else 1.0), 4),
            "feasible_interval_ppm": None,
            "note": "Single round only; run a +/-1 ppm probe step to estimate sensitivity.",
        }

    # Prefer quadratic secondary fit when >= 3 distinct points and well-conditioned
    quad = fit_quadratic_response(points)
    suggested: Optional[float] = None
    fit_model = "linear"
    r2 = lin["r2"]

    if quad is not None and abs(quad["a"]) > 1e-9:
        a, b, c = quad["a"], quad["b"], quad["c"] - float(measured_um)
        disc = b * b - 4.0 * a * c
        if disc >= 0.0:
            sq = math.sqrt(disc)
            r_cand = [(-b + sq) / (2.0 * a), (-b - sq) / (2.0 * a)]
            # Choose root closest to last tested CTE
            suggested = min(r_cand, key=lambda x: abs(x - last_cte))
            fit_model = "quadratic"
            r2 = quad["r2"]

    slope = lin["slope_um_per_ppm"]
    feasible_interval: Optional[List[float]] = None
    if abs(slope) < 1e-4 or abs(slope) > 500.0:
        return {
            "status": "MODEL_REVIEW",
            "fit_model": "linear",
            "slope_um_per_ppm": round(slope, 6),
            "last_residual_um": last_res,
            "suggested_cte_ppm": None,
            "feasible_interval_ppm": None,
            "note": f"Degenerate/extreme sensitivity slope={slope:.6g} um/ppm (guard triggered; review model/refresh).",
        }

    c_lo = (float(measured_um) - tol_um - lin["intercept_um"]) / slope
    c_hi = (float(measured_um) + tol_um - lin["intercept_um"]) / slope
    feasible_interval = [round(min(c_lo, c_hi), 4), round(max(c_lo, c_hi), 4)]
    if suggested is None:
        suggested = (float(measured_um) - lin["intercept_um"]) / slope

    # Extrapolation stability guard (P2): |delta| <= 3 * explored_span (min span 2.0 ppm)
    xs_all = [float(p[0]) for p in points]
    explored_span = max(max(xs_all) - min(xs_all), 2.0)
    max_step = 3.0 * explored_span
    extrapolation_clamped = False
    delta_from_last = suggested - last_cte
    if abs(delta_from_last) > max_step:
        suggested = last_cte + (max_step if delta_from_last > 0 else -max_step)
        extrapolation_clamped = True

    lo_b, hi_b = float(cte_bounds_ppm[0]), float(cte_bounds_ppm[1])
    if suggested < lo_b or suggested > hi_b:
        status = "MODEL_REVIEW"
    elif extrapolation_clamped:
        status = "HOLD"
    elif feasible_interval is not None and (feasible_interval[1] - feasible_interval[0]) < 0.02 * max(abs(suggested), 1.0):
        status = "MARGINAL"
    else:
        status = "FEASIBLE"

    return {
        "status": status,
        "fit_model": fit_model,
        "r2": round(r2, 6),
        "slope_um_per_ppm": round(slope, 6),
        "last_residual_um": last_res,
        "suggested_cte_ppm": round(suggested, 4),
        "feasible_interval_ppm": feasible_interval,
        "extrapolation_clamped": extrapolation_clamped,
        "note": f"Suggested next CTE via {fit_model} fit ({'clamped to 3x span' if extrapolation_clamped else 'human decides adoption'}).",
    }


def render_diagnosis_card(diag: Dict[str, Any], temp_c: float, tol_um: float = 1.0) -> str:
    lines = [
        f"【二次标定诊断卡 | T={temp_c:g}℃】状态：{diag.get('status')}",
        f"末轮残差（sim - meas）：{diag.get('last_residual_um', 'N/A')} μm（容差 ±{tol_um} μm）",
        f"拟合模型：{diag.get('fit_model')} (R²={diag.get('r2', 'N/A')}) | 线性灵敏度：{diag.get('slope_um_per_ppm', 'N/A')} μm/(ppm/℃)",
        f"可行区间：{diag.get('feasible_interval_ppm')} ppm/℃",
        f"→ 建议下一轮 CTE：{diag.get('suggested_cte_ppm')} ppm/℃（脚本仅给建议，不自动批准）",
    ]
    return "\n".join(lines) + "\n"


def _self_test() -> int:
    # Linear check using our real A-01 25C Ansys 2020 R2 data points!
    d25 = diagnose_and_suggest_next_cte([(15.5, 62.3492), (9.0, 2.8709)], measured_um=26.4, tol_um=1.0)
    assert d25["status"] in ("FEASIBLE", "MARGINAL")
    assert 11.4 < d25["suggested_cte_ppm"] < 11.7, f"Unexpected 25C suggestion: {d25}"

    # Quadratic secondary fit check: exact parabola uz = 0.2 * cte^2 + 1.0 * cte + 5.0 -> at cte=10, uz=35
    qpts = [(5.0, 15.0), (8.0, 25.8), (12.0, 45.8)]
    dq = diagnose_and_suggest_next_cte(qpts, measured_um=35.0, tol_um=1.0)
    assert dq["fit_model"] == "quadratic"
    assert abs(dq["suggested_cte_ppm"] - 10.0) < 0.05, f"Unexpected quadratic suggestion: {dq}"
    assert "二次标定诊断卡" in render_diagnosis_card(dq, 25.0)
    print("[PASS] calibration_fit self-test")
    return 0


if __name__ == "__main__":
    if "--self-test" in sys.argv or "self-test" in sys.argv:
        sys.exit(_self_test())
