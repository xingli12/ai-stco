#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Cases -> Plan Expander & Engineering Data XML CTE Helper (planbuild.py).
Expands 01_specs/profile.json + 01_specs/cases.json into immutable per-case
plans under 03_runs/_plans/plan_<case>.json with optional body_map normalization
and ED XML CTE read/write helpers.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import xml.etree.ElementTree as ET
from typing import Any, Dict, List, Optional, Sequence, Tuple


def normalize_body_map(raw_map: Dict[str, Any]) -> Dict[str, str]:
    """Normalize body->material map using basename matching (e.g. 'Comp_EMC\\EMC' -> 'EMC')."""
    out: Dict[str, str] = {}
    for k, v in (raw_map or {}).items():
        key = str(k).replace("/", "\\").split("\\")[-1].strip()
        val = str(v).strip()
        if key and val:
            out[key] = val
    return out


def resolve_material_name(body_name: str, body_map: Dict[str, str]) -> Optional[str]:
    norm = normalize_body_map(body_map)
    base = str(body_name).replace("/", "\\").split("\\")[-1].strip()
    return norm.get(base)


def read_ed_cte_xml(xml_text: str, material_name: str) -> Dict[float, float]:
    """Read {temp_c: cte_ppm} from simplified or Ansys MatML EngineeringData XML."""
    root = ET.fromstring(xml_text)
    out: Dict[float, float] = {}
    for mat in root.iter():
        tag = mat.tag.split("}")[-1]
        if tag != "Material":
            continue
        mname = mat.attrib.get("name") or mat.attrib.get("Name") or ""
        if not mname:
            for ch in mat:
                if ch.tag.split("}")[-1] == "Name" and ch.text:
                    mname = ch.text.strip()
                    break
        if mname != material_name:
            continue
        for pt in mat.iter():
            if pt.tag.split("}")[-1] == "CTEPoint":
                t_c = float(pt.attrib["temp_c"])
                val = float(pt.attrib["cte_per_c"])
                out[t_c] = round(val * 1e6, 6)
    return out


def write_ed_cte_xml(xml_text: str, material_name: str, cte_ppm_by_temp: Dict[float, float]) -> str:
    """Update CTEPoint nodes (converting external ppm/C to internal 1/C at boundary)."""
    root = ET.fromstring(xml_text)
    updated = 0
    for mat in root.iter():
        if mat.tag.split("}")[-1] != "Material":
            continue
        mname = mat.attrib.get("name") or mat.attrib.get("Name") or ""
        if mname != material_name:
            continue
        for pt in mat.iter():
            if pt.tag.split("}")[-1] == "CTEPoint":
                t_c = float(pt.attrib["temp_c"])
                for tgt_t, ppm in cte_ppm_by_temp.items():
                    if abs(t_c - float(tgt_t)) < 1e-4:
                        pt.attrib["cte_per_c"] = f"{float(ppm) * 1e-6:.8e}"
                        updated += 1
    if updated == 0:
        raise ValueError(f"No matching CTEPoint found in XML for material='{material_name}'.")
    return ET.tostring(root, encoding="unicode")


def build_plans_for_project(project_dir: str, check_only: bool = False) -> Dict[str, Any]:
    specs = os.path.join(os.path.abspath(project_dir), "01_specs")
    profile_path = os.path.join(specs, "profile.json")
    cases_path = os.path.join(specs, "cases.json")
    if not os.path.isfile(profile_path) or not os.path.isfile(cases_path):
        raise FileNotFoundError(f"Missing profile.json or cases.json under {specs}")

    with open(profile_path, "r", encoding="utf-8") as f:
        profile = json.load(f)
    with open(cases_path, "r", encoding="utf-8") as f:
        cases_doc = json.load(f)

    cases = cases_doc.get("cases") if isinstance(cases_doc, dict) else cases_doc
    if not isinstance(cases, list):
        raise ValueError("cases.json must contain a list of case entries.")

    plans_dir = os.path.join(os.path.abspath(project_dir), "03_runs", "_plans")
    if not check_only:
        os.makedirs(plans_dir, exist_ok=True)

    body_map = normalize_body_map(profile.get("body_map") or {})
    tref_c = float(profile.get("tref_c", 175.0))
    built: List[str] = []
    errors: List[str] = []

    for c in cases:
        cid = str(c.get("case_id") or c.get("leg") or "").strip()
        if not cid:
            errors.append("Case missing case_id/leg.")
            continue
        try:
            cid.encode("ascii")
        except UnicodeEncodeError:
            errors.append(f"Non-ASCII case_id '{cid}' rejected.")
            continue
        temp_c = float(c.get("temp_c", 25.0))
        cores = int(c.get("cores", profile.get("cores", 4)))
        if cores < 1 or cores > 12:
            errors.append(f"Case '{cid}' cores={cores} outside 1..12.")
            continue
        scdoc_val = c.get("scdoc_path") or profile.get("scdoc_path")
        anf_val = c.get("anf_path") or profile.get("anf_path")
        geom_block: Dict[str, Any] = {
            "quarter_symmetry": bool(profile.get("quarter_symmetry", True)),
            "source": "geometry_file" if scdoc_val else "parametric",
        }
        if anf_val:
            geom_block["anf_path"] = anf_val
        if scdoc_val:
            geom_block["scdoc_path"] = scdoc_val
        plan = {
            "case_id": cid,
            "role": str(c.get("role", "doe")),
            "leg": str(c.get("leg", cid)),
            "geometry": geom_block,
            "materials": {
                "tref_c": tref_c,
                "body_map": normalize_body_map(c.get("body_map") or body_map),
                "definitions": profile.get("materials") or [],
            },
            "mesh": {
                "element_size_mm": float(c.get("element_size_mm", profile.get("element_size_mm", 0.4))),
                "element_order": str(c.get("element_order", profile.get("element_order", "linear"))),
            },
            "boundary_and_load": {"temp_c": temp_c, "tref_c": tref_c},
            "solver": {"cores": cores, "large_deflection": True},
            "metrology": {"measure_surface": str(profile.get("measure_surface", "bottom"))},
        }
        out_path = os.path.join(plans_dir, f"plan_{cid}.json")
        if not check_only:
            with open(out_path, "w", encoding="utf-8") as pf:
                json.dump(plan, pf, ensure_ascii=False, indent=2)
        built.append(out_path)

    return {"ok": len(errors) == 0, "check_only": check_only, "plans": built, "errors": errors}


def main(argv: Optional[Sequence[str]] = None) -> int:
    raw = list(argv) if argv is not None else sys.argv[1:]
    if "--self-test" in raw:
        return _self_test()

    parser = argparse.ArgumentParser(description="Expand study cases into per-case atom plans.")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_b = sub.add_parser("build")
    p_b.add_argument("--project", required=True)
    p_b.add_argument("--check", action="store_true")

    args = parser.parse_args(raw)
    res = build_plans_for_project(args.project, check_only=args.check)
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0 if res["ok"] else 2


def _self_test() -> int:
    import shutil
    import tempfile

    xml_in = '<EngineeringData><Material name="EMC_A01"><CTEPoint temp_c="25" cte_per_c="1.55e-05"/></Material></EngineeringData>'
    assert abs(read_ed_cte_xml(xml_in, "EMC_A01")[25.0] - 15.5) < 1e-4
    xml_out = write_ed_cte_xml(xml_in, "EMC_A01", {25.0: 12.2})
    assert abs(read_ed_cte_xml(xml_out, "EMC_A01")[25.0] - 12.2) < 1e-4

    td = tempfile.mkdtemp(prefix="planbuild_st_")
    try:
        specs = os.path.join(td, "01_specs")
        os.makedirs(specs, exist_ok=True)
        with open(os.path.join(specs, "profile.json"), "w", encoding="utf-8") as f:
            json.dump({"tref_c": 175.0, "body_map": {"Comp_EMC\\EMC": "EMC_A01"}}, f)
        with open(os.path.join(specs, "cases.json"), "w", encoding="utf-8") as f:
            json.dump({"cases": [{"case_id": "leg20_T25", "leg": "leg20", "temp_c": 25.0, "role": "cal_ref"}]}, f)
        res = build_plans_for_project(td, check_only=False)
        assert res["ok"] and len(res["plans"]) == 1 and os.path.isfile(res["plans"][0])
    finally:
        shutil.rmtree(td, ignore_errors=True)
    print("[PASS] planbuild self-test")
    return 0


if __name__ == "__main__":
    sys.exit(main())
