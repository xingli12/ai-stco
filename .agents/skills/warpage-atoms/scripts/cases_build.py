#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Cases Spec Preflight Validator & Per-Case Atoms Plan Expander.
Enforces strong typing:
- CTE must be in ppm/C (rejects raw 1/C like 1.4e-5 -> Review P0 #1)
- Body material mapping must be non-empty and map to declared materials
- Case temperature must differ from Tref (|temp_c - tref_c| > 1e-6 -> Review P2 #13)
- measure_surface must be explicit ('bottom' or 'top', never implicit 'all' -> Review P0 #2)
"""

from __future__ import annotations

import argparse
import copy
import json
import os
import sys
from typing import Any, Dict, List

SCRIPTS_DIR = os.path.dirname(os.path.abspath(__file__))
SKILL_DIR = os.path.abspath(os.path.join(SCRIPTS_DIR, ".."))
if SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, SCRIPTS_DIR)

import metrics_atoms as M


def _load_template_json(filename: str) -> Dict[str, Any]:
    path = os.path.join(SKILL_DIR, "templates", filename)
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def resolve_materials(spec: Dict[str, Any]) -> List[Dict[str, Any]]:
    mats = list(spec.get("materials") or [])
    if spec.get("use_sample_materials"):
        sample = _load_template_json("sample_sip_materials.json")
        existing = {m.get("name") for m in mats}
        for sm in sample.get("materials", []):
            if sm["name"] not in existing:
                mats.append(sm)
    return mats


def preflight_check_cases_spec(spec: Dict[str, Any]) -> List[str]:
    errors: List[str] = []
    if not isinstance(spec, dict):
        return ["Spec root must be a JSON object."]

    tref_c = spec.get("tref_c")
    if tref_c is None:
        errors.append("Missing required top-level 'tref_c'.")
        tref_val = 175.0
    else:
        tref_val = float(tref_c)

    materials = resolve_materials(spec)
    if not materials:
        errors.append("No materials provided (and use_sample_materials is not enabled).")

    mat_names = set()
    for idx, mat in enumerate(materials):
        name = str(mat.get("name") or "").strip()
        if not name:
            errors.append(f"materials[{idx}] missing 'name'.")
            continue
        mat_names.add(name)
        temps = mat.get("temps_c") or []
        e_list = mat.get("youngs_mpa") or []
        nu_list = mat.get("poissons_ratio") or []
        cte_list = mat.get("secant_cte_ppm") or []
        if not temps or not (len(temps) == len(e_list) == len(nu_list) == len(cte_list)):
            errors.append(
                f"Material '{name}' must have equal-length non-empty temps_c, youngs_mpa, poissons_ratio, secant_cte_ppm."
            )
            continue
        for c_val in cte_list:
            try:
                M.validate_cte_ppm_input(float(c_val))
            except ValueError as ve:
                errors.append(f"Material '{name}': {ve}")

    default_body_map = spec.get("body_map") or {}
    cases = spec.get("cases") or []
    if not cases:
        errors.append("Spec 'cases' list cannot be empty.")

    seen_ids = set()
    for c_idx, case in enumerate(cases):
        cid = str(case.get("case_id") or "").strip()
        cid_key = cid.lower()
        if not cid:
            errors.append(f"cases[{c_idx}] missing 'case_id'.")
        elif cid_key in seen_ids:
            errors.append(f"Duplicate/case-colliding case_id '{cid}'.")
        else:
            seen_ids.add(cid_key)

        if "temp_c" not in case:
            errors.append(f"Case '{cid or c_idx}' missing 'temp_c'.")
        else:
            tc = float(case["temp_c"])
            if abs(tc - tref_val) <= 1e-6:
                errors.append(f"Case '{cid}': temp_c ({tc}) equals tref_c ({tref_val}); zero delta-T is prohibited.")

        bmap = case.get("body_map") or default_body_map
        if not bmap:
            errors.append(f"Case '{cid}' has no body_map.")
        else:
            for body_key, target_mat in bmap.items():
                if mat_names and target_mat not in mat_names:
                    errors.append(f"Case '{cid}': body '{body_key}' references undeclared material '{target_mat}'.")

        msurf = str(case.get("measure_surface", spec.get("measure_surface", "bottom"))).strip().lower()
        if msurf not in ("bottom", "top"):
            errors.append(
                f"Case '{cid}': measure_surface must be 'bottom' or 'top' (got '{msurf}'; 'all' is diagnostic-only)."
            )

        scdoc_path = case.get("scdoc_path") or (spec.get("geometry") or {}).get("scdoc_path")
        if scdoc_path and not os.path.isfile(str(scdoc_path)):
            errors.append(f"Case '{cid}': scdoc_path not found: {scdoc_path}")

    return errors


def expand_cases_to_plans(spec: Dict[str, Any], out_plans_dir: str) -> List[str]:
    errors = preflight_check_cases_spec(spec)
    if errors:
        raise ValueError("Cases preflight check failed:\n- " + "\n- ".join(errors))

    base_tpl = _load_template_json("default_plan.json")
    materials = resolve_materials(spec)
    tref_c = float(spec["tref_c"])
    os.makedirs(out_plans_dir, exist_ok=True)

    written_paths: List[str] = []
    for case in spec["cases"]:
        plan = copy.deepcopy(base_tpl)
        cid = str(case["case_id"]).strip()
        plan["case_id"] = cid
        plan["system_name"] = str(case.get("system_name", spec.get("system_name", "SYS")))
        if "slots" in case:
            plan["slots"] = list(case["slots"])
        elif "slots" in spec:
            plan["slots"] = list(spec["slots"])

        if "geometry" in spec:
            plan["geometry"].update(copy.deepcopy(spec["geometry"]))
        if "geometry" in case:
            plan["geometry"].update(copy.deepcopy(case["geometry"]))
        if case.get("scdoc_path"):
            plan["geometry"]["source"] = "geometry_file"
            plan["geometry"]["scdoc_path"] = case["scdoc_path"]

        plan["materials"]["tref_c"] = tref_c
        plan["materials"]["definitions"] = copy.deepcopy(materials)
        plan["materials"]["body_map"] = copy.deepcopy(case.get("body_map") or spec.get("body_map"))

        plan["boundary_and_load"]["tref_c"] = tref_c
        plan["boundary_and_load"]["temp_c"] = float(case["temp_c"])

        if "mesh" in spec:
            plan["mesh"].update(copy.deepcopy(spec["mesh"]))
        if "mesh" in case:
            plan["mesh"].update(copy.deepcopy(case["mesh"]))

        if "solver" in spec:
            plan["solver"].update(copy.deepcopy(spec["solver"]))
        if "solver" in case:
            plan["solver"].update(copy.deepcopy(case["solver"]))

        plan["metrology"]["measure_surface"] = str(
            case.get("measure_surface", spec.get("measure_surface", "bottom"))
        ).strip().lower()

        out_path = os.path.join(out_plans_dir, f"plan_{cid}.json")
        with open(out_path, "w", encoding="utf-8") as f:
            json.dump(plan, f, ensure_ascii=False, indent=2)
        written_paths.append(out_path)

    return written_paths


def _self_test() -> int:
    import shutil
    import tempfile

    td = tempfile.mkdtemp(prefix="cases_build_st_")
    try:
        spec = {
            "tref_c": 175.0,
            "use_sample_materials": True,
            "body_map": {"Substrate": "SUB_CORE_A", "Die": "SI_DIE", "EMC": "EMC_A01"},
            "cases": [{"case_id": "st_T25", "temp_c": 25.0}],
        }
        paths = expand_cases_to_plans(spec, td)
        assert len(paths) == 1 and os.path.isfile(paths[0])
    finally:
        shutil.rmtree(td, ignore_errors=True)
    print("[PASS] cases_build self-test")
    return 0


def main(argv: List[str] | None = None) -> int:
    raw_args = argv if argv is not None else sys.argv[1:]
    if "--self-test" in raw_args or "self-test" in raw_args:
        return _self_test()

    parser = argparse.ArgumentParser(description="Validate cases.json and expand into atoms_plan JSON files.")
    parser.add_argument("--cases", required=True, help="Path to cases spec JSON.")
    parser.add_argument("--out-dir", required=True, help="Directory to write plan_<case>.json files.")
    parser.add_argument("--check-only", action="store_true", help="Only run preflight validation without writing files.")
    args = parser.parse_args(raw_args)

    with open(args.cases, "r", encoding="utf-8") as f:
        spec = json.load(f)

    errs = preflight_check_cases_spec(spec)
    if errs:
        for e in errs:
            print(f"[FAIL] {e}", file=sys.stderr)
        return 2

    if args.check_only:
        print("[OK] Preflight passed.")
        return 0

    written = expand_cases_to_plans(spec, args.out_dir)
    print(f"[OK] Expanded {len(written)} plan(s) into {args.out_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
