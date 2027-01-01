#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Core Warpage Metrics, Unit Conversions, and Fail-Closed Verdict Lookup Tables.
Implements Review fixes:
- P0 #1 : Single external CTE unit contract (ppm/C), boundary conversion to 1/C, physical corridor warnings.
- P0 #3 : 1/4-symmetry aware signed_bow (center minus single true outer corner, equivalent to 4-quadrant mirror).
- P1 #8 : Weak-spring parasitic reaction / rigid-body drift health check.
- P2 #13: Zero/noise warpage guard (|temp - tref| > 1e-6 and uz_range_um >= 1e-3 um).
- Fail-closed lookup tables (_STATUS.get(verdict) or unsafe_default).
"""

from __future__ import annotations

import math
import sys
from typing import Any, Dict, List, Optional, Sequence, Tuple

CTE_PHYSICAL_MIN_PPM = -200.0
CTE_PHYSICAL_MAX_PPM = 200.0
ACCIDENTAL_PER_C_THRESHOLD = 1e-2  # Non-zero |val| < 0.01 passed as ppm/C is almost certainly raw 1/C (e.g. 1.4e-5)

# Fail-closed status lookup tables (unknown / None / future enum -> never PASS)
_MATERIAL_AUDIT_STATUS: Dict[str, str] = {
    "VERIFIED": "PASS",
    "PARTIAL": "MATERIAL_PARTIAL",
    "UNVERIFIED": "MATERIAL_UNVERIFIED",
    "NOT_READ_BACK": "MATERIAL_UNVERIFIED",
    "MISMATCH": "MATERIAL_MISMATCH",
}

_HEALTH_VERDICT_STATUS: Dict[str, str] = {
    "HEALTHY": "PASS",
    "HEALTHY_WITH_WARNINGS": "PASS_WITH_WARNINGS",
    "ZERO_DELTA_T": "INVALID_ZERO_DELTA_T",
    "ZERO_OR_NOISE_WARPAGE": "INVALID_ZERO_WARPAGE",
    "LOAD_STACK_OR_MISSING": "INVALID_THERMAL_LOAD_COUNT",
    "EMPTY_SURFACE_NODES": "INVALID_EMPTY_SURFACE",
}


def validate_cte_ppm_input(cte_ppm: float) -> Optional[str]:
    """
    Validate that an external CTE value is expressed in ppm/C (NOT raw 1/C like 1.4e-5).
    Returns an optional warning code ('NEGATIVE_CTE_MATERIAL' or 'OUT_OF_PHYSICAL_RANGE') or None.
    """
    val = float(cte_ppm)
    if 0.0 < abs(val) < ACCIDENTAL_PER_C_THRESHOLD:
        raise ValueError(
            f"CTE input {val} looks like raw 1/C instead of ppm/C. "
            f"External contract requires ppm/C (e.g., 14.0 instead of 1.4e-5)."
        )
    if val < CTE_PHYSICAL_MIN_PPM or val > CTE_PHYSICAL_MAX_PPM:
        return "OUT_OF_PHYSICAL_RANGE"
    if val < 0.0:
        return "NEGATIVE_CTE_MATERIAL"
    return None


def ppm_to_per_c(cte_ppm: float) -> Tuple[float, Optional[str]]:
    """Boundary conversion from external ppm/C to Ansys Engineering Data 1/C."""
    warn = validate_cte_ppm_input(cte_ppm)
    return float(cte_ppm) * 1e-6, warn


def per_c_to_ppm(cte_per_c: float) -> float:
    """Convert Ansys Engineering Data 1/C back to external ppm/C."""
    return float(cte_per_c) * 1e6


def audit_material_status(verdict: Optional[str]) -> str:
    """Fail-closed lookup mapping material readback verdict to case status."""
    key = str(verdict) if verdict is not None else ""
    return _MATERIAL_AUDIT_STATUS.get(key) or "MATERIAL_UNVERIFIED"


def _median(values: Sequence[float]) -> float:
    arr = sorted(float(v) for v in values)
    n = len(arr)
    mid = n // 2
    if n % 2 == 1:
        return arr[mid]
    return 0.5 * (arr[mid - 1] + arr[mid])


def _neighborhood_median_uz(
    nodes: Sequence[Sequence[float]],
    tx: float,
    ty: float,
    radius: float,
) -> float:
    near = [float(pt[3]) for pt in nodes if math.hypot(float(pt[0]) - tx, float(pt[1]) - ty) <= radius]
    if not near:
        nearest = min(nodes, key=lambda pt: math.hypot(float(pt[0]) - tx, float(pt[1]) - ty))
        return float(nearest[3])
    return _median(near)


def best_fit_plane_rms_um(nodes: Sequence[Sequence[float]]) -> Tuple[float, float]:
    """
    Fit least-squares plane uz_hat = a*x + b*y + c over surface nodes [(x_mm, y_mm, z_mm, uz_um)].
    Returns (plane_detrended_range_um, residual_rms_um).
    """
    n = len(nodes)
    if n < 3:
        return 0.0, 0.0

    sx = sy = sz = sxx = syy = sxy = sxz = syz = 0.0
    for pt in nodes:
        x, y, uz = float(pt[0]), float(pt[1]), float(pt[3])
        sx += x
        sy += y
        sz += uz
        sxx += x * x
        syy += y * y
        sxy += x * y
        sxz += x * uz
        syz += y * uz

    # Solve 3x3 normal equations via Cramer's rule / Gaussian elimination with fallback to horizontal plane
    mat = [
        [sxx, sxy, sx, sxz],
        [sxy, syy, sy, syz],
        [sx, sy, float(n), sz],
    ]
    for col in range(3):
        piv = max(range(col, 3), key=lambda r: abs(mat[r][col]))
        if abs(mat[piv][col]) < 1e-15:
            mean_uz = sz / float(n)
            res = [float(pt[3]) - mean_uz for pt in nodes]
            rms = math.sqrt(sum(r * r for r in res) / float(n))
            return max(res) - min(res), rms
        mat[col], mat[piv] = mat[piv], mat[col]
        div = mat[col][col]
        for j in range(col, 4):
            mat[col][j] /= div
        for r in range(3):
            if r != col:
                factor = mat[r][col]
                for j in range(col, 4):
                    mat[r][j] -= factor * mat[col][j]

    a, b, c = mat[0][3], mat[1][3], mat[2][3]
    residuals = [float(pt[3]) - (a * float(pt[0]) + b * float(pt[1]) + c) for pt in nodes]
    rms = math.sqrt(sum(r * r for r in residuals) / float(n))
    return max(residuals) - min(residuals), rms


def fit_warpage_surface(nodes: Sequence[Sequence[float]]) -> Dict[str, Any]:
    """
    Pure-stdlib bivariate quadratic least-squares fit on surface point cloud [(x, y, z, uz_um)]:
        uz(x, y) = A*x^2 + B*y^2 + C*x*y + D*x + E*y + F
    Solves the 6x6 normal equations with partial-pivoting Gaussian elimination.
    Returns coeffs {A..F}, r2, rms_um, and curvature_sign ('smile'/'cry'/'saddle'/'flat').
    """
    pts = [(float(p[0]), float(p[1]), float(p[3])) for p in (nodes or [])]
    n = len(pts)
    if n < 6:
        raise ValueError(f"fit_warpage_surface requires at least 6 points, got {n}.")

    ata = [[0.0] * 6 for _ in range(6)]
    atb = [0.0] * 6
    for x, y, u in pts:
        row = (x * x, y * y, x * y, x, y, 1.0)
        for i in range(6):
            ri = row[i]
            atb[i] += ri * u
            for j in range(6):
                ata[i][j] += ri * row[j]

    # Gaussian elimination with partial pivoting
    aug = [ata[i][:] + [atb[i]] for i in range(6)]
    for col in range(6):
        piv = max(range(col, 6), key=lambda r: abs(aug[r][col]))
        if abs(aug[piv][col]) < 1e-18:
            raise ValueError("Singular normal matrix in fit_warpage_surface (degenerate point geometry).")
        if piv != col:
            aug[col], aug[piv] = aug[piv], aug[col]
        div = aug[col][col]
        for j in range(col, 7):
            aug[col][j] /= div
        for r in range(6):
            if r != col and aug[r][col] != 0.0:
                factor = aug[r][col]
                for j in range(col, 7):
                    aug[r][j] -= factor * aug[col][j]

    a, b, c, d, e, f0 = [aug[i][6] for i in range(6)]
    u_mean = sum(u for _, _, u in pts) / float(n)
    ss_res = 0.0
    ss_tot = 0.0
    for x, y, u in pts:
        pred = a * x * x + b * y * y + c * x * y + d * x + e * y + f0
        err = u - pred
        ss_res += err * err
        ss_tot += (u - u_mean) ** 2

    rms_um = math.sqrt(ss_res / float(n))
    r2 = 1.0 - (ss_res / ss_tot) if ss_tot > 1e-18 else 1.0
    if abs(a) < 1e-9 and abs(b) < 1e-9:
        curv_sign = "flat"
    elif a > 0.0 and b > 0.0:
        curv_sign = "smile"
    elif a < 0.0 and b < 0.0:
        curv_sign = "cry"
    else:
        curv_sign = "saddle"

    return {
        "n_points": n,
        "coeffs": {"A": a, "B": b, "C": c, "D": d, "E": e, "F": f0},
        "r2": round(r2, 6),
        "rms_um": round(rms_um, 6),
        "curvature_sign": curv_sign,
    }


def select_largest_coplanar_face(
    faces: Sequence[Dict[str, Any]],
    measure_surface: str = "bottom",
) -> Dict[str, Any]:
    """
    Pure-Python reference implementation of single-measurement-surface selection:
    Given faces=[{'id': ..., 'z_min': ..., 'z_max': ..., 'area_mm2': ..., 'nodes': [...]}],
    finds coplanar faces at global min-Z (bottom) or max-Z (top) and picks ONLY the
    single largest-area face (e.g. ~44 mm^2 inner window, excluding ~4.8 mm^2 outer rim).
    """
    if not faces:
        raise ValueError("Cannot select measurement face from empty face list.")
    z_mins = [float(f["z_min"]) for f in faces]
    z_maxs = [float(f["z_max"]) for f in faces]
    gz_min, gz_max = min(z_mins), max(z_maxs)
    span_z = max(abs(gz_max - gz_min), 1e-9)
    tol = 1e-3 * span_z
    target_z = gz_max if str(measure_surface).lower() == "top" else gz_min
    coplanar = [
        f for f in faces
        if abs(float(f["z_min"]) - target_z) <= tol and abs(float(f["z_max"]) - target_z) <= tol
    ]
    if not coplanar:
        raise ValueError(f"No coplanar faces found for measure_surface={measure_surface}.")
    best = max(coplanar, key=lambda f: float(f.get("area_mm2", 0.0)))
    return {
        "selected_face_id": best["id"],
        "selected_face_area_mm2": float(best.get("area_mm2", 0.0)),
        "excluded_coplanar_ids": [f["id"] for f in coplanar if f["id"] != best["id"]],
        "face": best,
    }


def compute_surface_metrics(
    nodes: Sequence[Sequence[float]],
    quarter_symmetry: bool = True,
    nominal_xy_mm: Optional[Tuple[float, float]] = None,
) -> Dict[str, Any]:
    """
    Compute warpage metrics from single-surface point cloud [(x_mm, y_mm, z_mm, uz_um)]:
    - uz_max_um, uz_min_um, uz_range_um (primary metric: UZ max - min on measurement surface)
    - signed_bow_um:
        * quarter_symmetry=True : model spans 1 quadrant [x0, x0+Hx] x [y0, y0+Hy] where (x0, y0) is
          the package symmetry center. 5% inset of full package Lx (= 2*Hx) equals 10% of Hx, so the
          true outer corner sample is (x0 + 0.90*Hx, y0 + 0.90*Hy).
          By X/Y mirror symmetry all 4 package corners share that UZ, so signed_bow = uz_center - uz_outer_corner.
        * quarter_symmetry=False: full package [x0, x0+Lx] x [y0, y0+Ly]; center = (x0+0.5*Lx, y0+0.5*Ly),
          minus mean of 4 corners inset by 5%.
    - best_fit_plane_range_um, best_fit_plane_rms_um
    """
    if not nodes:
        raise ValueError("Cannot compute surface metrics on empty node list.")

    xs = [float(pt[0]) for pt in nodes]
    ys = [float(pt[1]) for pt in nodes]
    uzs = [float(pt[3]) for pt in nodes]

    uz_max = max(uzs)
    uz_min = min(uzs)
    uz_range = uz_max - uz_min

    x0, y0 = min(xs), min(ys)
    if nominal_xy_mm is not None:
        span_x, span_y = float(nominal_xy_mm[0]), float(nominal_xy_mm[1])
    else:
        span_x, span_y = max(xs) - x0, max(ys) - y0

    if span_x <= 0.0 or span_y <= 0.0:
        raise ValueError(f"Invalid planar span ({span_x}, {span_y}) on surface nodes.")

    inset_full = 0.05  # 5% of full package dimension Lx (= 10% of half-package span Hx = Lx / 2)
    if quarter_symmetry:
        # span_x, span_y are half-package dimensions Hx, Hy; 5% of Lx = 2*0.05*Hx = 0.10*Hx inward from outer edge
        inset_1q = 2.0 * inset_full
        radius = 0.04 * min(span_x, span_y)
        uz_center = _neighborhood_median_uz(nodes, x0, y0, radius)
        uz_corner = _neighborhood_median_uz(
            nodes,
            x0 + span_x * (1.0 - inset_1q),
            y0 + span_y * (1.0 - inset_1q),
            radius,
        )
        signed_bow = uz_center - uz_corner
        sample_points = {"center": round(uz_center, 4), "outer_corner_1q": round(uz_corner, 4)}
    else:
        # Full package dimensions Lx, Ly; radius = 2% of full span
        radius = 0.02 * min(span_x, span_y)
        uz_center = _neighborhood_median_uz(nodes, x0 + 0.5 * span_x, y0 + 0.5 * span_y, radius)
        c1 = _neighborhood_median_uz(nodes, x0 + inset_full * span_x, y0 + inset_full * span_y, radius)
        c2 = _neighborhood_median_uz(nodes, x0 + (1.0 - inset_full) * span_x, y0 + inset_full * span_y, radius)
        c3 = _neighborhood_median_uz(nodes, x0 + inset_full * span_x, y0 + (1.0 - inset_full) * span_y, radius)
        c4 = _neighborhood_median_uz(nodes, x0 + (1.0 - inset_full) * span_x, y0 + (1.0 - inset_full) * span_y, radius)
        signed_bow = uz_center - 0.25 * (c1 + c2 + c3 + c4)
        sample_points = {
            "center": round(uz_center, 4),
            "c1": round(c1, 4),
            "c2": round(c2, 4),
            "c3": round(c3, 4),
            "c4": round(c4, 4),
        }

    bf_range, bf_rms = best_fit_plane_rms_um(nodes)
    return {
        "node_count": len(nodes),
        "quarter_symmetry": bool(quarter_symmetry),
        "uz_max_um": round(uz_max, 4),
        "uz_min_um": round(uz_min, 4),
        "uz_range_um": round(uz_range, 4),
        "signed_bow_um": round(signed_bow, 4),
        "best_fit_plane_range_um": round(bf_range, 4),
        "best_fit_plane_rms_um": round(bf_rms, 4),
        "sample_points_um": sample_points,
    }


def evaluate_solve_health(
    temp_c: float,
    tref_c: float,
    uz_range_um: Optional[float],
    thermal_condition_count: int,
    surface_node_count: int,
    reaction_force_z_n: float = 0.0,
    uz_max_um: Optional[float] = None,
    uz_min_um: Optional[float] = None,
    reaction_force_warn_threshold_n: float = 1.0e-2,
) -> Dict[str, Any]:
    """
    Fail-closed physical health evaluation after Mechanical solve:
    1. |temp_c - tref_c| <= 1e-6 -> ZERO_DELTA_T
    2. thermal_condition_count != 1 -> LOAD_STACK_OR_MISSING
    3. surface_node_count <= 0 -> EMPTY_SURFACE_NODES
    4. uz_range_um is None or < 1e-3 um -> ZERO_OR_NOISE_WARPAGE
    5. Weak-spring parasitic Z reaction > threshold or severe rigid-body Z shift -> warning recorded
    """
    warnings: List[str] = []
    verdict = "HEALTHY"

    if not math.isfinite(float(temp_c)) or not math.isfinite(float(tref_c)):
        verdict = "NON_FINITE_TEMPERATURE"
    elif abs(float(temp_c) - float(tref_c)) <= 1e-6:
        verdict = "ZERO_DELTA_T"
    elif int(thermal_condition_count) != 1:
        verdict = "LOAD_STACK_OR_MISSING"
    elif int(surface_node_count) <= 0:
        verdict = "EMPTY_SURFACE_NODES"
    elif uz_range_um is None or not math.isfinite(float(uz_range_um)) or float(uz_range_um) < 1e-3:
        verdict = "ZERO_OR_NOISE_WARPAGE"
    else:
        if abs(float(reaction_force_z_n)) > float(reaction_force_warn_threshold_n):
            warnings.append(
                f"WEAK_SPRING_PARASITIC_REACTION: |Fz|={abs(float(reaction_force_z_n)):.4g} N exceeds {reaction_force_warn_threshold_n} N"
            )
        if uz_max_um is not None and uz_min_um is not None and float(uz_range_um) > 0:
            midpoint_shift = 0.5 * abs(float(uz_max_um) + float(uz_min_um))
            if midpoint_shift > 50.0 * float(uz_range_um):
                warnings.append(
                    f"RIGID_BODY_Z_DRIFT: midpoint |UZ|={midpoint_shift:.3f} um >> uz_range={float(uz_range_um):.3f} um"
                )
        if warnings:
            verdict = "HEALTHY_WITH_WARNINGS"

    status = _HEALTH_VERDICT_STATUS.get(verdict) or "UNVERIFIED_SOLVE_HEALTH"
    return {
        "verdict": verdict,
        "status": status,
        "thermal_condition_count": int(thermal_condition_count),
        "reaction_force_z_n": float(reaction_force_z_n),
        "warnings": warnings,
    }


def _self_test() -> int:
    v, w = ppm_to_per_c(15.0)
    assert abs(v - 1.5e-5) < 1e-12 and w is None
    assert audit_material_status("UNKNOWN") == "MATERIAL_UNVERIFIED"
    pts = [(float(x), float(y), 0.0, 20.0 - 0.5 * (x * x + y * y)) for x in range(6) for y in range(6)]
    m = compute_surface_metrics(pts, quarter_symmetry=True, nominal_xy_mm=(5.0, 5.0))
    assert m["uz_range_um"] > 10.0 and m["signed_bow_um"] > 10.0
    print("[PASS] metrics_atoms self-test")
    return 0


if __name__ == "__main__":
    if "--self-test" in sys.argv or "self-test" in sys.argv:
        sys.exit(_self_test())
