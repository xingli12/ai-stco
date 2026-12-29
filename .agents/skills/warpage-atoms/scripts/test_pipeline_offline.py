#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
TDD Tests for cases_build.py and warpage_pipeline.py (offline mock + simulated bridge error paths).
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import unittest

SCRIPTS_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, SCRIPTS_DIR)

import cases_build as CB
import warpage_pipeline as WP


class TestCasesBuildAndPipeline(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.mkdtemp(prefix="warpage_atoms_test_")

    def tearDown(self) -> None:
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_cases_build_preflight_and_plan_expansion(self) -> None:
        # Reject accidental 1/C CTE in material definition (Review P0 #1)
        bad_spec = {
            "tref_c": 175.0,
            "materials": [
                {
                    "name": "BAD_EMC",
                    "density_kg_m3": 1950.0,
                    "temps_c": [30.0, 260.0],
                    "youngs_mpa": [21000.0, 1500.0],
                    "poissons_ratio": [0.24, 0.24],
                    "secant_cte_ppm": [1.4e-5, 4.2e-5],
                }
            ],
            "body_map": {"Substrate": "BAD_EMC"},
            "cases": [{"case_id": "c1", "temp_c": 30.0}],
        }
        errors = CB.preflight_check_cases_spec(bad_spec)
        self.assertTrue(any("ppm/C" in e for e in errors))

        # Reject temp_c == tref_c (Review P2 #13)
        zero_dt_spec = {
            "tref_c": 175.0,
            "materials": [],
            "body_map": {"Substrate": "SUB_CORE_A", "Die": "SI_DIE", "EMC": "EMC_A01"},
            "use_sample_materials": True,
            "cases": [{"case_id": "c_tref", "temp_c": 175.0}],
        }
        errors2 = CB.preflight_check_cases_spec(zero_dt_spec)
        self.assertTrue(any("delta-T" in e or "tref_c" in e for e in errors2))

        # Valid spec expands cleanly into per-case plan JSON files
        good_spec = {
            "tref_c": 175.0,
            "use_sample_materials": True,
            "body_map": {"Substrate": "SUB_CORE_A", "Die": "SI_DIE", "EMC": "EMC_A01"},
            "cases": [
                {"case_id": "pop_a01_T25", "temp_c": 25.0, "measure_surface": "bottom"},
                {"case_id": "pop_a01_T250", "temp_c": 250.0, "measure_surface": "bottom"},
            ],
        }
        plans_dir = os.path.join(self.tmpdir, "_plans")
        written = CB.expand_cases_to_plans(good_spec, plans_dir)
        self.assertEqual(len(written), 2)
        for p in written:
            self.assertTrue(os.path.isfile(p))

    def test_pipeline_mock_full_and_immutable_dir_guard(self) -> None:
        plan_path = os.path.join(self.tmpdir, "plan_T25.json")
        default_plan = WP.load_default_plan()
        default_plan["case_id"] = "mock_T25"
        default_plan["boundary_and_load"]["temp_c"] = 25.0
        with open(plan_path, "w", encoding="utf-8") as f:
            json.dump(default_plan, f, ensure_ascii=False, indent=2)

        out_dir = os.path.join(self.tmpdir, "run_T25")
        rc = WP.run_pipeline_cli(["--atoms-plan", plan_path, "--out-dir", out_dir, "--mock"])
        self.assertEqual(rc, 0)

        res_file = os.path.join(out_dir, "result.json")
        self.assertTrue(os.path.isfile(res_file))
        self.assertTrue(os.path.isfile(os.path.join(out_dir, "request_plan.json")))
        self.assertTrue(os.path.isfile(os.path.join(out_dir, "actual_model_state.json")))
        self.assertTrue(os.path.isfile(os.path.join(out_dir, "surface_nodes.json")))

        with open(res_file, "r", encoding="utf-8") as f:
            res = json.load(f)
        self.assertEqual(res["status"], "PASS")
        self.assertEqual(res["source"], "mock")
        self.assertGreater(res["uz_range_um"], 1.0)
        self.assertIn("diagnostic_all_bodies", res)

        # Re-running against same out_dir must fail with exit code 2 (immutable run directory)
        rc_dup = WP.run_pipeline_cli(["--atoms-plan", plan_path, "--out-dir", out_dir, "--mock"])
        self.assertEqual(rc_dup, 2)

    def test_pipeline_license_blocked_and_autofix_policy(self) -> None:
        plan = WP.load_default_plan()
        plan["case_id"] = "err_test"

        # 1. License blocked -> exit code 5, no retry
        class _LicenseBlockedBridge:
            def __init__(self) -> None:
                self.calls = 0

            def ping(self) -> dict:
                return {"pong": True}

            def inspect_project(self) -> dict:
                return {"systems": [{"name": "SYS"}]}

            def ed_upsert_material(self, **kwargs) -> dict:
                self.calls += 1
                raise RuntimeError("ANSYS LICENSE MANAGER ERROR: No license available for ansys")

        out_lic = os.path.join(self.tmpdir, "run_lic")
        b_lic = _LicenseBlockedBridge()
        rc_lic = WP.execute_warpage_plan(plan, out_lic, mock=False, client=b_lic)
        self.assertEqual(rc_lic, 5)
        self.assertEqual(b_lic.calls, 1)
        with open(os.path.join(out_lic, "fail_diag.json"), "r", encoding="utf-8") as f:
            diag = json.load(f)
        self.assertEqual(diag["failure_category"], "BLOCKED_LICENSE")

        # 2. HPC core count failure: default allow_safe_core_fallback=False -> exit code 4, NO retry (Review P1 #9)
        class _HpcCoreFailBridge:
            def __init__(self) -> None:
                self.solve_attempts = 0

            def ping(self) -> dict:
                return {"pong": True}

            def inspect_project(self) -> dict:
                return {"systems": [{"name": "SYS"}]}

            def build_parametric_sip_1q(self, **kwargs) -> dict:
                return {"geometry_result": {"bodies": ["Substrate", "Die", "EMC"]}}

            def ed_upsert_material(self, **kwargs) -> dict:
                return {"material_name": kwargs["material_name"]}

            def sync_and_open_mechanical(self, **kwargs) -> dict:
                return {"current_model_state": "UpToDate"}

            def run_mech_slot(self, slot_name: str, **kwargs) -> dict:
                if slot_name == "import_trace":
                    return {
                        "slot_data": {
                            "slot_ok": True,
                            "material_audit_verdict": "VERIFIED",
                            "thermal_condition": {"active_count": 1, "temp_c": 30.0},
                        }
                    }
                if slot_name == "mesh":
                    return {"slot_data": {"slot_ok": True, "mesh_nodes": 500, "mesh_elements": 80}}
                if slot_name == "settings":
                    return {"slot_data": {"slot_ok": True}}
                if slot_name == "solve":
                    self.solve_attempts += 1
                    if self.solve_attempts == 1:
                        raise RuntimeError("Not enough HPC Parallel licenses for 16 cores")
                    return {"slot_data": {"slot_ok": True, "preview_uz_range_um": 12.5}}
                if slot_name == "results":
                    nodes = [[float(x), float(y), 0.0, 15.0 - 0.3 * (x * x + y * y)] for x in range(6) for y in range(6)]
                    s_path = os.path.join(self._current_out_dir, "surface_nodes.json")
                    with open(s_path, "w", encoding="utf-8") as sf:
                        json.dump({"nodes": nodes}, sf)
                    return {
                        "slot_data": {
                            "slot_ok": True,
                            "surface_node_count": len(nodes),
                            "uz_max_um": 15.0,
                            "uz_min_um": 0.0,
                            "uz_range_um": 15.0,
                            "diagnostic_all_bodies": {"dd_all_uz_max_um": 15.2, "dd_all_uz_min_um": -0.1, "dd_all_uz_range_um": 15.3},
                            "mesh_nodes": 500,
                            "mesh_elements": 80,
                            "thermal_condition_count": 1,
                            "reaction_force_z_n": 0.0,
                        }
                    }
                raise ValueError(slot_name)

        plan["solver"]["cores"] = 16
        plan["solver"]["allow_safe_core_fallback"] = False
        plan["solver"]["hpc_precheck"] = False
        out_no_retry = os.path.join(self.tmpdir, "run_hpc_no_retry")
        b_hpc1 = _HpcCoreFailBridge()
        b_hpc1._current_out_dir = out_no_retry
        rc_no_retry = WP.execute_warpage_plan(plan, out_no_retry, mock=False, client=b_hpc1)
        self.assertEqual(rc_no_retry, 4)
        self.assertEqual(b_hpc1.solve_attempts, 1)

        # 3. With explicit allow_safe_core_fallback=True -> falls back to 4 cores once & writes autofix_note.json
        plan_fb = json.loads(json.dumps(plan))
        plan_fb["solver"]["allow_safe_core_fallback"] = True
        plan_fb["solver"]["hpc_precheck"] = False
        out_retry = os.path.join(self.tmpdir, "run_hpc_retry")
        b_hpc2 = _HpcCoreFailBridge()
        b_hpc2._current_out_dir = out_retry
        rc_retry = WP.execute_warpage_plan(plan_fb, out_retry, mock=False, client=b_hpc2)
        self.assertEqual(rc_retry, 0)
        self.assertEqual(b_hpc2.solve_attempts, 2)
        self.assertTrue(os.path.isfile(os.path.join(out_retry, "autofix_note.json")))

    def test_wiring_scdoc_anf_pause_and_ws_fail_closed(self) -> None:
        # 1. --channel ws MUST fail closed (exit 2) on non-mock execution
        plan_ws = WP.load_default_plan()
        plan_ws.setdefault("solve", {})["channel"] = "ws"
        rc_ws = WP.execute_warpage_plan(plan_ws, os.path.join(self.tmpdir, "ws_fail"), mock=False)
        self.assertEqual(rc_ws, 2)

        # 2. --scdoc and --anf missing files fail closed (exit 2)
        rc_miss = WP.run_pipeline_cli(["--out-dir", os.path.join(self.tmpdir, "miss_sc"), "--scdoc", "no_such.scdoc", "--mock"])
        self.assertEqual(rc_miss, 2)
        rc_miss_anf = WP.run_pipeline_cli(["--out-dir", os.path.join(self.tmpdir, "miss_anf"), "--anf", "no_such.anf", "--mock"])
        self.assertEqual(rc_miss_anf, 2)

        # 3. Valid --scdoc & --anf in mock record staged paths cleanly
        anf_p = os.path.join(self.tmpdir, "trace.anf")
        scdoc_p = os.path.join(self.tmpdir, "pkg.scdoc")
        for fp in (anf_p, scdoc_p):
            with open(fp, "w", encoding="utf-8") as f:
                f.write("MOCK")
        out_in = os.path.join(self.tmpdir, "run_inputs")
        rc_in = WP.run_pipeline_cli(["--out-dir", out_in, "--anf", anf_p, "--scdoc", scdoc_p, "--mock"])
        self.assertEqual(rc_in, 0)
        with open(os.path.join(out_in, "slot_receipts", "import_trace.json"), "r", encoding="utf-8") as rf:
            it_rec = json.load(rf)
        self.assertEqual(it_rec["anf_staged"], os.path.abspath(anf_p))
        self.assertEqual(it_rec["scdoc_source"], os.path.abspath(scdoc_p))
        with open(os.path.join(out_in, "request_plan.json"), "r", encoding="utf-8") as pf:
            rp = json.load(pf)
        self.assertEqual(rp["geometry"]["source"], "geometry_file")
        self.assertEqual(rp["geometry"]["scdoc_path"], os.path.abspath(scdoc_p))

        # 4. --no-auto / buddy pause triggers wait_for_slot_continue() and writes/clears waiting_<slot>.flag
        paused_slots = []

        def _fake_wait(wait_flag: str, cont_flag: str) -> None:
            self.assertTrue(os.path.isfile(wait_flag))
            paused_slots.append(os.path.basename(wait_flag))
            with open(cont_flag, "w", encoding="utf-8") as cf:
                cf.write("CONTINUE\n")

        plan_p = WP.load_default_plan()
        plan_p["lifecycle"] = {"mode": "buddy"}
        rc_p = WP.execute_warpage_plan(
            plan_p,
            os.path.join(self.tmpdir, "run_pause"),
            mock=True,
            auto=True,  # mandatory geometry pause + buddy slots must STILL pause!
            pause_wait_fn=_fake_wait,
        )
        self.assertEqual(rc_p, 0)
        self.assertIn("waiting_geometry.flag", paused_slots)
        self.assertIn("waiting_solve.flag", paused_slots)

    def test_reuse_existing_system_rejects_anf_scdoc_and_triggers_geom_pause(self) -> None:
        anf_p = os.path.join(self.tmpdir, "reuse.anf")
        with open(anf_p, "w", encoding="utf-8") as f:
            f.write("MOCK")

        class _ReuseBridge:
            def ping(self) -> dict:
                return {"pong": True}

            def inspect_project(self) -> dict:
                return {"systems": [{"name": "SYS"}]}

            def ed_upsert_material(self, **kwargs) -> dict:
                return {"material_name": kwargs["material_name"]}

            def sync_and_open_mechanical(self, **kwargs) -> dict:
                return {"ok": True}

            def run_mech_slot(self, slot_name: str, **kwargs) -> dict:
                raise RuntimeError(f"stop_at_{slot_name}")

        # (a) Reusing existing SYS with --anf MUST fail closed (REUSE_SYSTEM_INPUT_CONFLICT)
        plan_bad = WP.load_default_plan()
        plan_bad.setdefault("geometry", {})["anf_path"] = anf_p
        out_bad = os.path.join(self.tmpdir, "reuse_conflict")
        rc_bad = WP.execute_warpage_plan(plan_bad, out_bad, mock=False, client=_ReuseBridge())
        self.assertNotEqual(rc_bad, 0)
        with open(os.path.join(out_bad, "fail_diag.json"), "r", encoding="utf-8") as df:
            diag = json.load(df)
        self.assertIn("REUSE_SYSTEM_INPUT_CONFLICT", diag["error"])

        # (b) Reusing existing SYS without --anf/--scdoc MUST still trigger mandatory geometry pause!
        seen_flags = []

        def _fake_wait(wait_flag: str, cont_flag: str) -> None:
            seen_flags.append(os.path.basename(wait_flag))
            with open(cont_flag, "w", encoding="utf-8") as cf:
                cf.write("CONTINUE\n")

        plan_ok = WP.load_default_plan()
        plan_ok.setdefault("geometry", {})["pause_geometry"] = True
        out_ok = os.path.join(self.tmpdir, "reuse_geom_pause")
        WP.execute_warpage_plan(
            plan_ok,
            out_ok,
            mock=False,
            client=_ReuseBridge(),
            auto=True,
            pause_wait_fn=_fake_wait,
        )
        self.assertIn("waiting_geometry.flag", seen_flags)

    def test_hpc_precheck_solve_out_parse_stale_guard_and_dynamic_fallback(self) -> None:
        import time

        # 1. SYS name mapping ('SYS 6' -> 'SYS-6')
        so_path = WP.resolve_solve_out_path(r"C:\proj\pkg.wbpj", "SYS 6")
        self.assertTrue(so_path.replace("\\", "/").endswith("pkg_files/dp0/SYS-6/MECH/solve.out"))

        # 2. Precheck: avail=8 & requested=10 -> downgrade to 4 (1 core = 1 anshpc)
        lm_8 = lambda feat: "Users of anshpc:  (Total of 12 licenses issued;  Total of 4 licenses in use)"
        pre_fail = WP.probe_hpc_licenses(10, lmstat_fn=lm_8)
        self.assertTrue(pre_fail["downgraded"])
        self.assertEqual(pre_fail["approved_cores"], 4)
        self.assertEqual(pre_fail["available"], 8)

        # Precheck: avail=10 & requested=10 -> approve 10
        lm_10 = lambda feat: "Users of anshpc:  (Total of 12 licenses issued;  Total of 2 licenses in use)"
        pre_ok = WP.probe_hpc_licenses(10, lmstat_fn=lm_10)
        self.assertFalse(pre_ok["downgraded"])
        self.assertEqual(pre_ok["approved_cores"], 10)

        # Precheck: probe error when cores>4 -> fail-closed to 4
        pre_err = WP.probe_hpc_licenses(8, lmstat_fn=lambda feat: (_ for _ in ()).throw(RuntimeError("lmutil missing")))
        self.assertTrue(pre_err["downgraded"])
        self.assertEqual(pre_err["approved_cores"], 4)

        # 3. Dynamic fallback formula: 10/8 -> 8 cores (NOT hardcoded 4)
        self.assertEqual(WP.compute_hpc_fallback_cores(10, 8), 8)
        self.assertEqual(WP.compute_hpc_fallback_cores(10, 2), 4)
        self.assertEqual(WP.compute_hpc_fallback_cores(6, None), 4)

        # 4. solve.out parser + stale mtime guard
        fake_so = os.path.join(self.tmpdir, "solve.out")
        with open(fake_so, "w", encoding="utf-8") as f:
            f.write(
                "*** ERROR ***\n"
                "ANSYS LICENSE MANAGER ERROR: Not enough Ansys Mechanical APDL - HPC licenses 10/8\n"
                "whybad= -1070\n"
            )
        now = time.time()
        fresh = WP.parse_hpc_license_from_solve_out(fake_so, min_mtime=now - 5.0)
        self.assertTrue(fresh["matched"])
        self.assertEqual(fresh["requested"], 10)
        self.assertEqual(fresh["available"], 8)
        self.assertIn("-1070", fresh["whybad"])

        # Stale solve.out (mtime older than solve_start_ts) MUST be ignored
        stale = WP.parse_hpc_license_from_solve_out(fake_so, min_mtime=now + 60.0)
        self.assertFalse(stale["matched"])
        self.assertTrue(stale.get("stale"))


if __name__ == "__main__":
    unittest.main()
