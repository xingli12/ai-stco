#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Project Inbox Scanner, Scaffold Generator & Measured CSV Distributor (scaffold.py).
CLI subcommands:
- scan --inbox <dir>
- init --inbox <dir> --project <dir> [--tref-c 175]
- dist --project <dir> --measured-csv <csv> (distributes leg,temp_c,measured_um into direct_profile.json)
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import re
import sys
from typing import Any, Dict, List, Optional, Sequence

_LEG_RE = re.compile(r"(leg\d+)", re.IGNORECASE)


def scan_inbox(inbox_dir: str) -> Dict[str, Any]:
    root = os.path.abspath(inbox_dir)
    anf_files: List[str] = []
    scdoc_files: List[str] = []
    leg_candidates: Dict[str, Dict[str, str]] = {}

    if os.path.isdir(root):
        for dirpath, _, filenames in os.walk(root):
            for fn in sorted(filenames):
                full = os.path.join(dirpath, fn)
                low = fn.lower()
                m = _LEG_RE.search(fn)
                leg_key = m.group(1).lower() if m else None
                if low.endswith(".anf"):
                    anf_files.append(full)
                    if leg_key:
                        leg_candidates.setdefault(leg_key, {})["anf_path"] = full
                elif low.endswith(".scdoc"):
                    scdoc_files.append(full)
                    if leg_key:
                        leg_candidates.setdefault(leg_key, {})["scdoc_path"] = full

    return {
        "inbox_dir": root,
        "anf_files": anf_files,
        "scdoc_files": scdoc_files,
        "leg_candidates": leg_candidates,
    }


def scaffold_project(inbox_dir: str, project_dir: str, tref_c: float = 175.0) -> Dict[str, Any]:
    """Generate 00_input/01_specs/02_state/03_runs skeleton & starter spec JSONs from inbox."""
    scan = scan_inbox(inbox_dir)
    proj = os.path.abspath(project_dir)
    for sub in ("00_input", "01_specs", "02_state", "03_runs"):
        os.makedirs(os.path.join(proj, sub), exist_ok=True)

    legs = sorted(scan["leg_candidates"].keys())
    cases = []
    system_map: Dict[str, str] = {}
    for idx, lg in enumerate(legs):
        info = scan["leg_candidates"][lg]
        system_map[lg] = "SYS" if idx == 0 else f"SYS {idx}"
        cases.append({
            "case_id": f"{lg}_T25",
            "leg": lg,
            "temp_c": 25.0,
            "role": "cal_ref" if idx < 2 else "doe",
            "anf_path": info.get("anf_path"),
            "scdoc_path": info.get("scdoc_path"),
        })

    specs = os.path.join(proj, "01_specs")
    profile = {
        "tref_c": float(tref_c),
        "measured_source": "",
        "input_files": scan["anf_files"] + scan["scdoc_files"],
        "materials": [],
        "body_map": {},
    }
    direct_profile = {
        "tref_c": float(tref_c),
        "system_map": system_map,
        "cal_legs": legs[:2],
        "doe_legs": legs[2:],
        "measured_uz_range_um": {},
    }
    with open(os.path.join(specs, "profile.json"), "w", encoding="utf-8") as f:
        json.dump(profile, f, ensure_ascii=False, indent=2)
    with open(os.path.join(specs, "cases.json"), "w", encoding="utf-8") as f:
        json.dump({"cases": cases}, f, ensure_ascii=False, indent=2)
    with open(os.path.join(specs, "direct_profile.json"), "w", encoding="utf-8") as f:
        json.dump(direct_profile, f, ensure_ascii=False, indent=2)

    return {"project_dir": proj, "legs": legs, "case_count": len(cases), "scan": scan}


def distribute_measured_csv(measured_csv: str, project_dir: str) -> Dict[str, Any]:
    """Read measured.csv (columns: leg,temp_c,measured_um) and update 01_specs/direct_profile.json."""
    dp_path = os.path.join(os.path.abspath(project_dir), "01_specs", "direct_profile.json")
    if not os.path.isfile(dp_path):
        raise FileNotFoundError(f"Missing direct_profile.json: {dp_path}")
    with open(dp_path, "r", encoding="utf-8") as f:
        dp = json.load(f)

    meas_map: Dict[str, Dict[str, float]] = dict(dp.get("measured_uz_range_um") or {})
    rows_applied = 0
    with open(measured_csv, "r", encoding="utf-8-sig") as cf:
        reader = csv.DictReader(cf)
        for row in reader:
            leg = str(row.get("leg") or "").strip()
            t_raw = row.get("temp_c")
            m_raw = row.get("measured_um")
            if not leg or t_raw is None or m_raw is None:
                continue
            t_key = f"{float(t_raw):g}"
            meas_map.setdefault(t_key, {})[leg] = float(m_raw)
            rows_applied += 1

    dp["measured_uz_range_um"] = meas_map
    with open(dp_path, "w", encoding="utf-8") as f:
        json.dump(dp, f, ensure_ascii=False, indent=2)
    return {"direct_profile": dp_path, "rows_applied": rows_applied, "measured_uz_range_um": meas_map}


def main(argv: Optional[Sequence[str]] = None) -> int:
    raw = list(argv) if argv is not None else sys.argv[1:]
    if "--self-test" in raw:
        return _self_test()

    parser = argparse.ArgumentParser(description="warpage-study project scaffold & measured CSV distributor.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_sc = sub.add_parser("scan")
    p_sc.add_argument("--inbox", required=True)

    p_in = sub.add_parser("init")
    p_in.add_argument("--inbox", required=True)
    p_in.add_argument("--project", required=True)
    p_in.add_argument("--tref-c", type=float, default=175.0)

    p_ds = sub.add_parser("dist")
    p_ds.add_argument("--project", required=True)
    p_ds.add_argument("--measured-csv", required=True)

    args = parser.parse_args(raw)
    if args.cmd == "scan":
        out = scan_inbox(args.inbox)
    elif args.cmd == "init":
        out = scaffold_project(args.inbox, args.project, tref_c=args.tref_c)
    elif args.cmd == "dist":
        out = distribute_measured_csv(args.measured_csv, args.project)
    else:
        raise ValueError(args.cmd)
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


def _self_test() -> int:
    import shutil
    import tempfile

    td = tempfile.mkdtemp(prefix="scaffold_st_")
    try:
        inbox = os.path.join(td, "inbox")
        os.makedirs(inbox, exist_ok=True)
        for fn in ("leg20_trace.anf", "leg20_pkg.scdoc", "leg25_trace.anf"):
            with open(os.path.join(inbox, fn), "w", encoding="utf-8") as f:
                f.write("MOCK")
        proj = os.path.join(td, "proj")
        res = scaffold_project(inbox, proj)
        assert res["case_count"] == 2
        assert os.path.isfile(os.path.join(proj, "01_specs", "direct_profile.json"))

        mcsv = os.path.join(td, "measured.csv")
        with open(mcsv, "w", encoding="utf-8", newline="") as cf:
            cf.write("leg,temp_c,measured_um\nleg20,25,26.4\nleg20,250,17.0\n")
        dres = distribute_measured_csv(mcsv, proj)
        assert dres["rows_applied"] == 2
        assert abs(dres["measured_uz_range_um"]["25"]["leg20"] - 26.4) < 1e-6
    finally:
        shutil.rmtree(td, ignore_errors=True)
    print("[PASS] scaffold self-test")
    return 0


if __name__ == "__main__":
    sys.exit(main())
