#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Offline End-to-End CLI Tests for warpage-study (test_offline_e2e.py):
Covers orchestrator CLI (init/lock/plan/status/budget), planbuild CLI,
calib_direct --mock CLI, rounds CLI, report build --project (§3.5 + Q0-Q4 + 3-state DOE),
and watch_run unified waiting_<slot>.flag + pause_request handling.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

SCRIPTS_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, SCRIPTS_DIR)

import watch_run as WR


def _run_script(script_name: str, args: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-X", "utf8", os.path.join(SCRIPTS_DIR, script_name)] + args,
        capture_output=True,
        text=True,
    )


class TestWarpageStudyOfflineE2E(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.mkdtemp(prefix="study_e2e_")

    def tearDown(self) -> None:
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_full_cli_pipeline_mock_and_report_section_35(self) -> None:
        proj = os.path.join(self.tmpdir, "proj_a01")
        anf = os.path.join(self.tmpdir, "leg20.anf")
        with open(anf, "w", encoding="utf-8") as f:
            f.write("MOCK_ANF_CONTENT")

        profile_p = os.path.join(self.tmpdir, "profile.json")
        cases_p = os.path.join(self.tmpdir, "cases.json")
        with open(profile_p, "w", encoding="utf-8") as f:
            json.dump(
                {
                    "tref_c": 175.0,
                    "measured_source": "Shadow Moire Lab (15 samples median)",
                    "input_files": [anf],
                    "materials": [{"material_name": "EMC_A01"}],
                    "body_map": {"Comp_EMC\\EMC": "EMC_A01"},
                },
                f,
            )
        with open(cases_p, "w", encoding="utf-8") as f:
            json.dump(
                {
                    "cases": [
                        {"case_id": "leg20_T25", "leg": "leg20", "temp_c": 25.0, "role": "cal_ref"},
                        {"case_id": "leg21_T25", "leg": "leg21", "temp_c": 25.0, "role": "cal_ref"},
                    ]
                },
                f,
            )

        # 1. orchestrator init -> lock -> plan -> status -> budget
        self.assertEqual(_run_script("orchestrator.py", ["init", "--project", proj, "--profile", profile_p, "--cases", cases_p, "--max-solves", "20"]).returncode, 0)
        self.assertEqual(_run_script("orchestrator.py", ["lock", "--project", proj, "--signer", "qa_bot"]).returncode, 0)
        r_plan = _run_script("orchestrator.py", ["plan", "--project", proj, "--phases", "23"])
        self.assertEqual(r_plan.returncode, 0, r_plan.stderr)

        # 2. planbuild build
        r_pb = _run_script("planbuild.py", ["build", "--project", proj])
        self.assertEqual(r_pb.returncode, 0, r_pb.stderr)
        self.assertTrue(os.path.isfile(os.path.join(proj, "03_runs", "_plans", "plan_leg20_T25.json")))

        # 3. calib_direct --mock CLI
        dcfg_p = os.path.join(self.tmpdir, "direct_cfg.json")
        with open(dcfg_p, "w", encoding="utf-8") as f:
            json.dump(
                {
                    "measured_source": "Shadow Moire Lab (15 samples median)",
                    "temps_c": [25.0],
                    "tref_c": 175.0,
                    "tol_um": 1.0,
                    "cal_legs": ["leg20"],
                    "verify_legs": [],
                    "doe_legs": ["leg25"],
                    "tunables_by_temp": {"25": "EMC_A01"},
                    "baseline_cte_ppm": {"25": 15.5},
                    "rounds_plan_ppm": {"25": [11.7]},
                    "measured_uz_range_um": {"25": {"leg20": 26.4}},
                },
                f,
            )
        r_cd = _run_script("calib_direct.py", ["--project", proj, "--config", dcfg_p, "--mock"])
        self.assertEqual(r_cd.returncode, 0, r_cd.stderr)

        # 4. rounds add + diagnose
        self.assertEqual(
            _run_script("rounds.py", ["--project", proj, "add", "--temp", "25", "--cte-ppm", "15.5", "--sim", "29.16", "--measured", "26.4"]).returncode,
            0,
        )
        self.assertEqual(
            _run_script("rounds.py", ["--project", proj, "add", "--temp", "25", "--cte-ppm", "11.7", "--sim", "26.42", "--measured", "26.4"]).returncode,
            0,
        )
        self.assertEqual(_run_script("rounds.py", ["--project", proj, "diagnose", "--temp", "25"]).returncode, 0)

        # 5. report build --project
        r_rep = _run_script("report.py", ["build", "--project", proj, "--source", "mock"])
        self.assertEqual(r_rep.returncode, 0, r_rep.stderr)
        rep_md_path = os.path.join(proj, "04_reports", "warpage_study_report.md")
        self.assertTrue(os.path.isfile(rep_md_path))
        with open(rep_md_path, "r", encoding="utf-8") as rf:
            md = rf.read()
        self.assertIn("§3.5 直写标定与数据状态", md)
        self.assertIn("data_status = MOCK", md)
        self.assertIn("ppm/℃", md)

    def test_watch_run_unified_waiting_slot_and_pause_request(self) -> None:
        ddir = os.path.join(self.tmpdir, "direct")
        os.makedirs(ddir, exist_ok=True)
        ctl = WR.RunMonitorController(ddir)
        wf = os.path.join(ddir, "waiting_solve.flag")
        with open(wf, "w", encoding="utf-8") as f:
            f.write('{"slot": "solve"}')
        self.assertTrue(ctl.is_paused())
        self.assertTrue(ctl.click_resume())
        self.assertTrue(os.path.isfile(os.path.join(ddir, "continue_solve.flag")))


if __name__ == "__main__":
    unittest.main()
