#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Zero-Dependency Offline Quadratic Surface Fit CLI (fit_surface.py).
Reads surface_nodes.json or CSV (x_mm,y_mm,z_mm,uz_um) and fits:
    uz(x, y) = A*x^2 + B*y^2 + C*x*y + D*x + E*y + F
Outputs coefficients, R^2, RMS residual (um), and curvature sign.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import sys
from typing import Any, Dict, List, Optional, Sequence

SCRIPTS_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, SCRIPTS_DIR)

import metrics_atoms as M


def load_nodes_file(path: str) -> List[List[float]]:
    if path.lower().endswith(".json"):
        with open(path, "r", encoding="utf-8") as f:
            doc = json.load(f)
        return doc.get("nodes") if isinstance(doc, dict) else doc
    nodes: List[List[float]] = []
    with open(path, "r", encoding="utf-8") as f:
        reader = csv.reader(f)
        for row in reader:
            if not row or len(row) < 4:
                continue
            try:
                nodes.append([float(row[0]), float(row[1]), float(row[2]), float(row[3])])
            except ValueError:
                continue
    return nodes


def main(argv: Optional[Sequence[str]] = None) -> int:
    raw = list(argv) if argv is not None else sys.argv[1:]
    if "--self-test" in raw:
        return _self_test()

    parser = argparse.ArgumentParser(description="Fit bivariate quadratic warpage surface (pure stdlib).")
    parser.add_argument("--input", required=True, help="surface_nodes.json or CSV file.")
    parser.add_argument("--out", default=None, help="Optional output fit.json path.")
    args = parser.parse_args(raw)

    nodes = load_nodes_file(args.input)
    res = M.fit_warpage_surface(nodes)
    if args.out:
        os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
        with open(args.out, "w", encoding="utf-8") as f:
            json.dump(res, f, ensure_ascii=False, indent=2)
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


def _self_test() -> int:
    # Exact synthetic quadratic surface: uz = 0.8*x^2 + 0.6*y^2 - 0.1*x*y + 0.2*x - 0.3*y + 5.0
    pts = []
    for ix in range(6):
        for iy in range(6):
            x, y = float(ix), float(iy)
            uz = 0.8 * x * x + 0.6 * y * y - 0.1 * x * y + 0.2 * x - 0.3 * y + 5.0
            pts.append([x, y, 0.0, uz])
    fit = M.fit_warpage_surface(pts)
    assert abs(fit["coeffs"]["A"] - 0.8) < 1e-6
    assert abs(fit["coeffs"]["B"] - 0.6) < 1e-6
    assert abs(fit["coeffs"]["C"] + 0.1) < 1e-6
    assert fit["r2"] == 1.0 and fit["rms_um"] < 1e-6
    assert fit["curvature_sign"] == "smile"
    print("[PASS] fit_surface self-test")
    return 0


if __name__ == "__main__":
    sys.exit(main())
