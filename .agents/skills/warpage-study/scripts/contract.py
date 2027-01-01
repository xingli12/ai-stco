#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Strong-type input contract, anti-circular evidence check, unified residual sign (sim - meas),
and deterministic parameter fingerprint helper for warpage-study.
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
from typing import Any, Dict, List, Optional, Tuple

SCRIPTS_DIR = os.path.dirname(os.path.abspath(__file__))
SKILL_DIR = os.path.abspath(os.path.join(SCRIPTS_DIR, ".."))


def resolve_repo_root(start_dir: str = SKILL_DIR) -> str:
    env_root = os.environ.get("AI_STCO_REPO_ROOT", "").strip()
    if env_root and os.path.isdir(os.path.join(env_root, "ai_controller")):
        return os.path.abspath(env_root)
    marker = os.path.join(start_dir, ".repo_root")
    if os.path.isfile(marker):
        with open(marker, "r", encoding="utf-8") as mf:
            cand = mf.read().strip()
        if cand and os.path.isdir(os.path.join(cand, "ai_controller")):
            return os.path.abspath(cand)
    cur = os.path.abspath(start_dir)
    for _ in range(6):
        if os.path.isdir(os.path.join(cur, "ai_controller")):
            return cur
        parent = os.path.dirname(cur)
        if parent == cur:
            break
        cur = parent
    return os.path.abspath(os.path.join(start_dir, "..", ".."))


REPO_ROOT = resolve_repo_root()
ATOMS_SCRIPTS_DIR = os.path.join(REPO_ROOT, "skills", "warpage-atoms", "scripts")
TUNE_SCRIPTS_DIR = os.path.join(REPO_ROOT, "skills", "warpage-tune", "scripts")

for _p in (SCRIPTS_DIR, REPO_ROOT, ATOMS_SCRIPTS_DIR, TUNE_SCRIPTS_DIR):
    if _p not in sys.path:
        sys.path.insert(0, _p)

try:
    import metrics_atoms as M
except ImportError:
    class _FallbackMetricsContract:
        @staticmethod
        def validate_cte_ppm_input(val: float) -> Tuple[float, Optional[str]]:
            v = float(val)
            if abs(v) > 0.0 and abs(v) < 1e-2:
                raise ValueError(f"CTE value {v} appears to be in 1/C rather than ppm/C.")
            warn = f"Unusually large CTE {v} ppm/C" if abs(v) > 250.0 else None
            return v, warn

    M = _FallbackMetricsContract  # type: ignore[assignment]

_FORBIDDEN_MEASURED_SOURCES = (
    "sim",
    "simulation",
    "result.json",
    "rst",
    "mock",
    "copy",
    "synthetic",
    "fake",
)

# Fail-closed lookup for evidence status
_EVIDENCE_STATUS = {
    "VALID_MEASURED": "VERIFIED_MEASURED",
    "MISSING_SOURCE": "UNCALIBRATED_EVIDENCE_MISSING",
    "CIRCULAR_SIM_SOURCE": "UNCALIBRATED_EVIDENCE_MISSING",
}


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            chunk = f.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def evidence_check(measured_source: Optional[str]) -> Tuple[bool, str, str]:
    """
    Anti-circular calibration guard:
    measured_source MUST describe physical measurement (e.g. 'Shadow Moire Lab #2 / Customer Spec').
    Returns (ok, verdict, status).
    """
    src = str(measured_source or "").strip()
    if not src:
        v = "MISSING_SOURCE"
        return False, v, _EVIDENCE_STATUS.get(v) or "UNCALIBRATED_EVIDENCE_MISSING"
    low = src.lower()
    if any(bad in low for bad in _FORBIDDEN_MEASURED_SOURCES):
        v = "CIRCULAR_SIM_SOURCE"
        return False, v, _EVIDENCE_STATUS.get(v) or "UNCALIBRATED_EVIDENCE_MISSING"
    v = "VALID_MEASURED"
    return True, v, _EVIDENCE_STATUS.get(v) or "UNCALIBRATED_EVIDENCE_MISSING"


def compute_residual_um(sim_um: float, measured_um: float) -> float:
    """
    UNIFIED project residual definition (Review P0 #4):
        residual_um = sim_um - measured_um
    Positive (+) => simulation predicts HIGHER warpage than measured.
    Negative (-) => simulation predicts LOWER warpage than measured.
    """
    return round(float(sim_um) - float(measured_um), 4)


def make_solve_resume_key(
    leg: str,
    temp_c: float,
    rnd: int,
    material: str,
    cte_ppm: float,
    tref_c: float,
) -> str:
    """
    Parameter-fingerprinted resume cache key (Review P1 #7).
    Changing material, CTE, or Tref at the same round number produces a DIFFERENT key
    so stale results are never falsely reused.
    """
    fp_payload = json.dumps(
        {
            "leg": str(leg),
            "temp_c": round(float(temp_c), 4),
            "round": int(rnd),
            "material": str(material),
            "cte_ppm": round(float(cte_ppm), 6),
            "tref_c": round(float(tref_c), 4),
        },
        sort_keys=True,
    )
    digest = hashlib.sha256(fp_payload.encode("utf-8")).hexdigest()[:10]
    return f"{leg}_T{float(temp_c):g}_r{int(rnd)}_{digest}"


def validate_cte_ppm(cte_ppm: float) -> Optional[str]:
    return M.validate_cte_ppm_input(float(cte_ppm))


def compare_material_snapshots(expected: Dict[str, Any], actual: Dict[str, Any], rel_tol: float = 1e-4) -> List[str]:
    """
    Full baseline material verification (Review P1 #12):
    Checks Tref, Density, E(T), nu(T), AND Secant CTE(T).
    Returns list of mismatch strings (empty list == exact match).
    """
    import math

    mismatches: List[str] = []

    exp_tref = expected.get("tref_c")
    act_tref = actual.get("tref_c")
    if exp_tref is not None:
        if act_tref is None or not (math.isfinite(float(act_tref)) and math.isfinite(float(exp_tref))) or abs(float(act_tref) - float(exp_tref)) > 1e-3:
            mismatches.append(f"tref_c mismatch: expected={exp_tref}, actual={act_tref}")

    exp_dens = expected.get("density_kg_m3")
    act_dens = actual.get("density_kg_m3")
    if exp_dens is not None:
        if act_dens is None or (isinstance(act_dens, str) and not act_dens.strip()):
            mismatches.append(f"density mismatch: expected={exp_dens}, actual=missing")
        else:
            expected_density = float(exp_dens)
            actual_density = float(act_dens)
            if (
                not math.isfinite(expected_density)
                or not math.isfinite(actual_density)
                or abs(actual_density - expected_density) > max(1e-6, rel_tol * abs(expected_density))
            ):
                mismatches.append(f"density mismatch: expected={exp_dens}, actual={act_dens}")

    exp_el = {round(float(r["temp_c"]), 2): r for r in (expected.get("elasticity_table") or []) if r.get("temp_c") is not None}
    act_el = {round(float(r["temp_c"]), 2): r for r in (actual.get("elasticity_table") or []) if r.get("temp_c") is not None}
    for t_key, er in exp_el.items():
        if t_key not in act_el:
            mismatches.append(f"elasticity missing temperature {t_key} C")
            continue
        ar = act_el[t_key]
        ee, ae = float(er["youngs_pa"]), float(ar["youngs_pa"])
        if not (math.isfinite(ee) and math.isfinite(ae)) or abs(ae - ee) > max(1.0, rel_tol * abs(ee)):
            mismatches.append(f"E@{t_key}C mismatch: expected={ee}, actual={ae}")
        en, an = float(er["poissons_ratio"]), float(ar["poissons_ratio"])
        if not (math.isfinite(en) and math.isfinite(an)) or abs(an - en) > max(1e-4, rel_tol * abs(en)):
            mismatches.append(f"nu@{t_key}C mismatch: expected={en}, actual={an}")

    exp_cte = {round(float(r["temp_c"]), 2): float(r["cte_per_c"]) for r in (expected.get("secant_cte_table") or []) if r.get("temp_c") is not None}
    act_cte = {round(float(r["temp_c"]), 2): float(r["cte_per_c"]) for r in (actual.get("secant_cte_table") or []) if r.get("temp_c") is not None}
    for t_key, ec in exp_cte.items():
        if t_key not in act_cte:
            mismatches.append(f"secant_cte missing temperature {t_key} C")
            continue
        ac = act_cte[t_key]
        if not (math.isfinite(ec) and math.isfinite(ac)) or abs(ac - ec) > max(1e-9, rel_tol * abs(ec)):
            mismatches.append(f"CTE@{t_key}C mismatch: expected={ec}, actual={ac}")

    return mismatches


def _self_test() -> int:
    ok, v, st = evidence_check("Shadow Moire Lab A-01")
    assert ok and v == "VALID_MEASURED" and st == "VERIFIED_MEASURED"
    ok2, _, st2 = evidence_check("mock_result.json")
    assert not ok2 and st2 == "UNCALIBRATED_EVIDENCE_MISSING"
    assert compute_residual_um(20.0, 18.5) == 1.5
    k1 = make_solve_resume_key("leg20", 25.0, 1, "EMC_A01", 15.5, 175.0)
    k2 = make_solve_resume_key("leg20", 25.0, 1, "EMC_A01", 16.0, 175.0)
    assert k1 != k2
    print("[PASS] contract self-test")
    return 0


if __name__ == "__main__":
    if "--self-test" in sys.argv or "self-test" in sys.argv:
        sys.exit(_self_test())
