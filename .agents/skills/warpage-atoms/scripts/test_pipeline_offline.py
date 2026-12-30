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
        ws_calls1 = [0]

        def _ws_solve1(**kw):
            ws_calls1[0] += 1
            return b_hpc1.run_mech_slot(**kw)

        rc_no_retry = WP.execute_warpage_plan(plan, out_no_retry, mock=False, client=b_hpc1, ws_inject_fn=_ws_solve1)
        self.assertEqual(rc_no_retry, 4)
        self.assertEqual(b_hpc1.solve_attempts, 1)
        self.assertEqual(ws_calls1[0], 1)

        # 3. With explicit allow_safe_core_fallback=True -> falls back to 4 cores once & writes autofix_note.json
        plan_fb = json.loads(json.dumps(plan))
        plan_fb["solver"]["allow_safe_core_fallback"] = True
        plan_fb["solver"]["hpc_precheck"] = False
        out_retry = os.path.join(self.tmpdir, "run_hpc_retry")
        b_hpc2 = _HpcCoreFailBridge()
        b_hpc2._current_out_dir = out_retry
        ws_calls2 = [0]

        def _ws_solve2(**kw):
            ws_calls2[0] += 1
            return b_hpc2.run_mech_slot(**kw)

        rc_retry = WP.execute_warpage_plan(plan_fb, out_retry, mock=False, client=b_hpc2, ws_inject_fn=_ws_solve2)
        self.assertEqual(rc_retry, 0)
        self.assertEqual(b_hpc2.solve_attempts, 2)
        self.assertEqual(ws_calls2[0], 2)
        self.assertTrue(os.path.isfile(os.path.join(out_retry, "autofix_note.json")))

    def test_wiring_scdoc_anf_pause_and_ws_channel_off_ui_thread(self) -> None:
        # 1. P0-1: non-mock solve MUST run via WS injector and NEVER appear in bridge.run_mech_slot calls!
        bridge_slots: List[str] = []
        ws_slots: List[str] = []
        out_ws = os.path.join(self.tmpdir, "ws_ok")

        class _NoSolveBridge:
            def ping(self) -> dict:
                return {"pong": True}
            def inspect_project(self) -> dict:
                return {"systems": [{"name": "SYS"}]}
            def ed_upsert_material(self, **kw) -> dict:
                return {"material_name": kw["material_name"]}
            def sync_and_open_mechanical(self, **kw) -> dict:
                return {"ok": True}
            def run_mech_slot(self, slot_name: str, **kw) -> dict:
                bridge_slots.append(slot_name)
                if slot_name == "solve":
                    raise AssertionError("P0-1 VIOLATION: solve must NEVER call bridge.run_mech_slot!")
                if slot_name == "import_trace":
                    return {"slot_data": {"slot_ok": True, "material_audit_verdict": "VERIFIED", "thermal_condition": {"active_count": 1}}}
                if slot_name == "results":
                    pts = [[float(x), float(y), 0.0, 15.0 - 0.3 * (x * x + y * y)] for x in range(5) for y in range(5)]
                    with open(os.path.join(out_ws, "surface_nodes.json"), "w", encoding="utf-8") as sf:
                        json.dump({"nodes": pts}, sf)
                    return {"slot_data": {"slot_ok": True, "uz_max_um": 15.0, "uz_min_um": 3.0, "uz_range_um": 12.0, "mesh_nodes": 500, "mesh_elements": 80, "thermal_condition_count": 1}}
                return {"slot_data": {"slot_ok": True}}

        def _fake_ws(slot_name: str, **kw) -> dict:
            ws_slots.append(slot_name)
            return {"channel": "ws", "slot_data": {"slot_ok": True, "preview_uz_range_um": 12.0}}

        plan_ws = WP.load_default_plan()
        plan_ws.setdefault("solve", {})["channel"] = "bridge"  # even --channel bridge auto-routes solve to WS!
        rc_ws = WP.execute_warpage_plan(plan_ws, out_ws, mock=False, client=_NoSolveBridge(), ws_inject_fn=_fake_ws)
        self.assertEqual(rc_ws, 0)
        self.assertEqual(ws_slots, ["solve"])
        self.assertNotIn("solve", bridge_slots)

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

    def test_pipeline_level_solve_out_autofix_10_to_8_and_stale_guard(self) -> None:
        import time

        proj_wbpj = os.path.join(self.tmpdir, "pipe_hpc.wbpj")
        so_dir = os.path.join(self.tmpdir, "pipe_hpc_files", "dp0", "SYS-6", "MECH")
        os.makedirs(so_dir, exist_ok=True)
        so_file = os.path.join(so_dir, "solve.out")

        class _GenericErrSolveBridge:
            def __init__(self, out_dir: str, stale: bool = False) -> None:
                self.out_dir = out_dir
                self.stale = stale
                self.solve_attempts = 0
                self.settings_scripts: list[str] = []

            def ping(self) -> dict:
                return {"pong": True}

            def inspect_project(self) -> dict:
                return {"systems": [{"name": "SYS 6"}], "project_path": proj_wbpj, "wbpj_path": proj_wbpj}

            def ed_upsert_material(self, **kw) -> dict:
                return {"material_name": kw.get("material_name")}

            def sync_and_open_mechanical(self, **kw) -> dict:
                return {"ok": True}

            def run_mech_slot(self, slot_name: str, script_code: str = "", **kw) -> dict:
                if slot_name == "import_trace":
                    return {"slot_data": {"slot_ok": True, "material_audit_verdict": "VERIFIED", "thermal_condition": {"active_count": 1}}}
                if slot_name == "mesh":
                    return {"slot_data": {"slot_ok": True, "mesh_nodes": 500, "mesh_elements": 80}}
                if slot_name == "settings":
                    self.settings_scripts.append(script_code)
                    return {"slot_data": {"slot_ok": True}}
                if slot_name == "solve":
                    self.solve_attempts += 1
                    if self.solve_attempts == 1:
                        with open(so_file, "w", encoding="utf-8") as f:
                            f.write("ANSYS LICENSE MANAGER ERROR: Not enough Ansys Mechanical APDL - HPC licenses 10/8\nwhybad= -1070\n")
                        if self.stale:
                            old_t = time.time() - 3600.0
                            os.utime(so_file, (old_t, old_t))
                        # Generic Mechanical error (contains NO 'hpc' keyword!)
                        raise RuntimeError("An unknown error occurred during solution...")
                    return {"slot_data": {"slot_ok": True}}
                if slot_name == "results":
                    nodes = [[float(x), float(y), 0.0, 15.0 - 0.3 * (x * x + y * y)] for x in range(6) for y in range(6)]
                    with open(os.path.join(self.out_dir, "surface_nodes.json"), "w", encoding="utf-8") as sf:
                        json.dump({"nodes": nodes}, sf)
                    return {
                        "slot_data": {
                            "slot_ok": True,
                            "surface_node_count": len(nodes),
                            "uz_max_um": 15.0,
                            "uz_min_um": 0.0,
                            "uz_range_um": 15.0,
                            "mesh_nodes": 500,
                            "mesh_elements": 80,
                            "thermal_condition_count": 1,
                            "reaction_force_z_n": 0.0,
                        }
                    }
                raise ValueError(slot_name)

        # (a) Fresh solve.out (10/8) + generic error -> MUST autofix to 8 cores & retry once!
        out_fresh = os.path.join(self.tmpdir, "pipe_hpc_fresh")
        plan_f = WP.load_default_plan()
        plan_f["system_name"] = "SYS 6"
        plan_f["solver"]["cores"] = 10
        plan_f["solver"]["allow_safe_core_fallback"] = True
        plan_f["solver"]["hpc_precheck"] = False
        br_fresh = _GenericErrSolveBridge(out_fresh, stale=False)
        rc_fresh = WP.execute_warpage_plan(
            plan_f, out_fresh, mock=False, client=br_fresh, ws_inject_fn=lambda **kw: br_fresh.run_mech_slot(**kw)
        )
        self.assertEqual(rc_fresh, 0)
        self.assertEqual(br_fresh.solve_attempts, 2)
        with open(os.path.join(out_fresh, "autofix_note.json"), "r", encoding="utf-8") as nf:
            note = json.load(nf)
        self.assertEqual(note["original_cores"], 10)
        self.assertEqual(note["fallback_cores"], 8)
        self.assertEqual(note["avail"], 8)
        self.assertIn("8", br_fresh.settings_scripts[-1])

        # (b) Stale solve.out (mtime older than solve start) -> MUST NOT autofix!
        out_stale = os.path.join(self.tmpdir, "pipe_hpc_stale")
        plan_s = json.loads(json.dumps(plan_f))
        br_stale = _GenericErrSolveBridge(out_stale, stale=True)
        rc_stale = WP.execute_warpage_plan(
            plan_s, out_stale, mock=False, client=br_stale, ws_inject_fn=lambda **kw: br_stale.run_mech_slot(**kw)
        )
        self.assertEqual(rc_stale, 4)
        self.assertEqual(br_stale.solve_attempts, 1)
        with open(os.path.join(out_stale, "fail_diag.json"), "r", encoding="utf-8") as df:
            fd = json.load(df)
        self.assertTrue((fd.get("solve_out_check") or {}).get("stale"))

    def test_anf_fail_closed_19_body_mapping_and_largest_bottom_face(self) -> None:
        import metrics_atoms as M

        # 1. P0-4: bottom = 44 mm^2 inner window + 4.8 mm^2 outer rim -> MUST pick ONLY 44 mm^2 face
        faces = [
            {"id": 101, "z_min": 0.0, "z_max": 0.0, "area_mm2": 44.0},
            {"id": 102, "z_min": 0.0, "z_max": 0.0, "area_mm2": 4.8},
            {"id": 201, "z_min": 0.68, "z_max": 0.68, "area_mm2": 48.8},
        ]
        sel = M.select_largest_coplanar_face(faces, measure_surface="bottom")
        self.assertEqual(sel["selected_face_id"], 101)
        self.assertAlmostEqual(sel["selected_face_area_mm2"], 44.0)
        self.assertEqual(sel["excluded_coplanar_ids"], [102])

        # 2. P0-3: 19-body + copper layer_materials / body_materials accepted by validate_and_normalize_plan
        plan19 = WP.load_default_plan()
        plan19["materials"].pop("body_map", None)
        plan19["materials"]["layer_materials"] = {f"Layer_{i}": "Copper" if i % 2 == 0 else "Prepreg" for i in range(1, 10)}
        plan19["materials"]["body_materials"] = {f"Body_{i}": "EMC_A01" for i in range(10, 20)}
        norm19, errs19, _ = WP.validate_and_normalize_plan(plan19)
        self.assertEqual(errs19, [])
        self.assertEqual(len(norm19["materials"]["body_map"]), 19)

        # 3. P0-1: --anf requested but import_trace returns SKIPPED_NO_TRACE -> fail-closed TRACE_NOT_IMPORTED (rc=3)
        anf_p = os.path.join(self.tmpdir, "real_like.anf")
        with open(anf_p, "w", encoding="utf-8") as f:
            f.write("ANF_STUB")

        class _NoTraceBridge:
            def __init__(self, out_dir: str) -> None:
                self.out_dir = out_dir

            def ping(self) -> dict:
                return {"pong": True}

            def inspect_project(self) -> dict:
                return {"systems": []}

            def create_static_structural(self, **kw) -> dict:
                return {"system_name": "SYS"}

            def create_external_data(self, disp: str, path: str) -> dict:
                return {"system_name": "SYS_ED"}

            def transfer_external_data_to_setup(self, src: str, dst: str, target_component: str = "Setup") -> dict:
                return {"linked": True}

            def build_parametric_sip_1q(self, **kw) -> dict:
                return {"ok": True}

            def ed_upsert_material(self, **kw) -> dict:
                return {"ok": True}

            def sync_and_open_mechanical(self, **kw) -> dict:
                return {"ok": True}

            def run_mech_slot(self, slot_name: str, **kw) -> dict:
                if slot_name == "import_trace":
                    return {"slot_data": {"slot_ok": True, "trace_status": "SKIPPED_NO_TRACE", "trace_candidates": [], "material_audit_verdict": "VERIFIED"}}
                if slot_name == "results":
                    with open(os.path.join(self.out_dir, "surface_nodes.json"), "w", encoding="utf-8") as sf:
                        json.dump({"nodes": [[0.0, 0.0, 0.0, 1.0], [5.0, 5.0, 0.0, 10.0]]}, sf)
                    return {"slot_data": {"slot_ok": True, "uz_max_um": 10.0, "uz_min_um": 1.0, "uz_range_um": 9.0}}
                return {"slot_data": {"slot_ok": True}}

        out_anf = os.path.join(self.tmpdir, "anf_fail_closed")
        plan_anf = WP.load_default_plan()
        plan_anf.setdefault("geometry", {})["anf_path"] = anf_p
        rc_anf = WP.execute_warpage_plan(plan_anf, out_anf, mock=False, client=_NoTraceBridge(out_anf))
        self.assertEqual(rc_anf, 3)
        with open(os.path.join(out_anf, "fail_diag.json"), "r", encoding="utf-8") as df:
            fd = json.load(df)
        self.assertEqual(fd["failure_category"], "TRACE_NOT_IMPORTED")
        self.assertIsNotNone(fd.get("external_data"))

    def test_checkpoint_resume_manual_geometry_and_reuse_wbpj_guard(self) -> None:
        # 1. --reuse-wbpj missing file fails closed (rc=2)
        rc_miss = WP.run_pipeline_cli(["--out-dir", os.path.join(self.tmpdir, "miss_wbpj"), "--reuse-wbpj", "no_such.wbpj", "--mock"])
        self.assertEqual(rc_miss, 2)

        # 2. --manual-geometry triggers mandatory waiting_geometry.flag even with auto=True
        seen = []

        def _wait(wf: str, cf: str) -> None:
            seen.append(os.path.basename(wf))
            with open(cf, "w", encoding="utf-8") as f:
                f.write("CONTINUE\n")

        p_mg = WP.load_default_plan()
        p_mg.setdefault("geometry", {})["manual_geometry"] = True
        out_mg = os.path.join(self.tmpdir, "run_mg")
        rc_mg = WP.execute_warpage_plan(p_mg, out_mg, mock=True, auto=True, pause_wait_fn=_wait)
        self.assertEqual(rc_mg, 0)
        self.assertIn("waiting_geometry.flag", seen)
        self.assertTrue(os.path.isfile(os.path.join(out_mg, "checkpoint_manifest.json")))

        # 3. Completed PASS directory stays immutable even with --resume!
        rc_pass_res = WP.execute_warpage_plan(p_mg, out_mg, mock=True, resume=True, pause_wait_fn=_wait)
        self.assertEqual(rc_pass_res, 2)

        # 4. Incomplete directory (failed at solve) resumes & skips already-completed slots
        out_res = os.path.join(self.tmpdir, "run_resume")
        ran_slots = []
        fail_once = {"solve": True}

        class _FailOnceBridge:
            def ping(self) -> dict:
                return {"pong": True}

            def inspect_project(self) -> dict:
                return {"systems": [{"name": "SYS"}]}

            def ed_upsert_material(self, **kw) -> dict:
                return {"ok": True}

            def sync_and_open_mechanical(self, **kw) -> dict:
                return {"ok": True}

            def run_mech_slot(self, slot_name: str, result_file: str = "", **kw) -> dict:
                ran_slots.append(slot_name)
                if slot_name == "solve" and fail_once["solve"]:
                    fail_once["solve"] = False
                    raise RuntimeError("transient_boom")
                data = {"slot_ok": True, "material_audit_verdict": "VERIFIED", "thermal_condition": {"active_count": 1}}
                if slot_name == "results":
                    nodes = [[float(x), float(y), 0.0, 10.0 - 0.2 * (x * x + y * y)] for x in range(5) for y in range(5)]
                    with open(os.path.join(out_res, "surface_nodes.json"), "w", encoding="utf-8") as sf:
                        json.dump({"nodes": nodes}, sf)
                    data.update({"uz_max_um": 10.0, "uz_min_um": 0.0, "uz_range_um": 10.0, "mesh_nodes": 100, "mesh_elements": 20, "thermal_condition_count": 1, "reaction_force_z_n": 0.0})
                if result_file:
                    with open(result_file, "w", encoding="utf-8") as rf:
                        json.dump(data, rf)
                return {"slot_data": data}

        p_res = WP.load_default_plan()
        p_res["solver"]["hpc_precheck"] = False
        fb_once = _FailOnceBridge()
        rc1 = WP.execute_warpage_plan(
            p_res, out_res, mock=False, client=fb_once,
            ws_inject_fn=lambda **kw: fb_once.run_mech_slot(slot_name=kw["slot_name"], result_file=kw.get("result_json_path", "")),
        )
        self.assertEqual(rc1, 4)
        self.assertEqual(ran_slots, ["import_trace", "mesh", "settings", "solve"])

        ran_slots.clear()
        rc2 = WP.execute_warpage_plan(
            p_res, out_res, mock=False, client=fb_once, resume=True,
            ws_inject_fn=lambda **kw: fb_once.run_mech_slot(slot_name=kw["slot_name"], result_file=kw.get("result_json_path", "")),
        )
        self.assertEqual(rc2, 0)
        # import_trace, mesh, settings were skipped via checkpoint_manifest.json!
        self.assertEqual(ran_slots, ["solve", "results"])

    def test_subprocess_imported_cli_canonical_overrides_and_receipts(self) -> None:
        # 1. Calling probe_hpc_licenses(8) WITHOUT injecting lmstat_fn must NOT raise NameError('subprocess')
        pre = WP.probe_hpc_licenses(8)
        self.assertNotIn("subprocess", str(pre.get("reason", "")))
        self.assertTrue(pre["checked"])

        # 2. CLI --cores 8 / --dd-scope top / --trace-mat Copper / --clim-min / --clim-max MUST write canonical keys
        out_cli = os.path.join(self.tmpdir, "cli_canon")
        rc = WP.run_pipeline_cli([
            "--out-dir", out_cli,
            "--cores", "8",
            "--dd-scope", "top",
            "--trace-mat", "Copper",
            "--clim-min", "-15.0",
            "--clim-max", "25.0",
            "--mock",
        ])
        self.assertEqual(rc, 0)
        with open(os.path.join(out_cli, "request_plan.json"), "r", encoding="utf-8") as pf:
            rp = json.load(pf)
        self.assertEqual(rp["solver"]["cores"], 8)
        self.assertEqual(rp["metrology"]["measure_surface"], "top")
        self.assertEqual(rp["materials"]["trace_material"], "Copper")
        self.assertAlmostEqual(rp["metrology"]["clim_min_um"], -15.0)
        self.assertAlmostEqual(rp["metrology"]["clim_max_um"], 25.0)

        # 3. Real-bridge path with --cores 8 writes slot_receipts/hpc_precheck.json and includes in result.json
        out_pre = os.path.join(self.tmpdir, "cli_precheck_receipt")

        class _PreBridge:
            def ping(self) -> dict:
                return {"pong": True}

            def inspect_project(self) -> dict:
                return {"systems": [{"name": "SYS"}], "wbpj_path": os.path.join(out_pre, "p.wbpj")}

            def ed_upsert_material(self, **kw) -> dict:
                return {"ok": True}

            def sync_and_open_mechanical(self, **kw) -> dict:
                return {"ok": True}

            def run_mech_slot(self, slot_name: str, result_file: str = "", **kw) -> dict:
                data = {"slot_ok": True, "material_audit_verdict": "VERIFIED", "thermal_condition": {"active_count": 1}}
                if slot_name == "results":
                    nodes = [[float(x), float(y), 0.0, 10.0 - 0.2 * (x * x + y * y)] for x in range(5) for y in range(5)]
                    with open(os.path.join(out_pre, "surface_nodes.json"), "w", encoding="utf-8") as sf:
                        json.dump({"nodes": nodes}, sf)
                    data.update({"uz_max_um": 10.0, "uz_min_um": 0.0, "uz_range_um": 10.0, "mesh_nodes": 100, "mesh_elements": 20, "thermal_condition_count": 1, "reaction_force_z_n": 0.0})
                return {"slot_data": data}

        p8 = WP.load_default_plan()
        p8["solver"]["cores"] = 8
        pb8 = _PreBridge()
        rc8 = WP.execute_warpage_plan(
            p8, out_pre, mock=False, client=pb8,
            ws_inject_fn=lambda **kw: {"channel": "ws", "slot_data": {"slot_ok": True}},
        )
        self.assertEqual(rc8, 0)
        self.assertTrue(os.path.isfile(os.path.join(out_pre, "slot_receipts", "hpc_precheck.json")))
        with open(os.path.join(out_pre, "result.json"), "r", encoding="utf-8") as rf:
            r8 = json.load(rf)
        self.assertIsNotNone(r8.get("hpc_precheck"))
        self.assertEqual(r8["wbpj_path"], os.path.join(out_pre, "p.wbpj"))

    def test_hpc_precheck_multi_server_timeout_and_first_responding(self) -> None:
        import subprocess

        # 1. First server times out, second server has 10 issued / 2 in use (avail=8) -> approves 8!
        def _srv1_timeout_srv2_ok(feature: str, server: str) -> str:
            if server == "1055@bad_srv":
                raise subprocess.TimeoutExpired(cmd=["lmutil"], timeout=10)
            return "Users of anshpc:  (Total of 10 licenses issued;  Total of 2 licenses in use)"

        r_ok = WP.probe_hpc_licenses(
            8,
            lmstat_fn=_srv1_timeout_srv2_ok,
            servers=["1055@bad_srv", "1055@good_srv"],
        )
        self.assertFalse(r_ok["downgraded"])
        self.assertEqual(r_ok["approved_cores"], 8)
        self.assertEqual(r_ok["selected_server"], "1055@good_srv")
        self.assertEqual(r_ok["policy"], "first_responding")
        self.assertEqual([s["status"] for s in r_ok["servers_tried"]], ["timeout", "parse_ok"])

        # 2. All servers time out -> downgraded to 4, reason contains server names & timeout
        def _all_timeout(feature: str, server: str) -> str:
            raise subprocess.TimeoutExpired(cmd=["lmutil"], timeout=10)

        r_to = WP.probe_hpc_licenses(
            8,
            lmstat_fn=_all_timeout,
            servers=["1055@srv_a", "1055@srv_b"],
        )
        self.assertTrue(r_to["downgraded"])
        self.assertEqual(r_to["approved_cores"], 4)
        self.assertIn("1055@srv_a:timeout", r_to["reason"])
        self.assertIn("1055@srv_b:timeout", r_to["reason"])

        # 3. Multiple servers respond -> first_responding policy selects first server
        def _both_ok(feature: str, server: str) -> str:
            if server == "1055@first":
                return "Users of anshpc:  (Total of 12 licenses issued;  Total of 4 licenses in use)"
            return "Users of anshpc:  (Total of 20 licenses issued;  Total of 0 licenses in use)"

        r_both = WP.probe_hpc_licenses(8, lmstat_fn=_both_ok, servers=["1055@first", "1055@second"])
        self.assertEqual(r_both["selected_server"], "1055@first")
        self.assertEqual(r_both["available"], 8)
        self.assertEqual(len(r_both["servers_tried"]), 1)


if __name__ == "__main__":
    unittest.main()
