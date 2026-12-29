#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
GUI Edit Diff & Resume Planner (refresh.py).
Classifies differences between planned/before and post-GUI-edit model states
and generates a deterministic resume plan (re-prep, re-mesh, re-solve, or continue).
"""

from __future__ import annotations

import sys
from typing import Any, Dict, List


def kind_of(field_name: str) -> str:
    low = str(field_name).lower()
    if any(k in low for k in ("cte", "tref", "modulus", "material", "temp")):
        return "material_or_thermal"
    if any(k in low for k in ("mesh", "element_size", "order")):
        return "mesh"
    if any(k in low for k in ("core", "cpu", "scope", "unit")):
        return "non_math"
    return "geometry_or_prep"


def plan_resume(diffs: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    """Given {field: {before, after}}, decide minimal safe resume action."""
    if not diffs:
        return {"action": "continue", "clear_prepped_legs": False, "needs_wb_refresh": False, "kinds": []}
    kinds = sorted({kind_of(k) for k in diffs.keys()})
    if "geometry_or_prep" in kinds or "mesh" in kinds:
        return {"action": "reprep_and_resolve", "clear_prepped_legs": True, "needs_wb_refresh": True, "kinds": kinds}
    if "material_or_thermal" in kinds:
        return {"action": "refresh_and_resolve", "clear_prepped_legs": False, "needs_wb_refresh": True, "kinds": kinds}
    return {"action": "continue", "clear_prepped_legs": False, "needs_wb_refresh": False, "kinds": kinds}


def _self_test() -> int:
    assert plan_resume({})["action"] == "continue"
    assert plan_resume({"cores": {"before": 8, "after": 4}})["action"] == "continue"
    r_cte = plan_resume({"EMC_A01_25C_cte": {"before": 15.5, "after": 13.4}})
    assert r_cte["action"] == "refresh_and_resolve" and r_cte["needs_wb_refresh"] is True
    r_mesh = plan_resume({"element_size_mm": {"before": 0.4, "after": 0.25}})
    assert r_mesh["clear_prepped_legs"] is True
    print("[PASS] refresh self-test")
    return 0


if __name__ == "__main__":
    if "--self-test" in sys.argv:
        sys.exit(_self_test())
