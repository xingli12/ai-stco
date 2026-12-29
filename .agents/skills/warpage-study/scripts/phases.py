#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Three-Phase Study Execution Engine (phases.py).
Implements:
- Immutable per-case run directories: 03_runs/<phase>/<case>_r<round>/
- actual_model_state.json (planned / before / after / diff / source)
- MODEL_STATE_CHANGED.flag: blocks drifted results from entering formal reports
- evidence_check(): anti-circularity guard rejecting simulated/result.json/rst as measured truth
- material_audit(): ensures zero-material or fallback Steel/Aluminum is never silently solved.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import sys
from typing import Any, Callable, Dict, List, Optional, Tuple

SCRIPTS_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, SCRIPTS_DIR)

import contract as C

_FORBIDDEN_MEASURED_TOKENS = ("result.json", ".rst", "simulation", "simulated", "mock_sim", "ansys_pred", "predicted")
_FORBIDDEN_FALLBACK_MATERIALS = ("structural steel", "aluminum alloy")


def evidence_check(measured_source: str, measured_um: Optional[float]) -> Tuple[bool, str]:
    """Anti-circularity check: measured ground truth must come from real measurement, never simulation."""
    src = str(measured_source or "").strip()
    if measured_um is None or not src:
        return False, "UNCALIBRATED_EVIDENCE_MISSING: measured value or source missing."
    low = src.lower()
    for bad in _FORBIDDEN_MEASURED_TOKENS:
        if bad in low:
            return False, f"UNCALIBRATED_EVIDENCE_MISSING: circular/simulated source '{src}' rejected."
    return True, "REAL_MEASURED"


def material_audit(materials: List[Dict[str, Any]], body_map: Dict[str, str]) -> Tuple[bool, List[str]]:
    """Fail-closed material audit: reject empty material definitions or unintended Structural Steel fallback."""
    errors: List[str] = []
    if not materials:
        errors.append("MATERIAL_MISSING: no material definitions supplied (refusing default Steel/Aluminum fallback).")
    if not body_map:
        errors.append("BODY_MAP_MISSING: no body-to-material mapping provided.")
    for body, mat in (body_map or {}).items():
        m_clean = str(mat or "").strip()
        if not m_clean:
            errors.append(f"MATERIAL_MISMATCH_EMPTY: body '{body}' has empty material mapping.")
        elif m_clean.lower() in _FORBIDDEN_FALLBACK_MATERIALS:
            errors.append(f"FALLBACK_MATERIAL_FORBIDDEN: body '{body}' mapped to default '{mat}'.")
    return (len(errors) == 0), errors


def execute_case_immutable(
    project_dir: str,
    phase: str,
    case_id: str,
    round_idx: int,
    request_payload: Dict[str, Any],
    run_fn: Callable[[Dict[str, Any], str], Dict[str, Any]],
    planned_state: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Execute a single case in an immutable directory 03_runs/<phase>/<case_id>_r<round_idx>/.
    Writes request.json, result.json, actual_model_state.json, and MODEL_STATE_CHANGED.flag if drifted.
    """
    run_dir = os.path.join(
        os.path.abspath(project_dir), "03_runs", str(phase), f"{case_id}_r{int(round_idx)}"
    )
    if os.path.exists(run_dir):
        raise FileExistsError(f"Immutable run directory already exists (refusing overwrite): {run_dir}")
    os.makedirs(run_dir, exist_ok=False)

    req_path = os.path.join(run_dir, "request.json")
    with open(req_path, "w", encoding="utf-8") as f:
        json.dump(request_payload, f, ensure_ascii=False, indent=2)

    out = run_fn(request_payload, run_dir)
    before_state = dict(out.get("state_before") or planned_state or {})
    after_state = dict(out.get("state_after") or before_state)

    diffs: Dict[str, Any] = {}
    for k in sorted(set(before_state.keys()) | set(after_state.keys())):
        if before_state.get(k) != after_state.get(k):
            diffs[k] = {"before": before_state.get(k), "after": after_state.get(k)}

    state_changed = len(diffs) > 0
    actual_state = {
        "timestamp_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "phase": phase,
        "case_id": case_id,
        "round": int(round_idx),
        "planned": planned_state or {},
        "before": before_state,
        "after": after_state,
        "diff": diffs,
        "state_changed": state_changed,
        "source": str(out.get("source", "real_solve")),
    }
    with open(os.path.join(run_dir, "actual_model_state.json"), "w", encoding="utf-8") as sf:
        json.dump(actual_state, sf, ensure_ascii=False, indent=2)

    if state_changed:
        with open(os.path.join(run_dir, "MODEL_STATE_CHANGED.flag"), "w", encoding="utf-8") as ff:
            json.dump({"reason": "Model state drifted between before and after solve", "diff": diffs}, ff, indent=2)

    result_doc = dict(out)
    result_doc["run_dir"] = run_dir
    result_doc["formal_report_eligible"] = (not state_changed) and (out.get("status") == "PASS")
    with open(os.path.join(run_dir, "result.json"), "w", encoding="utf-8") as rf:
        json.dump(result_doc, rf, ensure_ascii=False, indent=2)
    return result_doc


def _self_test() -> int:
    import shutil
    import tempfile

    ok_real, _ = evidence_check("Shadow Moire Lab Report (15 samples median)", 26.4)
    assert ok_real
    ok_fake, msg_fake = evidence_check("result.json", 26.4)
    assert not ok_fake and "UNCALIBRATED_EVIDENCE_MISSING" in msg_fake

    ok_m, _ = material_audit([], {})
    assert not ok_m

    td = tempfile.mkdtemp(prefix="phases_st_")
    try:
        r_clean = execute_case_immutable(
            td, "calib", "leg20_T25", 1, {"temp_c": 25.0},
            run_fn=lambda req, rdir: {"status": "PASS", "uz_range_um": 26.4, "state_before": {"cte": 11.7}, "state_after": {"cte": 11.7}},
        )
        assert r_clean["formal_report_eligible"] is True
        assert not os.path.exists(os.path.join(r_clean["run_dir"], "MODEL_STATE_CHANGED.flag"))

        r_drift = execute_case_immutable(
            td, "calib", "leg20_T25", 2, {"temp_c": 25.0},
            run_fn=lambda req, rdir: {"status": "PASS", "uz_range_um": 28.0, "state_before": {"cte": 11.7}, "state_after": {"cte": 13.0}},
        )
        assert r_drift["formal_report_eligible"] is False
        assert os.path.isfile(os.path.join(r_drift["run_dir"], "MODEL_STATE_CHANGED.flag"))
    finally:
        shutil.rmtree(td, ignore_errors=True)
    print("[PASS] phases self-test")
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    import argparse

    raw = argv if argv is not None else sys.argv[1:]
    if "--self-test" in raw or "self-test" in raw:
        return _self_test()

    parser = argparse.ArgumentParser(description="warpage-study phases helpers CLI (check-evidence / check-materials).")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_ev = sub.add_parser("check-evidence")
    p_ev.add_argument("--source", required=True)
    p_ev.add_argument("--measured-um", type=float, default=None)

    p_ma = sub.add_parser("check-materials")
    p_ma.add_argument("--profile", required=True, help="Path to 01_specs/profile.json")

    args = parser.parse_args(raw)
    if args.cmd == "check-evidence":
        ok, msg = evidence_check(args.source, args.measured_um)
        out = {"ok": ok, "status": msg}
    elif args.cmd == "check-materials":
        with open(args.profile, "r", encoding="utf-8") as f:
            prof = json.load(f)
        ok, errs = material_audit(prof.get("materials") or [], prof.get("body_map") or {})
        out = {"ok": ok, "errors": errs}
    else:
        raise ValueError(args.cmd)

    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0 if out["ok"] else 2


if __name__ == "__main__":
    sys.exit(main())
