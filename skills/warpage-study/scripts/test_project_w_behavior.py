#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Project W Behavioral Fixture — Round 2 (A1-F15).
Zero-license deterministic offline tests covering real-world day-1/day-2 behaviors:
  A1: 5-column temperature-dependent Secant CTE table preservation
  A2: Temperature-dependent E(T) / nu(T) softening curve round-trip
  A3: Extreme negative CTE (-160 ppm/C) & near-zero (-0.5 ppm/C) boundary checks
  B4: Mid-run manual GUI CTE edit detection + adoption (without clearing prepped_legs)
  B5: Mesh invalidation cascade (clears prepped_legs -> next round re-runs mesh)
  B6: Mid-run budget exhaustion (BUDGET_EXHAUSTED intermediate summary + retained solves)
  C7: Irregular real-world body names + exact MISMATCH reporting
  C8: trace_material / trace_discretization / trace_scope_all_bodies penetration
  D9: Deep report.py Markdown assertions (ppm/C & 1/C, 3 groups, Q0-Q4, §3.5, CSV cols, HTML link, REAL)
  D10: Diverse Shadow Moire synthetic measured values + anti-circular evidence_check
  E11: Large-scale synthetic surface_nodes / mesh_3d stress (50k nodes, 30k faces -> default full embed, explicit max_faces fallback)
  F12: Round-1 immediate convergence stops early (budget consumed=1)
  F13: Dual-leg opposite-sign residuals -> INFEASIBLE_OPPOSITE_SIGN stops iteration
  F14: Realistic CTE->UZ sensitivity (2-5 um/ppm/C) requiring >=2 rounds to converge
  F15: Clear field-named errors on 4 bad configs (no bare KeyError/TypeError)
"""

from __future__ import annotations

import csv
import json
import math
import os
import shutil
import sys
import tempfile
import time
import unittest
from typing import Any, Dict, List

SCRIPTS_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, SCRIPTS_DIR)

import calib_direct as CD
import calibration_fit as CF
import contract as C
import orchestrator as O
import phases as PH
import report as R

# Optional sibling imports (soft-guarded so standalone warpage-study stays rc=0)
_REPO_ROOT = C.resolve_repo_root()
_ATOMS_DIR = os.path.join(_REPO_ROOT, "skills", "warpage-atoms", "scripts")
_TUNE_DIR = os.path.join(_REPO_ROOT, "skills", "warpage-tune", "scripts")
for _d in (_ATOMS_DIR, _TUNE_DIR):
    if os.path.isdir(_d) and _d not in sys.path:
        sys.path.insert(0, _d)

try:
    import metrics_atoms as MA
    import slot_bundler as SB
    import viewer_3d as V3D
    import warpage_pipeline as WP
except ImportError:
    MA = None  # type: ignore[assignment]
    SB = None  # type: ignore[assignment]
    V3D = None  # type: ignore[assignment]
    WP = None  # type: ignore[assignment]

try:
    import interrupt_ledger as IL
    import mock_bridge as MB
except ImportError:
    IL = None  # type: ignore[assignment]
    MB = None  # type: ignore[assignment]


class TestProjectWBehaviorRound2(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.mkdtemp(prefix="proj_w_beh_")
        self.proj = os.path.join(self.tmpdir, "project_w")
        p_path = os.path.join(self.tmpdir, "profile.json")
        c_path = os.path.join(self.tmpdir, "cases.json")
        with open(p_path, "w", encoding="utf-8") as f:
            json.dump(
                {
                    "tref_c": 175.0,
                    "measured_source": "Shadow Moire 15-sample median (Lab W)",
                    "input_files": [],
                    "materials": [{"material_name": "MOLD_COMP"}, {"material_name": "NEG_CTE_MAT"}],
                },
                f,
            )
        with open(c_path, "w", encoding="utf-8") as f:
            json.dump({"cases": []}, f)
        O.init_project(self.proj, p_path, c_path, max_solves=30)
        O.lock_project(self.proj, "proj_w_beh_qa")

    def tearDown(self) -> None:
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    # ------------------------------------------------------------------
    # A1 / A2 / A3: Multi-column CTE table, E(T)/nu(T) curves, extreme negative CTE
    # ------------------------------------------------------------------
    def test_A1_A2_A3_material_temp_curves_and_extreme_cte(self) -> None:
        temps = [25.0, 30.0, 175.0, 250.0, 260.0]
        init_e = [2.0e10, 1.95e10, 8.0e9, 1.2e9, 0.5e9]
        init_nu = [0.23, 0.235, 0.30, 0.38, 0.40]
        init_cte_per_c = [14.0e-6, 15.0e-6, 22.0e-6, 40.0e-6, 42.0e-6]

        class _MultiTempEDMock:
            def __init__(self) -> None:
                self.mats: Dict[str, Dict[str, Any]] = {}

            def ed_upsert_material(
                self,
                material_name: str,
                density_kg_m3: float,
                tref_c: float,
                temps_c: List[float],
                youngs_modulus_pa: List[float],
                poissons_ratio: List[float],
                secant_cte_per_c: List[float],
            ) -> Dict[str, Any]:
                self.mats[material_name] = {
                    "material_name": material_name,
                    "density_kg_m3": float(density_kg_m3),
                    "tref_c": float(tref_c),
                    "elasticity_table": [
                        {"temp_c": float(t), "youngs_pa": float(e), "poissons_ratio": float(nu)}
                        for t, e, nu in zip(temps_c, youngs_modulus_pa, poissons_ratio)
                    ],
                    "secant_cte_table": [
                        {"temp_c": float(t), "cte_per_c": float(c)}
                        for t, c in zip(temps_c, secant_cte_per_c)
                    ],
                }
                return self.ed_get_material_snapshot(material_name)

            def ed_get_material_snapshot(self, material_name: str) -> Dict[str, Any]:
                return json.loads(json.dumps(self.mats[material_name]))

            def ed_set_cte_point(self, material_name: str, temp_c: float, cte_per_c: float) -> Dict[str, Any]:
                for row in self.mats[material_name]["secant_cte_table"]:
                    if abs(float(row["temp_c"]) - float(temp_c)) < 1e-6:
                        row["cte_per_c"] = float(cte_per_c)
                        return {"updated": True, "temp_c": float(temp_c), "cte_per_c": float(cte_per_c)}
                raise KeyError(f"Temp {temp_c} not found")

        br = _MultiTempEDMock()
        # A2: upsert 5-column E(T)/nu(T)/CTE(T) curve
        br.ed_upsert_material(
            material_name="MOLD_COMP",
            density_kg_m3=1950.0,
            tref_c=175.0,
            temps_c=temps,
            youngs_modulus_pa=init_e,
            poissons_ratio=init_nu,
            secant_cte_per_c=init_cte_per_c,
        )
        snap0 = br.ed_get_material_snapshot("MOLD_COMP")
        self.assertEqual(len(snap0["secant_cte_table"]), 5)
        self.assertEqual(len(snap0["elasticity_table"]), 5)
        self.assertAlmostEqual(snap0["elasticity_table"][0]["youngs_pa"], 2.0e10)
        self.assertAlmostEqual(snap0["elasticity_table"][-1]["youngs_pa"], 0.5e9)
        self.assertAlmostEqual(snap0["elasticity_table"][-1]["poissons_ratio"], 0.40)

        # A1: modify ONLY 30C column across 3 rounds -> other 4 columns MUST stay untouched
        for cte_ppm in (16.2, 13.8, 12.5):
            br.ed_set_cte_point("MOLD_COMP", 30.0, cte_ppm * 1e-6)
        snap1 = br.ed_get_material_snapshot("MOLD_COMP")
        by_t0 = {float(r["temp_c"]): float(r["cte_per_c"]) for r in snap0["secant_cte_table"]}
        by_t1 = {float(r["temp_c"]): float(r["cte_per_c"]) for r in snap1["secant_cte_table"]}
        for t in (25.0, 175.0, 250.0, 260.0):
            self.assertAlmostEqual(by_t1[t], by_t0[t], places=12, msg=f"Column {t}C drifted!")
        self.assertAlmostEqual(by_t1[30.0], 12.5e-6, places=12)

        # A3: extreme negative CTE (-160 ppm/C) and near-zero (-0.5 ppm/C)
        br.ed_upsert_material(
            material_name="NEG_CTE_MAT",
            density_kg_m3=2100.0,
            tref_c=175.0,
            temps_c=temps,
            youngs_modulus_pa=[1.5e10] * 5,
            poissons_ratio=[0.25] * 5,
            secant_cte_per_c=[-80.0e-6] * 5,
        )
        for ext_ppm in (-160.0, -0.5):
            br.ed_set_cte_point("NEG_CTE_MAT", 260.0, ext_ppm * 1e-6)
            sn = br.ed_get_material_snapshot("NEG_CTE_MAT")
            val_260 = {float(r["temp_c"]): float(r["cte_per_c"]) for r in sn["secant_cte_table"]}[260.0]
            self.assertAlmostEqual(val_260, ext_ppm * 1e-6, places=12)

    # ------------------------------------------------------------------
    # B4: Manual GUI CTE edit mid-run -> detect & adopt user value (keep prepped_legs)
    # ------------------------------------------------------------------
    def test_B4_gui_edit_adopted_without_clearing_prepped_legs(self) -> None:
        direct_dir = os.path.join(self.proj, "03_runs", "direct")
        os.makedirs(direct_dir, exist_ok=True)
        cte_holder = {"val": 18.0}
        seen_ctes: List[float] = []
        prep_flags: List[bool] = []
        gui_edited = {"done": False}

        def _snap(mat: str) -> Dict[str, Any]:
            return {
                "tref_c": 175.0,
                "density_kg_m3": 1950.0,
                "elasticity_table": [{"temp_c": 30.0, "youngs_pa": 2.0e10, "poissons_ratio": 0.24}],
                "secant_cte_table": [{"temp_c": 30.0, "cte_per_c": cte_holder["val"] * 1e-6}],
            }

        def _set_cte(mat: str, temp_c: float, cte_ppm: float) -> Dict[str, Any]:
            cte_holder["val"] = float(cte_ppm)
            return {"updated": True}

        def _solve(leg: str, temp_c: float, mat: str, cte_ppm: float, rnd: int, prep: bool, out_dir: str) -> Dict[str, Any]:
            seen_ctes.append(float(cte_ppm))
            prep_flags.append(bool(prep))
            if not gui_edited["done"]:
                # Inject a pause_request + simulate manual GUI edit to 15.0 ppm before next checkpoint
                with open(os.path.join(direct_dir, "pause_request"), "w", encoding="utf-8") as pq:
                    json.dump({"stop_at": "next"}, pq)
            return {"status": "PASS", "uz_range_um": 20.0 + 1.5 * float(cte_ppm), "signed_bow_um": -30.0}

        def _wait_and_edit() -> None:
            if not gui_edited["done"]:
                gui_edited["done"] = True
                cte_holder["val"] = 15.0  # User edits ED GUI manually
                pr = os.path.join(direct_dir, "pause_request")
                if os.path.isfile(pr):
                    os.remove(pr)

        cfg = {
            "measured_source": "Shadow Moire (Lab W)",
            "temps_c": [30.0],
            "tref_c": 175.0,
            "tol_um": 1.0,
            "cal_legs": ["leg_039"],
            "tunables_by_temp": {"30": "MOLD_COMP"},
            "baseline_cte_ppm": {"30": 18.0},
            "rounds_plan_ppm": {"30": [18.0, 12.0]},
            "measured_uz_range_um": {"30": {"leg_039": 42.5}},  # exact hit at user-edited 15.0 ppm
        }
        # Test direct pause_checkpoint_gate adoption & ledger recording
        # First snapshot baseline inside pause gate by simulating pause_request -> edit -> confirm
        with open(os.path.join(direct_dir, "pause_request"), "w", encoding="utf-8") as pq:
            json.dump({"stop_at": "round-start"}, pq)

        inv_caught = None
        try:
            CD.pause_checkpoint_gate(
                direct_dir=direct_dir,
                label="round-start",
                tracked_materials=["MOLD_COMP"],
                ed_snapshot_fn=_snap,
                ed_refresh_fn=lambda: None,
                confirm_fn=lambda _diffs: True,
                wait_fn=_wait_and_edit,
                in_flight=True,
            )
        except CD.RoundInvalidated as ri:
            inv_caught = ri
        self.assertIsNotNone(inv_caught)
        self.assertEqual(inv_caught.source, "gui_edit")
        self.assertIn("cte", inv_caught.scopes)
        self.assertNotIn("mesh", inv_caught.scopes)
        # prepped_legs MUST stay intact on cte-only invalidation
        prepped = {"leg_039"}
        CD._apply_invalidation_to_prepped_legs(prepped, inv_caught.scopes, inv_caught.legs, ["leg_039"])
        self.assertIn("leg_039", prepped)
        # interrupts.jsonl records source=gui_edit
        led = os.path.join(direct_dir, "interrupts.jsonl")
        self.assertTrue(os.path.isfile(led))
        with open(led, encoding="utf-8") as lf:
            rows = [json.loads(ln) for ln in lf if ln.strip()]
        self.assertTrue(any(r.get("source") == "gui_edit" for r in rows))

    # ------------------------------------------------------------------
    # B5: mesh invalidation cascade clears prepped_legs -> re-runs mesh
    # ------------------------------------------------------------------
    def test_B5_mesh_invalidation_clears_prepped_legs(self) -> None:
        direct_dir = os.path.join(self.proj, "03_runs", "direct")
        os.makedirs(direct_dir, exist_ok=True)
        if IL is not None:
            IL.append_interrupt(
                direct_dir,
                op="set_mesh_size",
                target={"leg": "leg_039"},
                value={"element_size_mm": 0.04},
                applied_to_bridge=True,
                source="attach",
            )
        else:
            with open(os.path.join(direct_dir, "interrupts.jsonl"), "w", encoding="utf-8") as f:
                f.write(
                    json.dumps({
                        "seq": 1,
                        "op": "set_mesh_size",
                        "target": {"leg": "leg_039"},
                        "value": {"element_size_mm": 0.04},
                        "is_math_write": True,
                        "invalidation_scope": "mesh",
                        "applied_to_bridge": True,
                        "source": "attach",
                    })
                    + "\n"
                )
        prepped = {"leg_039", "leg_042"}
        cursor = {"seq": 0}
        inv = None
        try:
            CD._consume_interrupts_for_round(direct_dir, cursor, in_flight=True)
        except CD.RoundInvalidated as ri:
            inv = ri
        self.assertIsNotNone(inv)
        self.assertIn("mesh", inv.scopes)
        CD._apply_invalidation_to_prepped_legs(prepped, inv.scopes, inv.legs, ["leg_039", "leg_042"])
        self.assertNotIn("leg_039", prepped)
        self.assertIn("leg_042", prepped)

    # ------------------------------------------------------------------
    # B6: Mid-run budget exhaustion retains completed solves & writes budget_exhausted.json
    # ------------------------------------------------------------------
    def test_B6_budget_exhausted_retains_completed_solves(self) -> None:
        b_proj = os.path.join(self.tmpdir, "proj_budget")
        p_path = os.path.join(self.tmpdir, "bp.json")
        c_path = os.path.join(self.tmpdir, "bc.json")
        with open(p_path, "w", encoding="utf-8") as f:
            json.dump({"tref_c": 175.0, "measured_source": "Shadow Moire", "input_files": [], "materials": []}, f)
        with open(c_path, "w", encoding="utf-8") as f:
            json.dump({"cases": []}, f)
        O.init_project(b_proj, p_path, c_path, max_solves=4)
        O.lock_project(b_proj, "qa")

        calls = [0]

        def _solve(leg: str, temp_c: float, mat: str, cte_ppm: float, rnd: int, prep: bool, out_dir: str) -> Dict[str, Any]:
            calls[0] += 1
            return {"status": "PASS", "uz_range_um": 30.0 + float(cte_ppm)}

        cfg = {
            "measured_source": "Shadow Moire (Lab W)",
            "temps_c": [30.0],
            "tref_c": 175.0,
            "tol_um": 0.1,
            "cal_legs": ["leg_039"],
            "tunables_by_temp": {"30": "MOLD_COMP"},
            "baseline_cte_ppm": {"30": 15.0},
            "rounds_plan_ppm": {"30": [11.0, 12.0, 13.0, 14.0, 15.0, 16.0]},
            "measured_uz_range_um": {"30": {"leg_039": 99.0}},
        }
        summary = CD.run_direct_study(
            project_dir=b_proj,
            direct_cfg=cfg,
            solve_fn=_solve,
            ed_set_cte_fn=lambda *_: {"updated": True},
            ed_snapshot_fn=lambda *_: {"tref_c": 175.0, "secant_cte_table": [{"temp_c": 30.0, "cte_per_c": 15.0e-6}]},
            save_project_fn=lambda: {"saved": True},
        )
        self.assertIn("BUDGET_EXHAUSTED", summary["overall"])
        self.assertEqual(calls[0], 4)
        self.assertTrue(os.path.isfile(os.path.join(b_proj, "03_runs", "direct", "budget_exhausted.json")))
        with open(os.path.join(b_proj, "03_runs", "direct", "resume_state.json"), encoding="utf-8") as rf:
            resume_st = json.load(rf)
        self.assertEqual(len(resume_st["solves"]), 4)

    # ------------------------------------------------------------------
    # C7: Irregular real-world body names + exact MISMATCH reporting
    # ------------------------------------------------------------------
    def test_C7_irregular_body_names_and_exact_mismatch(self) -> None:
        bm = {
            "Sub Core 1": "SUB_CORE",
            "SUBSTRATE_CU_2": "Copper",
            "BODY_007_Die": "SI_DIE",
            "MoldCap": "",  # deliberate unmapped body
            "Bad_Body": "Structural Steel",  # deliberate forbidden fallback
        }
        ok, errs = PH.material_audit([{"material_name": "SUB_CORE"}], bm)
        self.assertFalse(ok)
        self.assertTrue(any("MoldCap" in e for e in errs), errs)
        self.assertTrue(any("Bad_Body" in e for e in errs), errs)
        self.assertFalse(any("SUBSTRATE_CU_2" in e for e in errs), errs)

    # ------------------------------------------------------------------
    # C8: trace_material / trace_discretization / trace_scope_all_bodies penetration
    # ------------------------------------------------------------------
    def test_C8_trace_params_penetration(self) -> None:
        if SB is None or WP is None:
            return
        plan = WP.load_default_plan()
        plan["materials"]["trace_material"] = "Copper"
        plan["trace"] = {"trace_discretization": "fine", "trace_scope_all_bodies": True}
        code = SB.bundle_mech_slot("import_trace", plan, os.path.join(self.tmpdir, "it_c8.json"))
        self.assertIn("Copper", code)
        self.assertIn("fine", code)
        self.assertIn("trace_material", code)
        self.assertIn("trace_discretization", code)
        self.assertIn("trace_scope_all_bodies", code)
        self.assertIn("trace_config_applied", code)

    # ------------------------------------------------------------------
    # D9 / D10: Deep report assertions + diverse synthetic Shadow Moire values
    # ------------------------------------------------------------------
    def test_D9_D10_report_deep_fields_and_diverse_measured(self) -> None:
        # D10: opposite-sign/diverse measured values with clean Shadow Moire source
        ok_ev, _ = PH.evidence_check("Shadow Moire 15-sample |warpage| median (Lab W)", 45.0)
        self.assertTrue(ok_ev)
        ok_bad, _ = PH.evidence_check("simulated_result.json", 45.0)
        self.assertFalse(ok_bad)

        # D9: real_solve report asserts all required tokens
        summary = {
            "overall": "PASS",
            "doe_state": "FINAL",
            "data_status": "REAL",
            "measured_source": "Shadow Moire 15-sample median (Lab W)",
            "clean_saved": True,
            "restore_status": "OK",
            "temps": {
                "30": {"material": "MOLD_COMP", "final_cte_ppm": 12.5, "verdict": "CONVERGED"},
                "260": {"material": "NEG_CTE_MAT", "final_cte_ppm": -95.0, "verdict": "CONVERGED"},
            },
            "doe_rows": [
                {"leg": "leg_cal", "temp_c": 30.0, "uz_range_um": 38.0, "signed_bow_um": -31.0, "calibration_group": "CALIBRATED", "forced": False, "visual_artifacts": {"html_3d": "C:/runs/leg_cal/warpage_3d.html"}},
                {"leg": "leg_frc", "temp_c": 30.0, "uz_range_um": 41.0, "signed_bow_um": -33.0, "calibration_group": "FORCED_BY_USER", "forced": True},
                {"leg": "leg_unc", "temp_c": 30.0, "uz_range_um": 44.0, "signed_bow_um": -35.0, "calibration_group": "UNCALIBRATED", "forced": False},
            ],
        }
        md = R.build_report_md(summary, source="real_solve")
        self.assertIn("12.5000 ppm/℃", md)
        self.assertIn("1.250000e-05", md)
        self.assertIn("1/℃", md)
        self.assertIn("CALIBRATED", md)
        self.assertIn("FORCED_BY_USER", md)
        self.assertIn("UNCALIBRATED", md)
        self.assertIn("§3.5 直写标定与数据状态", md)
        self.assertIn("REAL", md)
        self.assertIn("Q0", md)
        self.assertIn("Q3", md)
        self.assertIn("warpage_3d.html", md)

    # ------------------------------------------------------------------
    # E11: Large-scale synthetic surface_nodes / mesh_3d stress (50k nodes, 30k faces)
    # ------------------------------------------------------------------
    def test_E11_large_mesh_stress_and_downsampling(self) -> None:
        if MA is None or V3D is None:
            return
        nx, ny = 224, 224  # 50,176 nodes
        nodes = [[ix * 0.03, iy * 0.03, 0.0, 20.0 - 0.0002 * (ix * ix + iy * iy)] for ix in range(nx) for iy in range(ny)]
        t0 = time.time()
        sm = MA.compute_surface_metrics(nodes, quarter_symmetry=True, nominal_xy_mm=(6.7, 6.7))
        dt_metrics = time.time() - t0
        self.assertLess(dt_metrics, 2.5)
        self.assertGreater(sm["uz_range_um"], 1.0)

        fit = MA.fit_warpage_surface(nodes[::10])  # 5k subsample for fast stdlib Gaussian elimination
        self.assertFalse(math.isnan(fit["r2"]))
        self.assertGreater(fit["r2"], 0.99)

        # Build 30,000-face mesh:
        # 1) Default max_faces (>= 2,000,000) embeds all 30,000 faces intact (no 25k truncation)
        nodes3d = [[nd[0], nd[1], 0.0, 0.0, 0.0, nd[3]] for nd in nodes[:30005]]
        faces3d = [{"body_idx": 0, "nodes": [i, i + 1, i + 2], "on_measure": 1 if (i % 2 == 0) else 0} for i in range(30000)]
        mesh3d = {"quarter_symmetry": True, "measure_surface": "bottom", "bodies": ["Sub"], "nodes": nodes3d, "faces": faces3d}
        out_full_html = os.path.join(self.tmpdir, "large_stress_full.html")
        V3D.export_warpage_html(mesh3d, {"case_id": "stress_full", "uz_min_um": 0.0, "uz_max_um": 20.0, "uz_range_um": 20.0}, out_full_html)
        full_size_mb = os.path.getsize(out_full_html) / (1024.0 * 1024.0)
        self.assertLess(full_size_mb, 5.0)
        with open(out_full_html, encoding="utf-8") as hf:
            full_html_txt = hf.read()
        self.assertIn('"downsampled":false', full_html_txt)
        self.assertIn('"original_face_count":30000', full_html_txt)
        self.assertIn('"embedded_face_count":30000', full_html_txt)
        self.assertIn('"faces_compact":', full_html_txt)

        # 2) Explicit max_faces=25000 triggers extreme-mesh fallback downsampling cleanly
        out_html = os.path.join(self.tmpdir, "large_stress_fallback.html")
        V3D.export_warpage_html(mesh3d, {"case_id": "stress_fb", "uz_min_um": 0.0, "uz_max_um": 20.0, "uz_range_um": 20.0}, out_html, max_faces=25000)
        size_mb = os.path.getsize(out_html) / (1024.0 * 1024.0)
        self.assertLess(size_mb, 5.0)
        with open(out_html, encoding="utf-8") as hf:
            html_txt = hf.read()
        self.assertIn('"downsampled":true', html_txt)
        self.assertIn("25000/30000", html_txt)

    # ------------------------------------------------------------------
    # F12 / F13 / F14 / F15: Estimator boundaries & bad config guards
    # ------------------------------------------------------------------
    def test_F12_round1_immediate_convergence_stops_early(self) -> None:
        calls = [0]

        def _solve(leg: str, temp_c: float, mat: str, cte_ppm: float, rnd: int, prep: bool, out_dir: str) -> Dict[str, Any]:
            calls[0] += 1
            return {"status": "PASS", "uz_range_um": 42.2}  # residual = -0.3 um (<= 1.0 um)

        cfg = {
            "measured_source": "Shadow Moire",
            "temps_c": [30.0],
            "tref_c": 175.0,
            "tol_um": 1.0,
            "cal_legs": ["leg_039"],
            "tunables_by_temp": {"30": "MOLD_COMP"},
            "baseline_cte_ppm": {"30": 15.0},
            "rounds_plan_ppm": {"30": [15.0, 12.0, 10.0]},
            "measured_uz_range_um": {"30": {"leg_039": 42.5}},
        }
        summary = CD.run_direct_study(
            project_dir=self.proj,
            direct_cfg=cfg,
            solve_fn=_solve,
            ed_set_cte_fn=lambda *_: {"updated": True},
            ed_snapshot_fn=lambda *_: {"tref_c": 175.0, "secant_cte_table": [{"temp_c": 30.0, "cte_per_c": 15.0e-6}]},
            save_project_fn=lambda: {"saved": True},
        )
        self.assertEqual(calls[0], 1)
        self.assertEqual(summary["temps"]["30"]["verdict"], "CONVERGED")

    def test_F13_dual_leg_opposite_sign_residuals_infeasible(self) -> None:
        calls = [0]

        def _solve(leg: str, temp_c: float, mat: str, cte_ppm: float, rnd: int, prep: bool, out_dir: str) -> Dict[str, Any]:
            calls[0] += 1
            return {"status": "PASS", "uz_range_um": 48.0 if leg == "leg_A" else 36.0}

        cfg = {
            "measured_source": "Shadow Moire",
            "temps_c": [30.0],
            "tref_c": 175.0,
            "tol_um": 1.0,
            "cal_legs": ["leg_A", "leg_B"],
            "tunables_by_temp": {"30": "MOLD_COMP"},
            "baseline_cte_ppm": {"30": 15.0},
            "rounds_plan_ppm": {"30": [15.0, 12.0, 10.0]},
            "measured_uz_range_um": {"30": {"leg_A": 42.5, "leg_B": 42.5}},
        }
        summary = CD.run_direct_study(
            project_dir=self.proj,
            direct_cfg=cfg,
            solve_fn=_solve,
            ed_set_cte_fn=lambda *_: {"updated": True},
            ed_snapshot_fn=lambda *_: {"tref_c": 175.0, "secant_cte_table": [{"temp_c": 30.0, "cte_per_c": 15.0e-6}]},
            save_project_fn=lambda: {"saved": True},
        )
        self.assertEqual(summary["temps"]["30"]["verdict"], "INFEASIBLE_OPPOSITE_SIGN")
        self.assertEqual(calls[0], 2)  # Stopped after round 1 (2 cal legs)

    def test_F14_realistic_sensitivity_converges_in_two_plus_rounds(self) -> None:
        # Sensitivity = 3.0 um/ppm/C -> round 1 (18 ppm) = 51 um (+8.5 err), round 2 (15 ppm) = 42 um (-0.5 err)
        diag = CF.diagnose_and_suggest_next_cte([(18.0, 51.0), (16.5, 46.5)], measured_um=42.5, tol_um=1.0)
        self.assertIn(diag["status"], ("FEASIBLE", "PASS"))
        slope_val = float(diag.get("slope_um_per_ppm", diag.get("slope", 0.0)))
        self.assertTrue(1.0 <= abs(slope_val) <= 10.0, f"Unexpected slope: {diag}")
        next_cte = float(diag.get("suggested_cte_ppm", diag.get("suggested_next_cte_ppm", 0.0)))
        self.assertTrue(10.0 <= next_cte <= 20.0, f"Unexpected next_cte: {diag}")

    def test_F15_bad_configs_give_clear_field_named_errors(self) -> None:
        # 1) Missing system_map in build_live_solve_fn
        live_fn = CD.build_live_solve_fn(client=None, direct_cfg={"tref_c": 175.0}, pipeline_fn=lambda **_: 0)
        r_sys = live_fn("leg_039", 30.0, "MOLD_COMP", 15.0, 1, True, self.tmpdir)
        self.assertEqual(r_sys["status"], "FAIL")
        self.assertIn("system_map", r_sys["reason"])

        # 2) Missing measured_uz_range_um[30][leg_039]
        e2 = CD.validate_direct_cfg({"temps_c": [30.0], "cal_legs": ["leg_039"], "measured_uz_range_um": {}})
        self.assertTrue(any("measured_uz_range_um[30]" in e for e in e2), e2)

        # 3) Negative tol_um
        e3 = CD.validate_direct_cfg({"temps_c": [30.0], "tol_um": -0.5})
        self.assertTrue(any("tol_um" in e for e in e3), e3)

        # 4) Empty temps_c
        e4 = CD.validate_direct_cfg({"temps_c": []})
        self.assertTrue(any("temps_c" in e for e in e4), e4)

    # ------------------------------------------------------------------
    # #14, #21-#28, P0-1, P0-2: Live-feedback gap regression coverage
    # ------------------------------------------------------------------
    def test_issue14_geometry_tree_with_bare_DataModelObject_and_Surface(self) -> None:
        if SB is None:
            return
        # Execute the exact _iter_active_solid_bodies_with_diag helper in Python against a mock Model tree
        # containing: Part(18 solids + 1 Surface) + bare DataModelObject (no .Children attribute)
        from atoms.mech.common import MECH_COMMON_CODE

        class _Geo:
            def __init__(self, btype: str, gid: int) -> None:
                self.BodyType = btype
                self.Id = gid

        class _Body:
            def __init__(self, name: str, btype: str, gid: int, sup: bool = False) -> None:
                self.Name = name
                self.Suppressed = sup
                self._geo = _Geo(btype, gid)

            def GetGeoBody(self) -> _Geo:
                return self._geo

        class _Part:
            def __init__(self, children: List[Any]) -> None:
                self.Name = "Part_Pkg"
                self.Children = children

        class _BareDataModelObject:
            # Deliberately has NO .Children and NO .GetGeoBody (exact 2020 R2 External Data -> Model crash!)
            Name = "ImportedTracePlaceholder"

        part_kids = [_Body(f"Solid_{i}", "GeoBodySolid", i) for i in range(18)]
        part_kids.insert(2, _Body("Surface_2", "GeoBodySheet", 999))
        mock_model = type("Model", (), {"Geometry": type("Geom", (), {"Children": [_Part(part_kids), _BareDataModelObject()]})()})()

        # Extract only _iter_active_solid_bodies_with_diag from MECH_COMMON_CODE (avoid IronPython clr import)
        start = MECH_COMMON_CODE.index("def _iter_active_solid_bodies_with_diag():")
        end = MECH_COMMON_CODE.index("def _all_solid_body_selection():")
        ns: Dict[str, Any] = {"Model": mock_model}
        exec(MECH_COMMON_CODE[start:end], ns)
        solids, skipped = ns["_iter_active_solid_bodies_with_diag"]()
        self.assertEqual(len(solids), 18)
        self.assertEqual([idx for idx, _ in solids], list(range(18)))
        self.assertEqual(len(skipped), 2)  # 1 Surface + 1 bare DataModelObject

    def test_issue21_direct_build_scdoc_and_materials_xml_with_hud_and_log(self) -> None:
        import direct_build as DB

        sc1 = os.path.join(self.tmpdir, "leg1.scdoc")
        sc2 = os.path.join(self.tmpdir, "leg2.scdoc")
        xml_p = os.path.join(self.tmpdir, "cust_mats.xml")
        for fp in (sc1, sc2, xml_p):
            with open(fp, "w", encoding="utf-8") as f:
                f.write("MOCK")

        calls: List[str] = []

        class _BuildBridge:
            def __init__(self) -> None:
                self._n = 0
                self._chain: List[str] = []

            def hud_status(self, **kw: Any) -> Dict[str, Any]:
                calls.append("hud_status")
                return {"ok": True}

            def create_static_structural(self, display_name: str = "SS") -> Dict[str, Any]:
                nm = f"SYS {self._n}" if self._n > 0 else "SYS"
                self._n += 1
                calls.append(f"create_ss:{nm}")
                return {"system_name": nm}

            def import_geometry_file(self, geometry_path: str, system_name: str = "SYS") -> Dict[str, Any]:
                calls.append(f"import_geom:{system_name}")
                return {"imported": True}

            def share_ed_chain(self, system_names: List[str]) -> Dict[str, Any]:
                self._chain = list(system_names)
                calls.append("share_ed_chain")
                return {"links": [{"from": system_names[0], "to": system_names[1]}]}

            def ed_import_xml(self, xml_path: str, system_name: str = "SYS") -> Dict[str, Any]:
                calls.append(f"ed_import_xml:{system_name}")
                return {"imported": True, "added_materials": ["MOLD_COMP"]}

            def refresh_models(self, system_names: List[str]) -> Dict[str, Any]:
                calls.append("refresh_models")
                return {"refreshed": system_names, "count": len(system_names)}

            def save_project(self, wbpj_path: str, overwrite: bool = True) -> Dict[str, Any]:
                calls.append("save_project")
                os.makedirs(os.path.dirname(wbpj_path), exist_ok=True)
                xml = (
                    '<WorkbenchProject>'
                    '<System name="SYS"><Component name="Engineering Data" /></System>'
                    '<System name="SYS 1"><Component name="Engineering Data"><DataSharedFrom System="SYS" /></Component></System>'
                    '</WorkbenchProject>'
                )
                with open(wbpj_path, "w", encoding="utf-8") as wf:
                    wf.write(xml)
                return {"saved": True, "wbpj_path": wbpj_path}

        out_wbpj = os.path.join(self.tmpdir, "build21", "proj21.wbpj")
        rep = DB.build_multi_direct_project(
            legs=[{"leg": "leg_039", "scdoc_path": sc1}, {"leg": "leg_042", "scdoc_path": sc2}],
            out_wbpj=out_wbpj,
            bridge=_BuildBridge(),
            materials_xml=xml_p,
        )
        self.assertEqual(rep["status"], "PASS")
        self.assertEqual(len(rep["geometry_imports"]), 2)
        self.assertIsNotNone(rep["materials_xml_imported"])
        self.assertTrue(os.path.isfile(rep["run_log_path"]))
        self.assertIn("ed_import_xml:SYS", calls)
        self.assertIn("refresh_models", calls)
        self.assertIn("hud_status", calls)

    def test_issue22_23_24_25_verify_restore_q2_and_strict_exit(self) -> None:
        # #22 verify persistence + report verify section + phase col in CSV; #23 restore negative case
        cte_val = {"v": 18.0}
        tamper_restore = {"flag": False}

        def _snap(mat: str) -> Dict[str, Any]:
            val = 99.0 if tamper_restore["flag"] else cte_val["v"]
            return {"tref_c": 175.0, "secant_cte_table": [{"temp_c": 30.0, "cte_per_c": val * 1e-6}]}

        def _set_cte(mat: str, t: float, c: float) -> Dict[str, Any]:
            cte_val["v"] = float(c)
            return {"updated": True}

        def _solve(leg: str, t: float, m: str, c: float, r: int, p: bool, od: str) -> Dict[str, Any]:
            # cal leg converges; verify leg intentionally FAILS (sim=50 vs meas=40)
            return {"status": "PASS", "uz_range_um": 42.5 if leg == "leg_cal" else 50.0}

        cfg = {
            "measured_source": "Shadow Moire",
            "temps_c": [30.0],
            "tref_c": 175.0,
            "tol_um": 1.0,
            "cal_legs": ["leg_cal"],
            "verify_legs": ["leg_ver"],
            "doe_legs": ["leg_doe"],
            "tunables_by_temp": {"30": "MOLD_COMP"},
            "baseline_cte_ppm": {"30": 18.0},
            "rounds_plan_ppm": {"30": [15.0]},
            "measured_uz_range_um": {"30": {"leg_cal": 42.5, "leg_ver": 40.0}},
        }
        # Auto-capture baseline snapshot (no baseline_snapshots key provided!) + force_doe=True
        summ = CD.run_direct_study(
            project_dir=self.proj,
            direct_cfg=cfg,
            solve_fn=_solve,
            ed_set_cte_fn=_set_cte,
            ed_snapshot_fn=_snap,
            save_project_fn=lambda: {"saved": True},
            force_doe=True,
        )
        # #22 verify persisted in summary["verify"] & verify_report.json & report.md & CSV phase column
        self.assertEqual(len(summ["verify"]), 1)
        self.assertFalse(summ["verify"][0]["passed"])
        self.assertAlmostEqual(summ["verify"][0]["residual_um"], 10.0)
        self.assertTrue(os.path.isfile(os.path.join(self.proj, "03_runs", "direct", "verify_report.json")))
        md = R.build_report_md(summ, source="real_solve")
        self.assertIn("独立验证腿结果", md)
        self.assertIn("`leg_ver`", md)
        self.assertIn("`FAIL`", md)
        # #24 FORCED_BY_USER -> Q2 consistently
        self.assertIn("`Q2`", md)
        with open(os.path.join(self.proj, "03_runs", "direct", "iteration_plan.csv"), encoding="utf-8") as cf:
            csv_rows = list(csv.DictReader(cf))
        phases_seen = {r["phase"] for r in csv_rows}
        self.assertTrue({"cal", "verify", "doe"}.issubset(phases_seen))
        # #23 auto-captured restore_check verified MOLD_COMP
        rc_doc = json.load(open(os.path.join(self.proj, "03_runs", "direct", "restore_check.json"), encoding="utf-8"))
        self.assertEqual(rc_doc["verify_status"], "VERIFIED")
        self.assertIn("MOLD_COMP", rc_doc["checked_materials"])

        # #25 strict exit codes
        self.assertEqual(CD.summary_to_exit_code({"overall": "PASS"}, strict=True), 0)
        self.assertEqual(CD.summary_to_exit_code({"overall": "INVALID_CONFIG"}, strict=False), 2)
        self.assertEqual(CD.summary_to_exit_code({"overall": "NOT_CONVERGED"}, strict=True), 3)
        self.assertEqual(CD.summary_to_exit_code({"overall": "SOLVE_FAILED"}, strict=True), 4)
        self.assertEqual(CD.summary_to_exit_code({"overall": "BLOCKED_LICENSE"}, strict=True), 5)
        self.assertEqual(CD.summary_to_exit_code({"overall": "RESTORE_MISMATCH"}, strict=True), 6)

    def test_issue27_cli_bad_configs_never_crash_or_touch_bridge(self) -> None:
        # Run calib_direct.main() on bad configs (including system_map="nan" and temps_c=[30,"x"])
        bad_cases = [
            {"temps_c": [], "measured_source": "Shadow Moire"},
            {"temps_c": [30, "x"], "measured_source": "Shadow Moire"},
            {"temps_c": [30], "tol_um": -1, "measured_source": "Shadow Moire"},
            {"temps_c": [30], "tol_um": "abc", "measured_source": "Shadow Moire"},
            {"temps_c": [30], "system_map": "nan", "measured_source": "Shadow Moire"},
            {"temps_c": [30], "cal_legs": ["leg_039"], "measured_uz_range_um": {}, "measured_source": "Shadow Moire"},
        ]
        st_before = json.load(open(os.path.join(self.proj, "02_state", "state.json"), encoding="utf-8"))
        for idx, bcfg in enumerate(bad_cases):
            cfg_p = os.path.join(self.tmpdir, f"bad_{idx}.json")
            with open(cfg_p, "w", encoding="utf-8") as f:
                json.dump(bcfg, f)
            # Live mode with unreachable port 1 -> MUST return rc=2 BEFORE touching bridge!
            rc = CD.main(["--project", self.proj, "--config", cfg_p, "--port", "1"])
            self.assertEqual(rc, 2, f"Bad config #{idx} should exit 2")
            sdoc = json.load(open(os.path.join(self.proj, "03_runs", "direct", "summary.json"), encoding="utf-8"))
            self.assertEqual(sdoc["overall"], "INVALID_CONFIG")
        st_after = json.load(open(os.path.join(self.proj, "02_state", "state.json"), encoding="utf-8"))
        self.assertEqual(st_after["budget"]["consumed"], st_before["budget"]["consumed"])

    def test_P0_2_long_slot_heartbeat_and_hud_tailer(self) -> None:
        import watch_run as WR

        if WP is None:
            return
        run_dir = os.path.join(self.tmpdir, "long_hb")
        plan = WP.load_default_plan()
        plan["solver"]["watchdog_interval_s"] = 0.06
        plan["solver"]["hpc_precheck"] = False

        class _HbBridge:
            def ping(self) -> Dict[str, Any]:
                return {"pong": True}
            def inspect_project(self) -> Dict[str, Any]:
                return {"systems": [{"name": "SYS"}]}
            def ed_upsert_material(self, **kw: Any) -> Dict[str, Any]:
                return {"ok": True}
            def sync_and_open_mechanical(self, **kw: Any) -> Dict[str, Any]:
                return {"ok": True}
            def run_mech_slot(self, slot_name: str, **kw: Any) -> Dict[str, Any]:
                if slot_name == "import_trace":
                    return {"slot_data": {"slot_ok": True, "material_audit_verdict": "VERIFIED", "thermal_condition": {"active_count": 1}}}
                if slot_name == "results":
                    pts = [[ix * 0.5, iy * 0.5, 0.0, 20.0 - 0.5 * (ix * ix + iy * iy)] for ix in range(5) for iy in range(5)]
                    with open(os.path.join(run_dir, "surface_nodes.json"), "w", encoding="utf-8") as sf:
                        json.dump({"nodes": pts}, sf)
                    return {"slot_data": {"slot_ok": True, "uz_max_um": 20.0, "uz_min_um": 4.0, "uz_range_um": 16.0, "mesh_nodes": 500, "mesh_elements": 80, "thermal_condition_count": 1}}
                return {"slot_data": {"slot_ok": True}}

        def _slow_ws(**kw: Any) -> Dict[str, Any]:
            time.sleep(0.22)  # allow >= 2 watchdog heartbeats during solve!
            return {"channel": "ws", "slot_data": {"slot_ok": True}}

        rc = WP.execute_warpage_plan(plan, run_dir, mock=False, client=_HbBridge(), ws_inject_fn=_slow_ws)
        self.assertEqual(rc, 0)
        tailer = WR.IncrementalLogTailer(max_lines=40)
        polled = tailer.poll(os.path.join(run_dir, "run_log.txt"))
        hb_lines = [ln for ln in polled["lines"] if "heartbeat" in ln]
        self.assertGreaterEqual(len(hb_lines), 2, polled["lines"])


if __name__ == "__main__":
    unittest.main()
