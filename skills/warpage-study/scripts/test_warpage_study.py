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
import orchestrator as O
import report as R
import statement as ST

IL = CD.IL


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
        cfg["baseline_snapshots"]["SUB_NEG_CTE"] = {
            "tref_c": 175.0,
            "density_kg_m3": 2100.0,
            "elasticity_table": [{"temp_c": 250.0, "youngs_pa": 1.2e10, "poissons_ratio": 0.25}],
            "secant_cte_table": [{"temp_c": 250.0, "cte_per_c": -1.2e-4}],
        }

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
        # Empty verify_legs cannot pass overall verification (P0 #03), while calibration itself converged!
        self.assertEqual(summary["temps"]["25"]["verdict"], "CONVERGED")
        self.assertFalse(summary["verify_ok"])
        self.assertEqual(summary["overall"], "NOT_CONVERGED")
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

    def test_density_readback_required_only_when_declared(self) -> None:
        baseline = self._base_direct_cfg()["baseline_snapshots"]["EMC_A01"]
        without_density = dict(baseline)
        del without_density["density_kg_m3"]
        self.assertEqual(C.compare_material_snapshots(without_density, without_density), [])
        for actual in (without_density, dict(baseline, density_kg_m3=None), dict(baseline, density_kg_m3="")):
            with self.subTest(actual=actual.get("density_kg_m3")):
                errors = C.compare_material_snapshots(baseline, actual)
                self.assertTrue(any("density" in error for error in errors))

    def test_missing_density_blocks_writes_or_save(self) -> None:
        cfg = self._base_direct_cfg()
        cfg.update(temps_c=[25.0], doe_legs=[], rounds_plan_ppm={"25": [14.0]})
        for stage in ("baseline", "restore"):
            with self.subTest(stage=stage):
                writes, solves, saves = [], [], []

                def snapshot(mat):
                    data = dict(cfg["baseline_snapshots"][mat])
                    if stage == "baseline" or writes:
                        del data["density_kg_m3"]
                    return data

                def solve(leg, *args):
                    solves.append(leg)
                    return {"status": "PASS", "source": "real_solve", "uz_range_um": 26.2}

                summary = CD.run_direct_study(
                    self.proj, cfg, solve, lambda *args: writes.append(args),
                    snapshot, lambda: saves.append(True) or {"saved": True},
                )
                self.assertEqual(saves, [])
                self.assertFalse(summary["clean_saved"])
                self.assertEqual(CD.summary_to_exit_code(summary), 6)
                if stage == "baseline":
                    self.assertEqual(summary["overall"], "BASELINE_MISMATCH")
                    self.assertEqual(writes, [])
                    self.assertEqual(solves, [])
                else:
                    self.assertEqual(summary["overall"], "RESTORE_MISMATCH")
                    self.assertTrue(solves)

    def test_baseline_rejection_report_has_no_solve_qualification(self) -> None:
        cfg = self._base_direct_cfg()
        cfg.update(temps_c=[25.0], doe_legs=[], rounds_plan_ppm={"25": [14.0]})
        baseline = cfg["baseline_snapshots"]["EMC_A01"]
        for expected_cte, expected_status, expected_level in (
            (16.0, "BASELINE_MISMATCH", "Q0"),
            (15.5, "PASS", "Q3"),
            (16.0, "BASELINE_MISMATCH", "Q0"),
        ):
            cfg["baseline_cte_ppm"]["25"] = expected_cte
            summary = CD.run_direct_study(
                self.proj, cfg,
                lambda *args: {"status": "PASS", "source": "real_solve", "uz_range_um": 26.2},
                lambda *args: {"updated": True},
                lambda mat: baseline,
                lambda: {"saved": True},
            )
            self.assertEqual(summary["overall"], expected_status)
            path = R.build_report_from_project(self.proj)
            with open(path, encoding="utf-8") as f:
                report = f.read()
            self.assertIn(f"**总状态**：`{expected_status}`", report)
            self.assertIn(f"**复现资格**：`{expected_level}`", report)
            self.assertIn("**data_status**：`REAL`", report)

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

    def test_gui_material_edit_detection_and_confirm_during_pause(self) -> None:
        direct_dir = os.path.join(self.proj, "03_runs", "direct")
        before = {
            "EMC_A01": {
                "tref_c": 175.0,
                "density_kg_m3": 1950.0,
                "elasticity_table": [{"temp_c": 25.0, "youngs_pa": 2.1183e10, "poissons_ratio": 0.235}],
                "secant_cte_table": [{"temp_c": 25.0, "cte_per_c": 1.55e-5}],
            }
        }
        after_same = json.loads(json.dumps(before))
        refreshed = {"count": 0}

        def _refresh() -> None:
            refreshed["count"] += 1

        # 1. No GUI edit -> clean no-op
        r_none = CD.reconcile_gui_material_edits(
            direct_dir=direct_dir,
            before_snaps=before,
            ed_snapshot_fn=lambda m: after_same[m],
            ed_refresh_fn=_refresh,
        )
        self.assertFalse(r_none["changed"])
        self.assertEqual(refreshed["count"], 0)
        self.assertEqual(IL.read_interrupts_since(direct_dir, 0), [])

        # 2. User edits EMC_A01 25C CTE in Workbench GUI (15.5 -> 13.2 ppm/C) & confirms adoption
        after_edited = json.loads(json.dumps(before))
        after_edited["EMC_A01"]["secant_cte_table"][0]["cte_per_c"] = 1.32e-5

        r_ok = CD.reconcile_gui_material_edits(
            direct_dir=direct_dir,
            before_snaps=before,
            ed_snapshot_fn=lambda m: after_edited[m],
            confirm_fn=lambda changes: True,
            ed_refresh_fn=_refresh,
        )
        self.assertTrue(r_ok["changed"])
        self.assertTrue(r_ok["adopted"])
        self.assertEqual(refreshed["count"], 1)
        self.assertEqual(r_ok["invalidation_scopes"], ["cte"])
        self.assertAlmostEqual(r_ok["updated_cte_ppm"]["EMC_A01"]["25"], 13.2, places=4)

        entries = IL.read_interrupts_since(direct_dir, 0)
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["source"], "gui_edit")
        self.assertEqual(entries[0]["op"], "set_cte")
        self.assertTrue(entries[0]["is_math_write"])

        # 3. User rejects detected GUI edit -> recorded as un-adopted, NO Model.Refresh()
        r_rej = CD.reconcile_gui_material_edits(
            direct_dir=direct_dir,
            before_snaps=before,
            ed_snapshot_fn=lambda m: after_edited[m],
            confirm_fn=lambda changes: False,
            ed_refresh_fn=_refresh,
        )
        self.assertTrue(r_rej["changed"])
        self.assertFalse(r_rej["adopted"])
        self.assertEqual(r_rej["status"], "GUI_EDIT_REJECTED")
        self.assertEqual(refreshed["count"], 1)

    def test_pause_checkpoint_gate_invalidates_round_on_gui_edit(self) -> None:
        direct_dir = os.path.join(self.proj, "03_runs", "direct")
        os.makedirs(direct_dir, exist_ok=True)
        with open(os.path.join(direct_dir, "pause_request"), "w", encoding="utf-8") as f:
            json.dump({"stop_at": "settings", "leg": "leg20"}, f)

        base_snap = {
            "tref_c": 175.0,
            "density_kg_m3": 1950.0,
            "elasticity_table": [{"temp_c": 25.0, "youngs_pa": 2.1183e10, "poissons_ratio": 0.235}],
            "secant_cte_table": [{"temp_c": 25.0, "cte_per_c": 1.55e-5}],
        }
        live_state = {"cte": 1.55e-5}

        def _snap(mat: str) -> Dict[str, Any]:
            s = json.loads(json.dumps(base_snap))
            s["secant_cte_table"][0]["cte_per_c"] = live_state["cte"]
            return s

        def _wait_and_simulate_user_edit() -> None:
            # Simulate user editing CTE in GUI while paused and deleting pause_request to resume
            live_state["cte"] = 1.25e-5
            os.remove(os.path.join(direct_dir, "pause_request"))

        refreshed = {"count": 0}
        with self.assertRaises(CD.RoundInvalidated) as ctx:
            CD.pause_checkpoint_gate(
                direct_dir=direct_dir,
                label="settings",
                leg="leg20",
                tracked_materials=["EMC_A01"],
                ed_snapshot_fn=_snap,
                ed_refresh_fn=lambda: refreshed.__setitem__("count", refreshed["count"] + 1),
                confirm_fn=lambda changes: True,
                wait_fn=_wait_and_simulate_user_edit,
                in_flight=True,
            )
        self.assertIn("cte", ctx.exception.scopes)
        self.assertEqual(refreshed["count"], 1)

    def test_run_direct_study_adopts_gui_edit_during_pause_and_solves_with_new_cte(self) -> None:
        direct_dir = os.path.join(self.proj, "03_runs", "direct")
        os.makedirs(direct_dir, exist_ok=True)
        # Pause right before the first 'solve' checkpoint
        with open(os.path.join(direct_dir, "pause_request"), "w", encoding="utf-8") as f:
            json.dump({"stop_at": "solve", "leg": "leg20"}, f)

        cfg = self._base_direct_cfg()
        cfg["temps_c"] = [25.0]
        cfg["verify_legs"] = []
        cfg["doe_legs"] = []
        cfg["rounds_plan_ppm"] = {"25": [15.5]}
        cfg["measured_uz_range_um"] = {"25": {"leg20": 26.4}}

        live_cte_per_c = {"EMC_A01": 1.55e-5}
        seen_solve_ctes: List[float] = []
        refresh_calls = {"n": 0}

        def ed_set(mat: str, temp: float, cte_ppm: float) -> Dict[str, Any]:
            live_cte_per_c[mat] = float(cte_ppm) * 1.0e-6
            return {"updated": True}

        def ed_snap(mat: str) -> Dict[str, Any]:
            return {
                "tref_c": 175.0,
                "density_kg_m3": 1950.0,
                "elasticity_table": [{"temp_c": 25.0, "youngs_pa": 2.1183e10, "poissons_ratio": 0.235}],
                "secant_cte_table": [{"temp_c": 25.0, "cte_per_c": live_cte_per_c[mat]}],
            }

        def pause_wait() -> None:
            # User edits EMC_A01 25C CTE in Workbench GUI from 15.5 -> 12.8 ppm/C and resumes!
            live_cte_per_c["EMC_A01"] = 1.28e-5
            pr = os.path.join(direct_dir, "pause_request")
            if os.path.exists(pr):
                os.remove(pr)

        def solve_fn(leg: str, temp: float, mat: str, cte_ppm: float, rnd: int, prep: bool, out_dir: str) -> Dict[str, Any]:
            seen_solve_ctes.append(cte_ppm)
            return {"uz_range_um": 26.4 if abs(cte_ppm - 12.8) < 1e-4 else 60.0, "status": "PASS"}

        summary = CD.run_direct_study(
            self.proj,
            cfg,
            solve_fn,
            ed_set,
            ed_snap,
            lambda: {"saved": True},
            ed_refresh_fn=lambda: refresh_calls.__setitem__("n", refresh_calls["n"] + 1),
            confirm_fn=lambda changes: True,
            pause_wait_fn=pause_wait,
        )
        # Empty verify_legs cannot pass overall verification (P0 #03), while calibration adopted 12.8 and converged!
        self.assertEqual(summary["temps"]["25"]["verdict"], "CONVERGED")
        self.assertFalse(summary["verify_ok"])
        self.assertEqual(summary["overall"], "NOT_CONVERGED")
        self.assertEqual(seen_solve_ctes, [12.8])
        self.assertAlmostEqual(summary["temps"]["25"]["final_cte_ppm"], 12.8, places=4)
        self.assertGreaterEqual(refresh_calls["n"], 1)
        entries = IL.read_interrupts_since(direct_dir, 0)
        self.assertTrue(any(e["source"] == "gui_edit" and e["op"] == "set_cte" for e in entries))

    def test_build_live_solve_fn_reuse_full_slots_fail_closed_and_auto_refresh(self) -> None:
        calls: List[Dict[str, Any]] = []
        created_sys = {"n": 0}

        class _FakeClient:
            def create_static_structural(self, **kw: Any) -> Dict[str, Any]:
                created_sys["n"] += 1
                raise AssertionError("build_live_solve_fn must reuse direct_build systems!")

        mode_holder = {"mode": "ok"}

        def _fake_pipeline(raw_plan: Dict[str, Any], out_dir: str, mock: bool, override_slots: tuple, client: Any, allow_safe_core_fallback: bool = False) -> int:
            self.assertFalse(mock)
            self.assertTrue(allow_safe_core_fallback)
            calls.append({"system_name": raw_plan["system_name"], "slots": list(override_slots), "out_dir": out_dir})
            os.makedirs(out_dir, exist_ok=True)
            if mode_holder["mode"] == "ok":
                with open(os.path.join(out_dir, "result.json"), "w", encoding="utf-8") as f:
                    json.dump({"status": "PASS", "uz_range_um": 26.4, "signed_bow_um": -23.1, "mesh_fingerprint": {"nodes": 3339}}, f)
                return 0
            if mode_holder["mode"] == "missing_result":
                return 0
            with open(os.path.join(out_dir, "fail_diag.json"), "w", encoding="utf-8") as f:
                json.dump({"failure_category": "SOLVER_ERROR", "error": "boom"}, f)
            return 4

        dcfg = {"system_map": {"leg20": "SYS", "leg21": "SYS 1"}, "tref_c": 175.0, "cores": 4}
        solve_fn = CD.build_live_solve_fn(_FakeClient(), dcfg, pipeline_fn=_fake_pipeline)

        # 1. prep_needed=True -> full slots (skipping ed_materials)
        r_full = solve_fn("leg20", 25.0, "EMC_A01", 12.0, 1, True, os.path.join(self.tmpdir, "lv_full"))
        self.assertEqual(r_full["status"], "PASS")
        self.assertEqual(r_full["source"], "real_solve")
        self.assertEqual(r_full["mesh_nodes"], 3339)
        self.assertEqual(r_full["slots_used"], ["import_trace", "mesh", "settings", "solve", "results"])
        self.assertEqual(r_full["system_name"], "SYS")

        # 2. prep_needed=False -> mesh reuse slots
        r_reuse = solve_fn("leg21", 25.0, "EMC_A01", 12.0, 2, False, os.path.join(self.tmpdir, "lv_reuse"))
        self.assertEqual(r_reuse["status"], "PASS")
        self.assertEqual(r_reuse["slots_used"], ["import_trace", "settings", "solve", "results"])
        self.assertEqual(r_reuse["system_name"], "SYS 1")

        # 3. Missing system_map entry -> FAIL
        r_miss_sys = solve_fn("leg99", 25.0, "EMC_A01", 12.0, 1, True, os.path.join(self.tmpdir, "lv_nosys"))
        self.assertEqual(r_miss_sys["status"], "FAIL")
        self.assertIn("SYSTEM_MAP_MISSING", r_miss_sys["reason"])

        # 4. Pipeline rc != 0 -> FAIL (never falls back to mock)
        mode_holder["mode"] = "rc_fail"
        r_rc = solve_fn("leg20", 25.0, "EMC_A01", 12.0, 3, False, os.path.join(self.tmpdir, "lv_rcfail"))
        self.assertEqual(r_rc["status"], "FAIL")
        self.assertIn("PIPELINE_RC_4", r_rc["reason"])

        # 5. Missing result.json -> FAIL
        mode_holder["mode"] = "missing_result"
        r_nores = solve_fn("leg20", 25.0, "EMC_A01", 12.0, 4, False, os.path.join(self.tmpdir, "lv_nores"))
        self.assertEqual(r_nores["status"], "FAIL")
        self.assertIn("MISSING_RESULT_JSON", r_nores["reason"])
        self.assertEqual(created_sys["n"], 0)

        # 6. Verify default plan (body_map key!) passes REAL warpage_pipeline.validate_and_normalize_plan
        captured_plans: List[Dict[str, Any]] = []

        def _capture_pipeline(raw_plan: Dict[str, Any], out_dir: str, mock: bool, override_slots: tuple, client: Any, allow_safe_core_fallback: bool = False) -> int:
            self.assertTrue(allow_safe_core_fallback)
            captured_plans.append(json.loads(json.dumps(raw_plan)))
            os.makedirs(out_dir, exist_ok=True)
            with open(os.path.join(out_dir, "result.json"), "w", encoding="utf-8") as f:
                json.dump({"status": "PASS", "uz_range_um": 26.4, "signed_bow_um": -23.1, "mesh_fingerprint": {"nodes": 3339}}, f)
            return 0

        min_cfg = {
            "system_map": {"leg20": "SYS"},
            "tref_c": 175.0,
            "body_map": {"Substrate": "SUB_CORE_A", "Die": "SI_DIE", "EMC": "EMC_A01"},
            "cores": 4,
        }
        s_min = CD.build_live_solve_fn(_FakeClient(), min_cfg, pipeline_fn=_capture_pipeline)
        r_min = s_min("leg20", 25.0, "EMC_A01", 11.7, 1, True, os.path.join(self.tmpdir, "lv_min"))
        self.assertEqual(r_min["status"], "PASS")
        self.assertEqual(captured_plans[-1]["materials"]["body_map"], min_cfg["body_map"])
        self.assertNotIn("body_material_map", captured_plans[-1]["materials"])
        # Validate against real warpage_pipeline.validate_and_normalize_plan when warpage-atoms is present
        repo_root = C.resolve_repo_root()
        atoms_dir = os.path.join(repo_root, "skills", "warpage-atoms", "scripts")
        if os.path.isdir(atoms_dir):
            if atoms_dir not in sys.path:
                sys.path.insert(0, atoms_dir)
            import warpage_pipeline as WP
            _, v_errs, _ = WP.validate_and_normalize_plan(
                captured_plans[-1],
                override_slots=("import_trace", "mesh", "settings", "solve", "results"),
            )
            self.assertEqual(v_errs, [], f"Default plan failed real validate_and_normalize_plan: {v_errs}")

        # 7. Verify base_plans_by_leg strips anf_path / scdoc_path / source='geometry_file' on system reuse
        dirty_cfg = {
            "system_map": {"leg20": "SYS"},
            "plans_by_leg": {
                "leg20": {
                    "geometry": {"source": "geometry_file", "scdoc_path": "C:/x/a.scdoc", "anf_path": "C:/x/a.anf", "quarter_symmetry": True},
                    "materials": {"tref_c": 175.0, "body_map": {"Substrate": "SUB_CORE_A"}},
                }
            },
        }
        s_dirty = CD.build_live_solve_fn(_FakeClient(), dirty_cfg, pipeline_fn=_capture_pipeline)
        r_dirty = s_dirty("leg20", 25.0, "EMC_A01", 11.7, 1, False, os.path.join(self.tmpdir, "lv_dirty"))
        self.assertEqual(r_dirty["status"], "PASS")
        g_after = captured_plans[-1]["geometry"]
        self.assertNotIn("anf_path", g_after)
        self.assertNotIn("scdoc_path", g_after)
        self.assertNotIn("source", g_after)

        # 8. Verify run_direct_study auto-calls ed_refresh_fn right after ed_set_cte_fn & charges budget once per solve
        events: List[str] = []
        cfg = self._base_direct_cfg()
        cfg["cal_legs"] = ["leg20"]
        cfg["verify_legs"] = []
        cfg["doe_legs"] = []
        cfg["temps_c"] = [25.0]
        cfg["rounds_plan_ppm"] = {"25": [11.7]}
        CD.run_direct_study(
            self.proj,
            cfg,
            lambda leg, t, m, c, rnd, prep, odir: (events.append("solve"), {"status": "PASS", "uz_range_um": 26.4})[1],
            lambda m, t, c: (events.append("set_cte"), {"updated": True})[1],
            lambda m: cfg["baseline_snapshots"][m],
            lambda: {"saved": True},
            ed_refresh_fn=lambda: events.append("refresh"),
        )
        # First set_cte MUST be immediately followed by refresh before solve!
        self.assertEqual(events[:3], ["set_cte", "refresh", "solve"])
        st = O._read_json(os.path.join(self.proj, "02_state", "state.json"))
        self.assertEqual(st["budget"]["consumed"], 1)

        # 9. Verify FAIL dict is NOT cached & does NOT raise KeyError; rc=5 refunds budget & sets BLOCKED_LICENSE
        proj_fail = os.path.join(self.tmpdir, "proj_fail")
        p_f = os.path.join(self.tmpdir, "pf.json")
        c_f = os.path.join(self.tmpdir, "cf.json")
        with open(p_f, "w", encoding="utf-8") as f:
            json.dump({"tref_c": 175.0, "input_files": []}, f)
        with open(c_f, "w", encoding="utf-8") as f:
            json.dump({"cases": []}, f)
        O.init_project(proj_fail, p_f, c_f, max_solves=5)
        O.lock_project(proj_fail, "qa")
        sum_fail = CD.run_direct_study(
            proj_fail,
            cfg,
            lambda leg, t, m, c, rnd, prep, odir: {"status": "FAIL", "reason": "PIPELINE_RC_4"},
            lambda m, t, c: {"updated": True},
            lambda m: cfg["baseline_snapshots"][m],
            lambda: {"saved": True},
        )
        self.assertEqual(sum_fail["overall"], "SOLVE_FAILED")
        self.assertIn("PIPELINE_RC_4", sum_fail["aborted_reason"])
        rs_fail = O._read_json(os.path.join(proj_fail, "03_runs", "direct", "resume_state.json"))
        self.assertEqual(rs_fail.get("solves") or {}, {})

        proj_lic = os.path.join(self.tmpdir, "proj_lic")
        O.init_project(proj_lic, p_f, c_f, max_solves=5)
        O.lock_project(proj_lic, "qa")
        sum_lic = CD.run_direct_study(
            proj_lic,
            cfg,
            lambda leg, t, m, c, rnd, prep, odir: {"status": "FAIL", "rc": 5, "failure_category": "BLOCKED_LICENSE", "reason": "NO_LIC"},
            lambda m, t, c: {"updated": True},
            lambda m: cfg["baseline_snapshots"][m],
            lambda: {"saved": True},
        )
        self.assertEqual(sum_lic["overall"], "BLOCKED_LICENSE")
        st_lic = O._read_json(os.path.join(proj_lic, "02_state", "state.json"))
        self.assertEqual(st_lic["budget"]["consumed"], 0)

        # 10. Verify normalize_direct_cfg supports project alias keys (layer_materials, body_materials, mesh.element_size_mm=0.04)
        norm_cfg = CD.normalize_direct_cfg({
            "layer_materials": {"Cu1": "Copper"},
            "body_materials": {"EMC": "EMC_A01"},
            "mesh": {"element_size_mm": 0.04, "element_order": "quadratic"},
            "solver": {"cores": 4},
        })
        self.assertEqual(norm_cfg["body_map"], {"Cu1": "Copper", "EMC": "EMC_A01"})
        self.assertAlmostEqual(norm_cfg["element_size_mm"], 0.04)
        self.assertEqual(norm_cfg["element_order"], "quadratic")
        self.assertEqual(norm_cfg["cores"], 4)


if __name__ == "__main__":
    unittest.main()
