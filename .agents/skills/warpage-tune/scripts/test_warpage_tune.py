#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
TDD Unit Tests for skills/warpage-tune (interrupt_ledger.py & warpage_tune.py).
Validates Review fixes:
- P0 #1 : External ppm/C contract (rejects raw 1/C like 1.4e-5)
- P0 #3B: invalidation_scope tagged accurately ('cte' / 'mesh' / 'prep' / 'post' / None)
- P1 #9 : set_cores is strictly NOT a math write (never triggers RoundInvalidated)
- P2 #15: pause_request JSON format & resume deletion semantics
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

import interrupt_ledger as IL
import warpage_tune as WT


class _MockTuneBridge:
    def __init__(self) -> None:
        self.calls: List[tuple[str, Dict[str, Any]]] = []

    def inspect_project(self) -> Dict[str, Any]:
        self.calls.append(("inspect_project", {}))
        return {"systems": [{"name": "SYS", "materials": ["EMC_A01"]}]}

    def ed_get_material_snapshot(self, material_name: str, system_name: str | None = None) -> Dict[str, Any]:
        self.calls.append(("ed_get_material_snapshot", {"material_name": material_name, "system_name": system_name}))
        return {"material_name": material_name, "tref_c": 175.0, "secant_cte_table": [{"temp_c": 25.0, "cte_per_c": 1.55e-5}]}

    def ed_set_cte_point(
        self,
        material_name: str,
        temp_c: float,
        cte_per_c: float,
        system_name: str | None = None,
        allow_insert: bool = False,
    ) -> Dict[str, Any]:
        self.calls.append((
            "ed_set_cte_point",
            {
                "material_name": material_name,
                "temp_c": temp_c,
                "cte_per_c": cte_per_c,
                "system_name": system_name,
                "allow_insert": allow_insert,
            },
        ))
        return {"updated": True, "old_cte_per_c": 1.55e-5, "new_cte_per_c": cte_per_c, "verified_readback": True}

    def save_project(self, wbpj_path: str | None = None, overwrite: bool = True) -> Dict[str, Any]:
        self.calls.append(("save_project", {"wbpj_path": wbpj_path}))
        return {"saved": True, "wbpj_path": wbpj_path or "F:/demo.wbpj"}


class TestWarpageTune(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.mkdtemp(prefix="wt_test_")

    def tearDown(self) -> None:
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_math_write_classification_excludes_set_cores(self) -> None:
        # Review P1 #9: set_cores must NOT be in MATH_WRITE_OPS
        self.assertNotIn("set_cores", IL.MATH_WRITE_OPS)
        self.assertFalse(IL.is_math_write("set_cores"))
        self.assertIsNone(IL.invalidation_scope_for("set_cores"))

        # Review P0 #3B: scope mapping for round invalidation & _prepped_legs cleanup
        self.assertEqual(IL.invalidation_scope_for("set_cte"), "cte")
        self.assertEqual(IL.invalidation_scope_for("set_env_temp"), "cte")
        self.assertEqual(IL.invalidation_scope_for("set_mesh_size"), "mesh")
        self.assertEqual(IL.invalidation_scope_for("regen_mesh"), "mesh")
        self.assertEqual(IL.invalidation_scope_for("set_body_material"), "prep")
        self.assertEqual(IL.invalidation_scope_for("set_dd_scope"), "post")
        self.assertTrue(IL.is_math_write("set_cte"))
        self.assertTrue(IL.is_math_write("set_mesh_size"))

    def test_interrupt_ledger_monotonic_seq_and_cursor_read(self) -> None:
        e1 = IL.append_interrupt(self.tmpdir, op="set_cte", target={"material": "EMC_A01", "temp_c": 25.0}, value={"cte_ppm": 14.0})
        e2 = IL.append_interrupt(self.tmpdir, op="set_cores", target={}, value={"cores": 4})
        e3 = IL.append_interrupt(self.tmpdir, op="set_mesh_size", target={"leg": "leg20"}, value={"element_size_mm": 0.25})
        self.assertEqual([e1["seq"], e2["seq"], e3["seq"]], [1, 2, 3])
        self.assertTrue(e1["is_math_write"])
        self.assertFalse(e2["is_math_write"])
        self.assertEqual(e3["invalidation_scope"], "mesh")

        since_1 = IL.read_interrupts_since(self.tmpdir, cursor_seq=1)
        self.assertEqual([x["seq"] for x in since_1], [2, 3])
        self.assertEqual(IL.summarize_invalidation_scopes(since_1), ["mesh"])

    def test_set_cte_converts_ppm_and_rejects_raw_per_c(self) -> None:
        bridge = _MockTuneBridge()
        # Reject accidental raw 1/C input
        with self.assertRaises(ValueError):
            WT.cmd_set_cte(
                run_dir=self.tmpdir,
                material="EMC_A01",
                temp_c=25.0,
                cte_ppm=1.4e-5,
                client=bridge,
            )
        self.assertEqual(len(bridge.calls), 0)

        # Valid ppm/C input -> converts to 1/C at bridge boundary & records in ledger
        res = WT.cmd_set_cte(
            run_dir=self.tmpdir,
            material="EMC_A01",
            temp_c=25.0,
            cte_ppm=14.0,
            system_name="SYS",
            client=bridge,
        )
        self.assertTrue(res["bridge_result"]["verified_readback"])
        self.assertAlmostEqual(bridge.calls[-1][1]["cte_per_c"], 1.4e-5, places=12)
        entries = IL.read_interrupts_since(self.tmpdir, 0)
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["op"], "set_cte")
        self.assertEqual(entries[0]["invalidation_scope"], "cte")
        self.assertAlmostEqual(entries[0]["value"]["cte_ppm"], 14.0)

    def test_pause_resume_and_non_math_writes(self) -> None:
        p_res = WT.cmd_pause(self.tmpdir, stop_at="settings", leg="leg20")
        pr_path = os.path.join(self.tmpdir, "pause_request")
        self.assertTrue(os.path.isfile(pr_path))
        with open(pr_path, "r", encoding="utf-8") as f:
            pr = json.load(f)
        self.assertEqual(pr["stop_at"], "settings")
        self.assertEqual(pr["leg"], "leg20")
        self.assertIn("next checkpoint", p_res["note"].lower())

        WT.cmd_resume(self.tmpdir)
        self.assertFalse(os.path.exists(pr_path))

        WT.cmd_set_cores(self.tmpdir, cores=4)
        WT.cmd_set_mesh_size(self.tmpdir, element_size_mm=0.30, leg="leg20")
        entries = IL.read_interrupts_since(self.tmpdir, 0)
        math_ops = [e for e in entries if e["is_math_write"]]
        self.assertEqual([e["op"] for e in math_ops], ["set_mesh_size"])


if __name__ == "__main__":
    unittest.main()
