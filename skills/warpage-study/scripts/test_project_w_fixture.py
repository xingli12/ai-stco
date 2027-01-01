#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Project W Desensitized Benchmark Fixture (Offline E2E Test).
Replicates the full stacked-chiplet 1/4-symmetry SiP warpage workflow:
- 19 solid bodies (10 substrate/Cu/prepreg + 8 die/DAF/dummy-die + 1 mold)
- 3 thickness variants: leg_039 (0.39mm), leg_042 (0.42mm), leg_046 (0.46mm)
- Split bottom surface: 6.65x6.65mm (~44.22mm^2) inner window vs 0.35mm outer rim (~4.78mm^2)
- Two-temperature independent calibration (30C -> Mold +CTE, 260C -> NegCTE -CTE, Tref=175C)
- Shadow Moire 15-sample median synthetic measured data + anti-circular evidence check
- Independent verification leg -> gated DOE (FINAL vs FORCED_BY_USER physical isolation)
- Resume skip (no re-solve / no double budget charge) + baseline restore + report check
- Real Ansys 2020 R2 .wbpj 3-leg chain XML assertion + HPC 10/8 solve.out guard (when atoms present).
"""

from __future__ import annotations

import json
import os
import shutil
import statistics
import sys
import tempfile
import unittest
from typing import Any, Dict, List

SCRIPTS_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, SCRIPTS_DIR)

import calib_direct as CD
import calibration_fit as CF
import contract as C
import direct_build as DB
import orchestrator as O
import phases as PH
import report as R

# Optional sibling warpage-atoms import (kept soft so standalone warpage-study stays rc=0)
_REPO_ROOT = C.resolve_repo_root()
_ATOMS_DIR = os.path.join(_REPO_ROOT, "skills", "warpage-atoms", "scripts")
if os.path.isdir(_ATOMS_DIR) and _ATOMS_DIR not in sys.path:
    sys.path.insert(0, _ATOMS_DIR)
try:
    import metrics_atoms as MA
    import slot_bundler as SB
    import warpage_pipeline as WP
except ImportError:
    MA = None  # type: ignore[assignment]
    SB = None  # type: ignore[assignment]
    WP = None  # type: ignore[assignment]


def build_project_w_19_body_map() -> Dict[str, str]:
    """19 solid bodies: 10 substrate/Cu/prepreg + 8 die/DAF/dummy + 1 mold."""
    bm: Dict[str, str] = {}
    # 10 substrate stack bodies
    bm["Sub_Core"] = "SUB_CORE"
    for i in range(1, 6):
        bm[f"Sub_Cu_L{i}"] = "Copper"
    for i in range(1, 5):
        bm[f"Sub_PP_L{i}"] = "PREPREG"
    # 8 die / DAF / dummy-die stack bodies
    for i in range(1, 4):
        bm[f"Die_{i}"] = "SI_DIE"
    for i in range(1, 4):
        bm[f"DAF_{i}"] = "DAF_FILM"
    bm["DummyDie_1"] = "SI_DIE"
    bm["DummyDie_2"] = "SI_DIE"
    # 1 top mold/enclosure body
    bm["Mold_Cap"] = "MOLD_COMP"
    assert len(bm) == 19
    return bm


def make_synthetic_shadow_moire_median() -> Dict[str, Dict[str, float]]:
    """
    15-sample |warpage| median synthetic measurements (um):
    - 30C (heating start, positive mold sensitivity)
    - 260C (high-T soak, negative-CTE material sensitivity)
    """
    s30_cal = [41.0, 41.5, 42.0, 42.2, 42.3, 42.4, 42.4, 42.5, 42.6, 42.7, 42.8, 43.0, 43.2, 43.5, 44.0]
    s260_cal = [34.8, 35.1, 35.4, 35.6, 35.7, 35.8, 35.9, 36.0, 36.1, 36.2, 36.3, 36.5, 36.7, 37.0, 37.4]
    return {
        "30": {"leg_039": float(statistics.median(s30_cal)), "leg_042": 40.2},
        "260": {"leg_039": float(statistics.median(s260_cal)), "leg_042": 34.0},
    }


class TestProjectWBenchmarkFixture(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.mkdtemp(prefix="proj_w_fixture_")
        self.proj = os.path.join(self.tmpdir, "project_w")
        p_path = os.path.join(self.tmpdir, "profile.json")
        c_path = os.path.join(self.tmpdir, "cases.json")
        with open(p_path, "w", encoding="utf-8") as f:
            json.dump(
                {
                    "tref_c": 175.0,
                    "measured_source": "Shadow Moire 15-sample |warpage| median (Lab W)",
                    "input_files": [],
                    "materials": [{"material_name": "MOLD_COMP"}, {"material_name": "NEG_CTE_MAT"}],
                    "body_map": build_project_w_19_body_map(),
                },
                f,
            )
        with open(c_path, "w", encoding="utf-8") as f:
            json.dump({"cases": []}, f)
        O.init_project(self.proj, p_path, c_path, max_solves=30)
        O.lock_project(self.proj, "proj_w_qa")

    def tearDown(self) -> None:
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_project_w_19_body_inner_window_and_evidence_check(self) -> None:
        bm = build_project_w_19_body_map()
        self.assertEqual(len(bm), 19)
        ok_mat, errs_mat = PH.material_audit([{"material_name": "MOLD_COMP"}], bm)
        self.assertTrue(ok_mat, errs_mat)

        # Anti-circular evidence check rejects simulated sources
        ok_real, _ = PH.evidence_check("Shadow Moire 15-sample median (Lab W)", 42.5)
        self.assertTrue(ok_real)
        ok_circ, msg_circ = PH.evidence_check("result.json", 42.5)
        self.assertFalse(ok_circ)
        self.assertIn("UNCALIBRATED_EVIDENCE_MISSING", msg_circ)

        if MA is not None:
            # Bottom split: 6.65x6.65mm inner window (~44.22 mm^2) vs 0.35mm outer rim (~4.78 mm^2)
            inner_area = 6.65 * 6.65
            rim_area = (7.0 * 7.0) - inner_area
            faces = [
                {"id": 1001, "z_min": 0.0, "z_max": 0.0, "area_mm2": inner_area},
                {"id": 1002, "z_min": 0.0, "z_max": 0.0, "area_mm2": rim_area},
                {"id": 2001, "z_min": 0.42, "z_max": 0.42, "area_mm2": 49.0},
            ]
            sel = MA.select_largest_coplanar_face(faces, measure_surface="bottom")
            self.assertEqual(sel["selected_face_id"], 1001)
            self.assertEqual(sel["excluded_coplanar_ids"], [1002])

            # 1/4-symmetry signed_bow uses 10% inset of half-span (0.90*Hx, 0.90*Hy)
            pts = [[ix * 0.665, iy * 0.665, 0.0, 42.5 - 0.5 * (ix * ix + iy * iy)] for ix in range(11) for iy in range(11)]
            sm = MA.compute_surface_metrics(pts, quarter_symmetry=True, nominal_xy_mm=(7.0, 7.0))
            self.assertGreater(sm["uz_range_um"], 30.0)
            self.assertIn("signed_bow_um", sm)

    def test_project_w_full_cal_verify_doe_resume_restore_and_report(self) -> None:
        meas = make_synthetic_shadow_moire_median()
        # Deterministic linear physical surrogate:
        # 30C (MOLD_COMP +CTE): W(leg_039) = 20.0 + 1.5 * cte_ppm  -> 15.0 ppm => 42.5 um
        # 260C (NEG_CTE_MAT -CTE): W(leg_039) = 12.0 - 0.24 * cte_ppm -> -100.0 ppm => 36.0 um
        cte_live: Dict[tuple[str, float], float] = {("MOLD_COMP", 30.0): 18.0, ("NEG_CTE_MAT", 260.0): -80.0}
        events: List[str] = []

        def _snap(mat: str) -> Dict[str, Any]:
            if mat == "MOLD_COMP":
                return {
                    "tref_c": 175.0,
                    "density_kg_m3": 1950.0,
                    "elasticity_table": [{"temp_c": 30.0, "youngs_pa": 2.0e10, "poissons_ratio": 0.24}],
                    "secant_cte_table": [{"temp_c": 30.0, "cte_per_c": cte_live[("MOLD_COMP", 30.0)] * 1e-6}],
                }
            return {
                "tref_c": 175.0,
                "density_kg_m3": 2100.0,
                "elasticity_table": [{"temp_c": 260.0, "youngs_pa": 1.2e10, "poissons_ratio": 0.25}],
                "secant_cte_table": [{"temp_c": 260.0, "cte_per_c": cte_live[("NEG_CTE_MAT", 260.0)] * 1e-6}],
            }

        def _set_cte(mat: str, temp_c: float, cte_ppm: float) -> Dict[str, Any]:
            cte_live[(mat, float(temp_c))] = float(cte_ppm)
            events.append(f"set_cte:{mat}:{temp_c:g}")
            return {"updated": True}

        def _refresh() -> None:
            events.append("wb_refresh")

        def _solve(leg: str, temp_c: float, mat: str, cte_ppm: float, rnd: int, prep: bool, out_dir: str) -> Dict[str, Any]:
            events.append(f"solve:{leg}:{temp_c:g}:prep={prep}")
            offset = {"leg_039": 0.0, "leg_042": -2.3, "leg_046": -4.1}[leg]
            if temp_c < 100.0:
                uz = 20.0 + 1.5 * float(cte_ppm) + offset
            else:
                uz = 12.0 - 0.24 * float(cte_ppm) + offset
            return {
                "status": "PASS",
                "source": "real_solve",
                "uz_range_um": round(uz, 4),
                "signed_bow_um": round(-0.8 * uz, 4),
                "fit": {"r2": 0.9992, "rms_um": 0.145, "sign": "frown"},
                "mesh_nodes": 600000,
            }

        cfg: Dict[str, Any] = {
            "measured_source": "Shadow Moire 15-sample |warpage| median (Lab W)",
            "temps_c": [30.0, 260.0],
            "tref_c": 175.0,
            "tol_um": 1.0,
            "cal_legs": ["leg_039"],
            "verify_legs": ["leg_042"],
            "doe_legs": ["leg_046"],
            "tunables_by_temp": {"30": "MOLD_COMP", "260": "NEG_CTE_MAT"},
            "baseline_cte_ppm": {"30": 18.0, "260": -80.0},
            "rounds_plan_ppm": {"30": [18.0, 15.0], "260": [-80.0, -100.0]},
            "measured_uz_range_um": meas,
            "baseline_snapshots": {"MOLD_COMP": _snap("MOLD_COMP"), "NEG_CTE_MAT": _snap("NEG_CTE_MAT")},
        }

        summary = CD.run_direct_study(
            project_dir=self.proj,
            direct_cfg=cfg,
            solve_fn=_solve,
            ed_set_cte_fn=_set_cte,
            ed_snapshot_fn=_snap,
            save_project_fn=lambda: {"saved": True},
            ed_refresh_fn=_refresh,
        )
        self.assertEqual(summary["overall"], "PASS")
        self.assertEqual(summary["doe_state"], "FINAL")
        self.assertTrue(summary["clean_saved"])
        self.assertEqual(summary["restore_status"], "OK")
        # Baseline restored accurately for both tunable materials
        self.assertAlmostEqual(cte_live[("MOLD_COMP", 30.0)], 18.0)
        self.assertAlmostEqual(cte_live[("NEG_CTE_MAT", 260.0)], -80.0)
        # WB-side refresh executed immediately after every CTE write
        for i, ev in enumerate(events):
            if ev.startswith("set_cte:"):
                self.assertEqual(events[i + 1], "wb_refresh")

        # Secondary estimator check: linear fit predicts exact 15.0 ppm at 30C target 42.5 um
        diag30 = CF.diagnose_and_suggest_next_cte([(18.0, 47.0), (15.0, 42.5)], measured_um=42.5, tol_um=1.0)
        self.assertEqual(diag30["status"], "PASS")

        # Report renders §3.5 + CALIBRATED isolation + ppm/C & 1/C side-by-side + Q0-Q4
        summary["data_status"] = "MOCK"
        md = R.build_report_md(summary, source="mock")
        self.assertIn("§3.5 直写标定与数据状态", md)
        self.assertIn("CALIBRATED", md)
        self.assertIn("ppm/℃", md)
        self.assertIn("1/℃", md)
        self.assertIn("Q0", md)
        self.assertIn("Q4", md)

        # Verify per-round report (g) + run_log.txt + iteration_plan.csv exist & include fit R² + ΔCTE + links
        direct_dir = os.path.join(self.proj, "03_runs", "direct")
        self.assertTrue(os.path.isfile(os.path.join(direct_dir, "iteration_plan.csv")))
        self.assertTrue(os.path.isfile(os.path.join(direct_dir, "run_log.txt")))
        r2_md_path = os.path.join(direct_dir, "round_T30_r2_report.md")
        self.assertTrue(os.path.isfile(r2_md_path))
        with open(r2_md_path, "r", encoding="utf-8") as rf:
            r2_txt = rf.read()
        self.assertIn("R²=0.9992", r2_txt)
        self.assertIn("-3.0000", r2_txt)  # ΔCTE = 15 - 18 = -3.0
        self.assertIn("warpage_3d.html", r2_txt)
        # Also written inside solves/<rkey>/round_report.md
        solves_dir = os.path.join(direct_dir, "solves")
        sub_reports = [
            os.path.join(solves_dir, d, "round_report.md")
            for d in os.listdir(solves_dir)
            if os.path.isfile(os.path.join(solves_dir, d, "round_report.md"))
        ]
        self.assertGreaterEqual(len(sub_reports), 4)

        # Resume check: re-running same project MUST reuse cached solves & NOT charge budget again!
        st_before = O._read_json(os.path.join(self.proj, "02_state", "state.json"))
        consumed_before = st_before["budget"]["consumed"]
        solve_events_before = sum(1 for e in events if e.startswith("solve:"))
        CD.run_direct_study(
            project_dir=self.proj,
            direct_cfg=cfg,
            solve_fn=_solve,
            ed_set_cte_fn=_set_cte,
            ed_snapshot_fn=_snap,
            save_project_fn=lambda: {"saved": True},
            ed_refresh_fn=_refresh,
        )
        st_after = O._read_json(os.path.join(self.proj, "02_state", "state.json"))
        self.assertEqual(st_after["budget"]["consumed"], consumed_before)
        self.assertEqual(sum(1 for e in events if e.startswith("solve:")), solve_events_before)

    def test_project_w_forced_doe_and_wbpj_3leg_chain_xml(self) -> None:
        # Verify FORCED_BY_USER physical isolation when verify fails and force_doe=True
        md_forced = R.build_report_md(
            {
                "overall": "FORCED_COMPLETE",
                "doe_state": "FORCED_BY_USER(VERIFY_FAIL)",
                "clean_saved": True,
                "restore_status": "OK",
                "temps": {"30": {"material": "MOLD_COMP", "final_cte_ppm": 15.0, "verdict": "CONVERGED"}},
                "doe_rows": [{"leg": "leg_046", "temp_c": 30.0, "uz_range_um": 38.4, "calibration_group": "FORCED_BY_USER", "forced": True}],
            },
            source="mock",
        )
        self.assertIn("FORCED_BY_USER", md_forced)

        # Verify 3-thickness-variant 1-to-1 ED chain XML topology assertion (SYS -> SYS 1 -> SYS 2)
        chain_xml = """<WorkbenchProject>
          <System name="SYS"><Component name="Engineering Data" /></System>
          <System name="SYS 1"><Component name="Engineering Data"><DataSharedFrom System="SYS" Component="Engineering Data" /></Component></System>
          <System name="SYS 2"><Component name="Engineering Data"><DataSharedFrom System="SYS 1" Component="Engineering Data" /></Component></System>
        </WorkbenchProject>"""
        ok, errs = DB.verify_chain_topology_xml(chain_xml, ["SYS", "SYS 1", "SYS 2"])
        self.assertTrue(ok, errs)

    def test_project_w_trace_params_hpc_no_remap_resume_and_19body_mismatch(self) -> None:
        # Assertion (j): 19-body body_map deliberate mismatch caught naming the mismatched body
        bm_bad = build_project_w_19_body_map()
        bm_bad["Sub_Cu_L3"] = ""  # missing/unmapped material
        ok_bad, errs_bad = PH.material_audit([{"material_name": "MOLD_COMP"}], bm_bad)
        self.assertFalse(ok_bad)
        self.assertTrue(any("Sub_Cu_L3" in e for e in errs_bad), errs_bad)

        if SB is None or WP is None:
            return

        # Assertion (a): trace modeling 3 params consumed in bundled import_trace script
        plan_tr = WP.load_default_plan()
        plan_tr["materials"]["trace_material"] = "Copper_Trace"
        plan_tr["trace"] = {"trace_discretization": "Element", "trace_scope_all_bodies": True}
        code_tr = SB.bundle_mech_slot("import_trace", plan_tr, os.path.join(self.tmpdir, "it.json"))
        self.assertIn("Copper_Trace", code_tr)
        self.assertIn("trace_discretization", code_tr)
        self.assertIn("trace_scope_all_bodies", code_tr)
        self.assertIn("_apply_trace_settings", code_tr)

        # Assertions (b) & (h): HPC 10/8->8 autofix retry slots exclude import_trace/mesh (no re-mapping!)
        # + --resume with wbpj_path in checkpoint calls open_project and skips completed slots
        wbpj_file = os.path.join(self.tmpdir, "proj_w.wbpj")
        with open(wbpj_file, "w", encoding="utf-8") as wf:
            wf.write("<WorkbenchProject/>")
        mech_dir = os.path.join(self.tmpdir, "proj_w_files", "dp0", "SYS", "MECH")
        os.makedirs(mech_dir, exist_ok=True)
        solve_out_p = os.path.join(mech_dir, "solve.out")

        called_slots: List[str] = []
        opened_wbpjs: List[str] = []
        solve_attempts = [0]

        class _FakeHPCResumeBridge:
            def ping(self) -> Dict[str, Any]:
                return {"pong": True}

            def open_project(self, path: str) -> Dict[str, Any]:
                opened_wbpjs.append(path)
                return {"opened": True, "wbpj_path": path}

            def inspect_project(self) -> Dict[str, Any]:
                return {"systems": [{"name": "SYS"}], "wbpj_path": wbpj_file}

            def hud_status(self, **kwargs: Any) -> Dict[str, Any]:
                return {"ok": True}

            def log_event(self, **kwargs: Any) -> Dict[str, Any]:
                return {"ok": True}

            def run_mech_slot(self, slot_name: str, script_code: str, result_file: str, **kwargs: Any) -> Dict[str, Any]:
                called_slots.append(slot_name)
                if slot_name == "solve" and solve_attempts[0] == 0:
                    solve_attempts[0] += 1
                    with open(solve_out_p, "w", encoding="utf-8") as sf:
                        sf.write("ANSYS LICENSE MANAGER ERROR: Not enough Ansys Mechanical APDL - HPC licenses 10/8\nwhybad= -1070\n")
                    raise RuntimeError("An unknown error occurred during solution...")
                if slot_name == "results":
                    sn_p = os.path.join(os.path.dirname(os.path.dirname(result_file)), "surface_nodes.json")
                    pts = [[ix * 0.5, iy * 0.5, 0.0, 20.0 - 0.5 * (ix * ix + iy * iy)] for ix in range(5) for iy in range(5)]
                    with open(sn_p, "w", encoding="utf-8") as snf:
                        json.dump({"nodes": pts}, snf)
                    return {"slot_data": {"slot_ok": True, "uz_max_um": 20.0, "uz_min_um": 4.0, "uz_range_um": 16.0, "mesh_nodes": 1000, "mesh_elements": 200, "thermal_condition_count": 1}}
                return {"slot_data": {"slot_ok": True}}

        run_dir = os.path.join(self.tmpdir, "run_hpc_resume")
        os.makedirs(os.path.join(run_dir, "slot_receipts"), exist_ok=True)
        for prev_s in ("ed_materials", "import_trace", "mesh"):
            with open(os.path.join(run_dir, "slot_receipts", f"{prev_s}.json"), "w", encoding="utf-8") as pf:
                json.dump({"slot_ok": True, "slot": prev_s, "material_audit_verdict": "VERIFIED"}, pf)
        with open(os.path.join(run_dir, "checkpoint_manifest.json"), "w", encoding="utf-8") as cf:
            json.dump(
                {
                    "wbpj_path": wbpj_file,
                    "completed_slots": {
                        "ed_materials": os.path.join(run_dir, "slot_receipts", "ed_materials.json"),
                        "import_trace": os.path.join(run_dir, "slot_receipts", "import_trace.json"),
                        "mesh": os.path.join(run_dir, "slot_receipts", "mesh.json"),
                    },
                },
                cf,
            )

        plan_hpc = WP.load_default_plan()
        plan_hpc["solver"]["cores"] = 10
        plan_hpc["solver"]["hpc_precheck"] = False
        plan_hpc["solver"]["allow_safe_core_fallback"] = True
        plan_hpc["metrology"]["clim_min_um"] = -25.0
        plan_hpc["metrology"]["clim_max_um"] = 25.0
        ws_solve_calls: List[str] = []

        def _fake_ws_solve(slot_name: str, **kw: Any) -> Dict[str, Any]:
            ws_solve_calls.append(slot_name)
            if solve_attempts[0] == 0:
                solve_attempts[0] += 1
                with open(solve_out_p, "w", encoding="utf-8") as sf:
                    sf.write("ANSYS LICENSE MANAGER ERROR: Not enough Ansys Mechanical APDL - HPC licenses 10/8\nwhybad= -1070\n")
                raise RuntimeError("An unknown error occurred during solution...")
            return {"channel": "ws", "slot_data": {"slot_ok": True}}

        rc = WP.execute_warpage_plan(
            raw_plan=plan_hpc,
            out_dir=run_dir,
            mock=False,
            client=_FakeHPCResumeBridge(),
            resume=True,
            ws_inject_fn=_fake_ws_solve,
        )
        self.assertEqual(rc, 0)
        # P0-1: solve MUST run via WS injector, never bridge.run_mech_slot
        self.assertEqual(ws_solve_calls, ["solve", "solve"])
        self.assertNotIn("solve", called_slots)
        # Resume called open_project with checkpoint's wbpj_path & skipped import_trace/mesh (no re-mapping!)
        self.assertEqual(opened_wbpjs, [wbpj_file])
        self.assertNotIn("import_trace", called_slots)
        self.assertNotIn("mesh", called_slots)
        # Autofix ran settings + solve retry at 8 cores (max(4, min(10, 8)) = 8)
        with open(os.path.join(run_dir, "autofix_note.json"), "r", encoding="utf-8") as af:
            note = json.load(af)
        self.assertEqual(note["original_cores"], 10)
        self.assertEqual(note["fallback_cores"], 8)
        self.assertEqual(note["avail"], 8)
        # Verify fit.json & clim_min_um/clim_max_um in result.json & HTML
        self.assertTrue(os.path.isfile(os.path.join(run_dir, "fit.json")))
        with open(os.path.join(run_dir, "result.json"), "r", encoding="utf-8") as rf:
            res = json.load(rf)
        self.assertIsNotNone(res.get("fit"))
        self.assertEqual(res.get("clim_min_um"), -25.0)
        self.assertEqual(res.get("clim_max_um"), 25.0)
        self.assertTrue(os.path.isfile(os.path.join(run_dir, "run_log.txt")))


if __name__ == "__main__":
    unittest.main()
