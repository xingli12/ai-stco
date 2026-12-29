#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Per-Temperature Calibration Rounds Ledger & Diagnosis Card CLI (rounds.py).
Bridges calibration_fit.py (linear/quadratic fit & diagnosis) with persistent
per-temperature round history in <project>/02_state/calib_rounds.json.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
from typing import Any, Dict, List, Optional, Sequence

SCRIPTS_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, SCRIPTS_DIR)

import calibration_fit as CF


def rounds_file(project_dir: str) -> str:
    return os.path.join(os.path.abspath(project_dir), "02_state", "calib_rounds.json")


def load_rounds(project_dir: str) -> Dict[str, List[Dict[str, Any]]]:
    p = rounds_file(project_dir)
    if not os.path.isfile(p):
        return {}
    with open(p, "r", encoding="utf-8") as f:
        data = json.load(f)
    return data if isinstance(data, dict) else {}


def save_rounds(project_dir: str, data: Dict[str, List[Dict[str, Any]]]) -> str:
    p = rounds_file(project_dir)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    return p


def add_round(
    project_dir: str,
    temp_c: float,
    cte_ppm: float,
    sim_um: float,
    measured_um: float,
    leg: str = "cal_ref",
    source: str = "real_solve",
    note: str = "",
) -> Dict[str, Any]:
    data = load_rounds(project_dir)
    tkey = str(int(round(float(temp_c))))
    rows = data.setdefault(tkey, [])
    rec = {
        "round": len(rows) + 1,
        "timestamp_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "temp_c": float(temp_c),
        "leg": str(leg),
        "cte_ppm": float(cte_ppm),
        "sim_um": float(sim_um),
        "measured_um": float(measured_um),
        "residual_um": round(float(sim_um) - float(measured_um), 4),
        "source": str(source),
        "note": str(note),
    }
    rows.append(rec)
    save_rounds(project_dir, data)
    return rec


def diagnose_temp(
    project_dir: str,
    temp_c: float,
    tol_um: float = 2.0,
    bounds_ppm: tuple[float, float] = (3.0, 80.0),
    out_card_path: Optional[str] = None,
) -> Dict[str, Any]:
    data = load_rounds(project_dir)
    tkey = str(int(round(float(temp_c))))
    rows = data.get(tkey) or []
    if not rows:
        return {"temp_c": temp_c, "status": "NO_ROUNDS", "note": "No calibration rounds recorded yet."}

    measured = float(rows[-1]["measured_um"])
    points = [(float(r["cte_ppm"]), float(r["sim_um"])) for r in rows]
    diag = CF.diagnose_and_suggest_next_cte(
        points=points,
        measured_um=measured,
        tol_um=tol_um,
        cte_bounds_ppm=bounds_ppm,
    )
    # Zero-sensitivity explicit guidance: remind user/agent to verify WB-side Model.Refresh()
    sens = diag.get("slope_um_per_ppm")
    if sens is not None and abs(float(sens)) < 1e-4:
        diag["refresh_warning"] = (
            "Zero sensitivity detected (dW/dCTE ~ 0). Check whether WB-side Model.Refresh() "
            "was executed after ED CTE mutation (NEVER use Model.RefreshMaterials())."
        )
    card_txt = CF.render_diagnosis_card(diag, temp_c=float(temp_c), tol_um=tol_um)
    if diag.get("refresh_warning"):
        card_txt += f"\nWARNING: {diag['refresh_warning']}\n"
    card_path = out_card_path or os.path.join(os.path.abspath(project_dir), "02_state", f"diagnosis_card_T{tkey}C.txt")
    os.makedirs(os.path.dirname(card_path), exist_ok=True)
    with open(card_path, "w", encoding="utf-8") as cf:
        cf.write(card_txt)
    diag["diagnosis_card_path"] = card_path
    return diag


def main(argv: Optional[Sequence[str]] = None) -> int:
    raw = list(argv) if argv is not None else sys.argv[1:]
    if "--self-test" in raw:
        return _self_test()

    parser = argparse.ArgumentParser(description="Per-temperature calibration rounds ledger CLI.")
    parser.add_argument("--project", required=True)
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_add = sub.add_parser("add")
    p_add.add_argument("--temp", type=float, required=True)
    p_add.add_argument("--cte-ppm", type=float, required=True)
    p_add.add_argument("--sim", type=float, required=True)
    p_add.add_argument("--measured", type=float, required=True)
    p_add.add_argument("--leg", default="cal_ref")
    p_add.add_argument("--source", default="real_solve")
    p_add.add_argument("--note", default="")

    sub.add_parser("list")

    p_diag = sub.add_parser("diagnose")
    p_diag.add_argument("--temp", type=float, required=True)
    p_diag.add_argument("--tol-um", type=float, default=2.0)

    args = parser.parse_args(raw)
    if args.cmd == "add":
        out = add_round(args.project, args.temp, args.cte_ppm, args.sim, args.measured, args.leg, args.source, args.note)
    elif args.cmd == "list":
        out = load_rounds(args.project)
    elif args.cmd == "diagnose":
        out = diagnose_temp(args.project, args.temp, tol_um=args.tol_um)
    else:
        raise ValueError(args.cmd)
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


def _self_test() -> int:
    import shutil
    import tempfile

    td = tempfile.mkdtemp(prefix="rounds_st_")
    try:
        add_round(td, 25.0, 15.5, 31.0, 26.4)
        add_round(td, 25.0, 12.0, 26.8, 26.4)
        diag = diagnose_temp(td, 25.0, tol_um=1.0)
        assert os.path.isfile(diag["diagnosis_card_path"])
        assert diag["status"] in ("PASS", "FEASIBLE", "MARGINAL", "HOLD", "MODEL_REVIEW", "INFEASIBLE")
    finally:
        shutil.rmtree(td, ignore_errors=True)
    print("[PASS] rounds self-test")
    return 0


if __name__ == "__main__":
    sys.exit(main())
