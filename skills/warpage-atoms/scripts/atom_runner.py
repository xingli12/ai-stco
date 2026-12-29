#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Atom Plan Preflight & Runner (atom_runner.py).
Validates a plan.json against atoms/registry.json before touching Ansys:
- Rejects unknown atoms
- Rejects out-of-range numeric parameters (e.g. cores > 12, element_size_mm <= 0)
- Rejects missing required parameters
- Rejects out-of-order slot sequences
- Rejects non-JSON/object-handle placeholders accidentally placed in plan
- Rejects non-ASCII run_dir or Mechanical string parameters (prevents IronPython injection corruption).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from typing import Any, Dict, List, Optional, Sequence, Tuple

SCRIPTS_DIR = os.path.dirname(os.path.abspath(__file__))
SKILL_DIR = os.path.abspath(os.path.join(SCRIPTS_DIR, ".."))
if SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, SCRIPTS_DIR)

import gen_registry as GR


def is_pure_ascii(text: str) -> bool:
    try:
        text.encode("ascii")
        return True
    except UnicodeEncodeError:
        return False


def load_registry() -> Dict[str, Any]:
    if not os.path.isfile(GR.REGISTRY_PATH):
        GR.generate_registry(GR.REGISTRY_PATH)
    with open(GR.REGISTRY_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


FORBIDDEN_IN_PLAN_ATOMS = frozenset({
    "wb_open_project",
    "wb_save_project",
    "wb_refresh_models",
    "wb_close_mechanical",
    "wb_shutdown",
})


def preflight_atom_plan(
    plan: Dict[str, Any],
    run_dir: Optional[str] = None,
    registry: Optional[Dict[str, Any]] = None,
) -> Tuple[bool, List[str]]:
    """
    Validate an atom execution plan or standard warpage request plan.
    Returns (ok, errors).
    """
    reg = registry if registry is not None else load_registry()
    errors: List[str] = []
    atoms_meta = reg.get("atoms") or {}
    slot_order: List[str] = list(reg.get("slot_order") or GR.SLOT_ORDER)

    if run_dir is not None and not is_pure_ascii(str(run_dir)):
        errors.append(f"NON_ASCII_RUN_DIR: run_dir must be pure ASCII, got '{run_dir}'.")

    # Reject accidental object handle strings (e.g. "<Ansys.ACT... object>")
    def _scan_objects(obj: Any, path: str) -> None:
        if isinstance(obj, dict):
            for k, v in obj.items():
                _scan_objects(v, f"{path}.{k}")
        elif isinstance(obj, list):
            for idx, v in enumerate(obj):
                _scan_objects(v, f"{path}[{idx}]")
        elif isinstance(obj, str):
            s = obj.strip()
            if s.startswith("<") and "object at 0x" in s:
                errors.append(f"OBJ_PARAM_IN_PLAN: {path} contains serialized object handle '{s}'.")

    _scan_objects(plan, "plan")

    # Validate explicit atom step list if provided
    steps = plan.get("steps")
    if steps is not None:
        if not isinstance(steps, list) or not steps:
            errors.append("INVALID_STEPS: plan.steps must be a non-empty list.")
            return False, errors
        last_rank = -1
        for i, st in enumerate(steps):
            if not isinstance(st, dict):
                errors.append(f"INVALID_STEP[{i}]: must be an object.")
                continue
            atom_name = str(st.get("atom") or "")
            if atom_name in FORBIDDEN_IN_PLAN_ATOMS:
                errors.append(
                    f"LIFECYCLE_ATOM_FORBIDDEN_IN_PLAN: step[{i}] '{atom_name}' is a lifecycle command and cannot appear in plan.steps."
                )
                continue
            if atom_name not in atoms_meta:
                errors.append(f"UNKNOWN_ATOM: step[{i}] references unknown atom '{atom_name}'.")
                continue
            spec = atoms_meta[atom_name]
            rank = slot_order.index(spec["slot"])
            if rank < last_rank:
                errors.append(
                    f"SLOT_OUT_OF_ORDER: step[{i}] '{atom_name}' (slot={spec['slot']}) appears after a later slot."
                )
            last_rank = rank

            params = st.get("params") or {}
            if not isinstance(params, dict):
                errors.append(f"INVALID_PARAMS: step[{i}] '{atom_name}' params must be an object.")
                continue
            for p_name, p_spec in (spec.get("params") or {}).items():
                if p_spec.get("required") and p_name not in params:
                    errors.append(f"MISSING_REQUIRED_PARAM: {atom_name}.{p_name} is required.")
                    continue
                if p_name not in params or params[p_name] is None:
                    continue
                val = params[p_name]
                ptype = p_spec.get("type")
                if ptype in ("number", "integer"):
                    if isinstance(val, bool) or not isinstance(val, (int, float)):
                        errors.append(f"TYPE_ERROR: {atom_name}.{p_name} must be {ptype}, got {type(val).__name__}.")
                        continue
                    if ptype == "integer" and not isinstance(val, int):
                        errors.append(f"TYPE_ERROR: {atom_name}.{p_name} must be integer, got {val}.")
                        continue
                    rng = p_spec.get("range")
                    if rng and (val < rng[0] or val > rng[1]):
                        errors.append(
                            f"PARAM_OUT_OF_RANGE: {atom_name}.{p_name}={val} outside [{rng[0]}, {rng[1]}]."
                        )
                elif ptype == "enum":
                    allowed = p_spec.get("values") or []
                    if val not in allowed:
                        errors.append(f"INVALID_ENUM: {atom_name}.{p_name}={val!r} not in {allowed}.")
                elif ptype == "string":
                    if not isinstance(val, str):
                        errors.append(f"TYPE_ERROR: {atom_name}.{p_name} must be string.")
                    elif p_spec.get("ascii_only") and not is_pure_ascii(val):
                        errors.append(f"NON_ASCII_MECH_PARAM: {atom_name}.{p_name}='{val}' must be pure ASCII.")
    else:
        # Validate standard warpage_pipeline plan dict
        cores = (plan.get("solve") or {}).get("cores")
        if cores is not None and (int(cores) < 1 or int(cores) > 12):
            errors.append(f"PARAM_OUT_OF_RANGE: solve.cores={cores} outside [1, 12].")
        msize = (plan.get("mesh") or {}).get("element_size_mm")
        if msize is not None and (float(msize) < 0.05 or float(msize) > 5.0):
            errors.append(f"PARAM_OUT_OF_RANGE: mesh.element_size_mm={msize} outside [0.05, 5.0].")
        case_id = str(plan.get("case_id") or "")
        if case_id and not is_pure_ascii(case_id):
            errors.append(f"NON_ASCII_MECH_PARAM: case_id='{case_id}' must be pure ASCII.")

    return (len(errors) == 0), errors


def main(argv: Optional[Sequence[str]] = None) -> int:
    raw = list(argv) if argv is not None else sys.argv[1:]
    if "--self-test" in raw:
        return _self_test()

    parser = argparse.ArgumentParser(description="Preflight validator for warpage-atoms plan.json")
    parser.add_argument("--plan", required=True, help="Path to plan.json")
    parser.add_argument("--run-dir", default=None, help="Target run directory (must be ASCII)")
    parser.add_argument("--dry-run", action="store_true", help="Validate only without executing Ansys")
    args = parser.parse_args(raw)

    with open(args.plan, "r", encoding="utf-8") as f:
        plan = json.load(f)
    ok, errs = preflight_atom_plan(plan, run_dir=args.run_dir)
    out = {"ok": ok, "dry_run": bool(args.dry_run), "errors": errs}
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0 if ok else 2


def _self_test() -> int:
    GR.generate_registry(GR.REGISTRY_PATH)
    good_plan = {
        "steps": [
            {"atom": "ed_materials", "params": {"tref_c": 175.0, "definitions": []}},
            {"atom": "mesh", "params": {"element_size_mm": 0.4, "element_order": "linear"}},
            {"atom": "settings", "params": {"temp_c": 25.0, "cores": 4}},
            {"atom": "solve", "params": {"channel": "bridge"}},
            {"atom": "results", "params": {"measure_surface": "bottom"}},
        ]
    }
    ok, errs = preflight_atom_plan(good_plan, run_dir=r"C:\runs\case01")
    assert ok and not errs, errs

    # Reject unknown atom, out-of-range cores (>12), out-of-order slot, object handle, non-ASCII run_dir
    bad_plan = {
        "steps": [
            {"atom": "wb_shutdown", "params": {}},
            {"atom": "solve", "params": {}},
            {"atom": "mesh", "params": {"element_size_mm": -1.0}},
            {"atom": "settings", "params": {"temp_c": 25.0, "cores": 16}},
            {"atom": "bogus_atom", "params": {"x": "<Ansys.ACT.Model object at 0x1234>"}},
        ]
    }
    ok2, errs2 = preflight_atom_plan(bad_plan, run_dir=r"C:\运行目录\case01")
    assert not ok2
    joined = " | ".join(errs2)
    for code in ("NON_ASCII_RUN_DIR", "OBJ_PARAM_IN_PLAN", "LIFECYCLE_ATOM_FORBIDDEN_IN_PLAN", "SLOT_OUT_OF_ORDER", "PARAM_OUT_OF_RANGE", "UNKNOWN_ATOM"):
        assert code in joined, f"Missing {code} in {errs2}"
    print("[PASS] atom_runner self-test")
    return 0


if __name__ == "__main__":
    sys.exit(main())
