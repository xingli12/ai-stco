#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Optional Two-Temperature Coupling Diagnostic (coupling.py).
Calibration is independent per temperature by default; this optional probe
measures cross-temperature sensitivity (dW(T2)/dCTE(T1)) and classifies
INDEPENDENT vs COUPLED.
"""

from __future__ import annotations

import sys
from typing import Any, Dict, List


def plan_coupling_probe(
    temp_low_c: float,
    temp_high_c: float,
    base_cte_low_ppm: float,
    delta_cte_ppm: float = 2.0,
) -> List[Dict[str, Any]]:
    """Return a 2-solve probe plan perturbing low-T CTE while observing high-T warpage."""
    return [
        {"probe_id": "baseline", "eval_temp_c": float(temp_high_c), "perturbed_temp_c": float(temp_low_c), "cte_ppm": float(base_cte_low_ppm)},
        {"probe_id": "perturbed", "eval_temp_c": float(temp_high_c), "perturbed_temp_c": float(temp_low_c), "cte_ppm": float(base_cte_low_ppm + delta_cte_ppm)},
    ]


def judge_coupling(
    baseline_um: float,
    perturbed_um: float,
    delta_cte_ppm: float,
    threshold_um_per_ppm: Optional[float] = None,
    relative_threshold: float = 0.2,
) -> Dict[str, Any]:
    """
    Classify cross-temperature coupling:
    - Default mode (threshold_um_per_ppm is None): relative delta |perturbed - baseline| / max(|baseline|, 1e-9) >= relative_threshold (0.2)
    - Optional absolute sensitivity mode: |perturbed - baseline| / |delta_cte_ppm| >= threshold_um_per_ppm.
    """
    if abs(float(delta_cte_ppm)) < 1e-12:
        raise ValueError("delta_cte_ppm must be non-zero.")
    diff_um = abs(float(perturbed_um) - float(baseline_um))
    cross_sens = diff_um / abs(float(delta_cte_ppm))
    rel_ratio = diff_um / max(abs(float(baseline_um)), 1e-9)
    if threshold_um_per_ppm is not None:
        verdict = "COUPLED" if cross_sens >= float(threshold_um_per_ppm) else "INDEPENDENT"
        mode = "absolute"
    else:
        verdict = "COUPLED" if rel_ratio >= float(relative_threshold) else "INDEPENDENT"
        mode = "relative"
    return {
        "verdict": verdict,
        "mode": mode,
        "relative_change": round(rel_ratio, 6),
        "relative_threshold": float(relative_threshold),
        "cross_sensitivity_um_per_ppm": round(cross_sens, 6),
        "threshold_um_per_ppm": float(threshold_um_per_ppm) if threshold_um_per_ppm is not None else None,
    }


def _self_test() -> int:
    plan = plan_coupling_probe(25.0, 250.0, 12.0, delta_cte_ppm=2.0)
    assert len(plan) == 2
    assert judge_coupling(17.0, 17.5, 2.0)["verdict"] == "INDEPENDENT"
    assert judge_coupling(17.0, 21.0, 2.0)["verdict"] == "COUPLED"
    assert judge_coupling(17.0, 17.5, 2.0, threshold_um_per_ppm=0.05)["verdict"] == "COUPLED"
    print("[PASS] coupling self-test")
    return 0


if __name__ == "__main__":
    if "--self-test" in sys.argv:
        sys.exit(_self_test())
