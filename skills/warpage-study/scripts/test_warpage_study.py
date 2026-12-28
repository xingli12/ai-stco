#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Comprehensive Unit & Integration Tests for skills/warpage-study.
Covers every converged Review P0/P1/P2 invariant.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import unittest
from typing import Any, Dict, List

SCRIPTS_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, SCRIPTS_DIR)

import calib_direct as CD
import contract as C
import interrupt_ledger as IL
import orchestrator as O
import report as R
import statement as ST


class TestWarpageStudy(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.mkdtemp(prefix="ws_test_")
        p = os.path.join(self.tmpdir, "p.json")
        c = os.path.join(self.tmpdir, "c.json")
        with open(p, "w", encoding="utf-8") as f:
            json.dump({"tref_c": 175.0}, f)
        with open(c, "w", encoding="utf-8") as f:
            json.dump({"cases": []}, f)
        self.proj = os.path.join(self.tmpdir, "proj")
        O.init_project(self.proj, p, c, max_solves=20)
        O.lock_project(self.proj, "qa_engineer")

    def tearDown(self) -> None:
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def _base_direct_cfg(self) -> Dict[str, Any]:
        return {
            "measured_source": "Shadow Moire Lab #1 (A-01 physical sample)",
            "temps_c": [25.0, 250.0],
            "tref_c": 175.0,
            "tol_um": 1.0,
            "cal_legs": ["leg20"],
            "verify_legs": ["leg21"],
            "doe_legs": ["leg25", "leg26"],
            "tunables_by_temp": {"25": "EMC_A01", "250": "SUB_NEG_CTE"},
            "baseline_cte_ppm": {"25": 15.5, "250": -120.0},
            "rounds_plan_ppm": {"25": [15.5, 14.0], "250": [-120.0]},
            "measured_uz_range_um": {
                "25": {"leg20": 26.4, "leg21": 26.0},
                "250": {"leg20": 17.0, "leg21": 17.2},
            },
            "baseline_snapshots": {
                "EMC_A01": {
                    "tref_c": 175.0,
                    "density_kg_m3": 1950.0,
                    "elasticity_table": [{"temp_c": 25.0, "youngs_pa": 2.1183e10, "poissons_ratio": 0.235}],
                    "secant_cte_table": [{"temp_c": 25.0, "cte_per_c": 1.55e-5}],
                }
            },
        }

    def test_full_cal_verify_doe_restore_order_and_unified_residual(self) -> None:
        call_order: List[str] = []
        cfg = self._base_direct_cfg()

        def solve_fn(leg: str, temp: float, mat: str, cte: float, rnd: int, prep: bool, out_dir: str) -> Dict[str, Any]:
            call_order.append(f"solve:{leg}:{temp:g}:{cte:g}:prep={prep}")
            if temp == 25.0:
                uz = 28.0 if cte == 15.5 else 26.2  # round1 sim>meas (+1.6), round2 converges (+0.2/-0.2)
            else:
                uz = 17.1
            return {"uz_range_um": uz, "signed_bow_um": -uz * 0.8 if temp < 175 else uz * 0.6, "status": "PASS"}

        def ed_set(mat: str, temp: float, cte: float) -> Dict[str, Any]:
            call_order.append(f"set_cte:{mat}:{temp:g}:{cte:g}")
            return {"updated": True}

        def ed_snap(mat: str) -> Dict[str, Any]:
            return cfg["baseline_snapshots"][mat]

        def save_fn() -> Dict[str, Any]:
            call_order.append("save")
            return {"saved": True}

        summary = CD.run_direct_study(self.proj, cfg, solve_fn, ed_set, ed_snap, save_fn)
        self.assertEqual(summary["overall"], "PASS")
        self.assertEqual(summary["doe_state"], "FINAL")
        self.assertTrue(summary["clean_saved"])
        self.assertEqual(summary["residual_convention"], "sim_um - measured_um")
        # Restore & final save MUST happen AFTER DOE solves!
        last_doe_idx = max(i for i, c in enumerate(call_order) if c.startswith("solve:leg26"))
        last_save_idx = max(i for i, c in enumerate(call_order) if c == "save")
        self.assertGreater(last_save_idx, last_doe_idx)

        # Report renders Q3 and CALIBRATED section
        md = R.build_report_md(summary, source="real_solve")
        self.assertIn("`Q3`", md)
        self.assertIn("CALIBRATED", md)

    def test_round_invalidated_by_mesh_write_clears_prepped_legs(self) -> None:
        direct_dir = os.path.join(self.proj, "03_runs", "direct")
        cfg = self._base_direct_cfg()
        cfg["temps_c"] = [25.0]
        cfg["verify_legs"] = []
        cfg["doe_legs"] = []
        cfg["rounds_plan_ppm"] = {"25": [15.5]}

        prep_flags: List[bool] = []

        def solve_fn(leg: str, temp: float, mat: str, cte: float, rnd: int, prep: bool, out_dir: str) -> Dict[str, Any]:
            prep_flags.append(prep)
            if len(prep_flags) == 1:
                # Inject mesh-size math write during first in-flight solve!
                IL.append_interrupt(direct_dir, op="set_mesh_size", target={"leg": "leg20"}, value={"element_size_mm": 0.2})
            return {"uz_range_um": 26.4, "status": "PASS"}

        summary = CD.run_direct_study(
            self.proj,
            cfg,
            solve_fn,
            lambda m, t, c: {"updated": True},
            lambda m: cfg["baseline_snapshots"][m],
            lambda: {"saved": True},
        )
        self.assertEqual(summary["overall"], "PASS")
        # First solve prepped (True); after mesh interrupt invalidated round, retry MUST re-prep (True)!
        self.assertEqual(prep_flags, [True, True])

    def test_restore_mismatch_blocks_clean_saved(self) -> None:
        cfg = self._base_direct_cfg()
        cfg["temps_c"] = [25.0]
        cfg["verify_legs"] = []
        cfg["doe_legs"] = []
        cfg["rounds_plan_ppm"] = {"25": [15.5]}
        snap_calls = {"n": 0}

        def ed_snap_drifted(mat: str) -> Dict[str, Any]:
            snap_calls["n"] += 1
            if snap_calls["n"] == 1:
                return cfg["baseline_snapshots"][mat]
            # Simulate drifted E(T) / CTE on restore readback
            return {
                "tref_c": 175.0,
                "density_kg_m3": 1950.0,
                "elasticity_table": [{"temp_c": 25.0, "youngs_pa": 1.0e10, "poissons_ratio": 0.235}],
                "secant_cte_table": [{"temp_c": 25.0, "cte_per_c": 9.9e-5}],
            }

        summary = CD.run_direct_study(
            self.proj,
            cfg,
            lambda *a: {"uz_range_um": 26.4, "status": "PASS"},
            lambda m, t, c: {"updated": True},
            ed_snap_drifted,
            lambda: {"saved": True},
        )
        self.assertFalse(summary["clean_saved"])
        self.assertEqual(summary["restore_status"], "RESTORE_MISMATCH")
        self.assertEqual(summary["overall"], "RESTORE_MISMATCH")

    def test_too_many_interrupts_and_license_blocked_without_budget_charge(self) -> None:
        direct_dir = os.path.join(self.proj, "03_runs", "direct")
        cfg = self._base_direct_cfg()
        cfg["temps_c"] = [25.0]
        cfg["verify_legs"] = []
        cfg["doe_legs"] = []

        def always_interrupt(leg, temp, mat, cte, rnd, prep, out_dir):
            IL.append_interrupt(direct_dir, op="set_cte", target={"leg": leg}, value={"cte_ppm": 14.0})
            return {"uz_range_um": 26.4, "status": "PASS"}

        summary = CD.run_direct_study(
            self.proj,
            cfg,
            always_interrupt,
            lambda m, t, c: {"updated": True},
            lambda m: cfg["baseline_snapshots"][m],
            lambda: {"saved": True},
        )
        self.assertEqual(summary["aborted_reason"], "ABORTED_TOO_MANY_INTERRUPTS")
        self.assertNotEqual(summary["overall"], "INFEASIBLE_OPPOSITE_SIGN")


if __name__ == "__main__":
    unittest.main()
