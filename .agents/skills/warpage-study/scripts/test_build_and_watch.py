#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
TDD Tests for direct_build.py (multi-system chain ED builder + .wbpj XML topology assertion)
and watch_run.py (live run_log monitor & Pause/Resume button controller).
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

import direct_build as DB
import watch_run as WR


class _MockBuildBridge:
    def __init__(self) -> None:
        self._sys_counter = 0
        self.created_ed: List[tuple[str, str]] = []
        self.created_ss: List[str] = []
        self.transfers: List[tuple[str, str]] = []
        self.chain_arg: List[str] = []
        self.upserted_mats: List[tuple[str, str]] = []
        self.saved_wbpj: str = ""

    def create_external_data(self, display_name: str, file_path: str = "") -> Dict[str, Any]:
        name = f"SYS {self._sys_counter}" if self._sys_counter > 0 else "SYS"
        self._sys_counter += 1
        self.created_ed.append((name, file_path))
        return {"system_name": name, "display_text": display_name}

    def create_static_structural(self, display_name: str = "SS") -> Dict[str, Any]:
        name = f"SYS {self._sys_counter}" if self._sys_counter > 0 else "SYS"
        self._sys_counter += 1
        self.created_ss.append(name)
        return {"system_name": name, "display_text": display_name}

    def transfer_external_data_to_setup(self, source_system_name: str, target_system_name: str, target_component: str = "Setup") -> Dict[str, Any]:
        self.transfers.append((source_system_name, target_system_name))
        return {"linked": True}

    def share_ed_chain(self, system_names: List[str]) -> Dict[str, Any]:
        self.chain_arg = list(system_names)
        return {"links": [{"from": system_names[i - 1], "to": system_names[i]} for i in range(1, len(system_names))]}

    def ed_upsert_material(self, system_name: str | None = None, **kwargs: Any) -> Dict[str, Any]:
        self.upserted_mats.append((str(system_name), str(kwargs.get("material_name"))))
        return {"material_name": kwargs.get("material_name"), "tref_c": 175.0}

    def save_project(self, wbpj_path: str | None = None, overwrite: bool = True) -> Dict[str, Any]:
        assert wbpj_path is not None
        self.saved_wbpj = wbpj_path
        os.makedirs(os.path.dirname(wbpj_path), exist_ok=True)
        # Write realistic .wbpj XML representing the exact 1-to-1 chain built
        links_xml = []
        for i in range(1, len(self.chain_arg)):
            links_xml.append(
                f'  <System name="{self.chain_arg[i]}">'
                f'<Component name="Engineering Data"><DataSharedFrom System="{self.chain_arg[i - 1]}" Component="Engineering Data" /></Component>'
                f"</System>"
            )
        head_xml = f'  <System name="{self.chain_arg[0]}"><Component name="Engineering Data" /></System>' if self.chain_arg else ""
        xml = f'<?xml version="1.0" encoding="utf-8"?>\n<WorkbenchProject>\n{head_xml}\n' + "\n".join(links_xml) + "\n</WorkbenchProject>\n"
        with open(wbpj_path, "w", encoding="utf-8") as f:
            f.write(xml)
        return {"saved": True, "wbpj_path": wbpj_path}


class TestDirectBuildAndWatchRun(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.mkdtemp(prefix="db_wr_test_")

    def tearDown(self) -> None:
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_xml_chain_topology_assertion_accepts_chain_rejects_star_and_broken(self) -> None:
        chain_xml = """<?xml version="1.0"?>
        <WorkbenchProject>
          <System name="SYS 3"><Component name="Engineering Data" /></System>
          <System name="SYS 4"><Component name="Engineering Data"><DataSharedFrom System="SYS 3" Component="Engineering Data" /></Component></System>
          <System name="SYS 5"><Component name="Engineering Data"><DataSharedFrom System="SYS 4" Component="Engineering Data" /></Component></System>
        </WorkbenchProject>"""
        ok, errs = DB.verify_chain_topology_xml(chain_xml, ["SYS 3", "SYS 4", "SYS 5"])
        self.assertTrue(ok, errs)

        # Star topology (SYS 4 and SYS 5 both share from SYS 3) -> MUST FAIL_CHAIN_TOPOLOGY!
        star_xml = """<?xml version="1.0"?>
        <WorkbenchProject>
          <System name="SYS 3"><Component name="Engineering Data" /></System>
          <System name="SYS 4"><Component name="Engineering Data"><DataSharedFrom System="SYS 3" Component="Engineering Data" /></Component></System>
          <System name="SYS 5"><Component name="Engineering Data"><DataSharedFrom System="SYS 3" Component="Engineering Data" /></Component></System>
        </WorkbenchProject>"""
        ok_star, errs_star = DB.verify_chain_topology_xml(star_xml, ["SYS 3", "SYS 4", "SYS 5"])
        self.assertFalse(ok_star)
        self.assertTrue(any("FAIL_CHAIN_TOPOLOGY" in e for e in errs_star))

        # Broken chain (SYS 5 missing share link) -> MUST FAIL_CHAIN_TOPOLOGY!
        broken_xml = """<?xml version="1.0"?>
        <WorkbenchProject>
          <System name="SYS 3"><Component name="Engineering Data" /></System>
          <System name="SYS 4"><Component name="Engineering Data"><DataSharedFrom System="SYS 3" Component="Engineering Data" /></Component></System>
          <System name="SYS 5"><Component name="Engineering Data" /></System>
        </WorkbenchProject>"""
        ok_brk, errs_brk = DB.verify_chain_topology_xml(broken_xml, ["SYS 3", "SYS 4", "SYS 5"])
        self.assertFalse(ok_brk)
        self.assertTrue(any("FAIL_CHAIN_TOPOLOGY" in e for e in errs_brk))

    def test_real_wb2020r2_xml_chain_star_and_broken(self) -> None:
        def _make_wb2020r2_xml(ed1_src: str, ed2_src: str) -> str:
            return f"""<?xml version="1.0" encoding="utf-8"?>
<Storage>
  <Project Version="9.1">
    <ReferenceCache>
      <ProjectReferenceList>
        <ReferenceList valType="String">{{
"d7a80597-f565-4a43-9e64-4140926aab21": "/Schematic/Component:Engineering Data",
"36cd3b9f-84d4-449f-aa5d-46f2b4c152ba": "/Schematic/Component:Engineering Data 1",
"c300a056-cb98-4374-896a-c90d37430d58": "/Schematic/Component:Engineering Data 2",
"bde3ab30-ade5-4999-8280-12a9d958870b": "/Schematic/System:SYS",
"becf0e83-2d7e-45f0-a3de-7017c08138d8": "/Schematic/System:SYS 1",
"778d269b-90e5-421d-8ae7-aa95fd8597b4": "/Schematic/System:SYS 2"
}}</ReferenceList>
      </ProjectReferenceList>
    </ReferenceCache>
  </Project>
  <Containers>
    <Container Name="Schematic" Version="1.0">
      <Object Name="/Schematic/Component:Engineering Data" Version="1.0">
        <member-data valType="String">{{"DisplayText": "Engineering Data", "ImageName": "EngDataComponent16x16", "DataSharedFrom": None, "DataSharing": "None", "DataContainer": "Engineering Data", "InSystem": $$bde3ab30-ade5-4999-8280-12a9d958870b}}</member-data>
      </Object>
      <Object Name="/Schematic/Component:Engineering Data 1" Version="1.0">
        <member-data valType="String">{{"DisplayText": "Engineering Data", "ImageName": "EngDataComponent16x16", "DataSharedFrom": {ed1_src}, "DataSharing": "Full", "DataContainer": "Engineering Data", "InSystem": $$becf0e83-2d7e-45f0-a3de-7017c08138d8}}</member-data>
      </Object>
      <Object Name="/Schematic/Component:Engineering Data 2" Version="1.0">
        <member-data valType="String">{{"DisplayText": "Engineering Data", "ImageName": "EngDataComponent16x16", "DataSharedFrom": {ed2_src}, "DataSharing": "Full", "DataContainer": "Engineering Data", "InSystem": $$778d269b-90e5-421d-8ae7-aa95fd8597b4}}</member-data>
      </Object>
    </Container>
  </Containers>
</Storage>"""

        ed0 = "$$d7a80597-f565-4a43-9e64-4140926aab21"
        ed1 = "$$36cd3b9f-84d4-449f-aa5d-46f2b4c152ba"

        ok, errs = DB.verify_chain_topology_xml(_make_wb2020r2_xml(ed0, ed1), ["SYS", "SYS 1", "SYS 2"])
        self.assertTrue(ok, errs)

        ok_star, errs_star = DB.verify_chain_topology_xml(_make_wb2020r2_xml(ed0, ed0), ["SYS", "SYS 1", "SYS 2"])
        self.assertFalse(ok_star)
        self.assertTrue(any("FAIL_CHAIN_TOPOLOGY" in e for e in errs_star))

        ok_brk, errs_brk = DB.verify_chain_topology_xml(_make_wb2020r2_xml(ed0, "None"), ["SYS", "SYS 1", "SYS 2"])
        self.assertFalse(ok_brk)
        self.assertTrue(any("FAIL_CHAIN_TOPOLOGY" in e for e in errs_brk))

    def test_build_multi_direct_deduplicates_anf_and_verifies_report(self) -> None:
        anf1 = os.path.join(self.tmpdir, "CS000513.anf")
        anf2 = os.path.join(self.tmpdir, "CS000512.anf")
        for p in (anf1, anf2):
            with open(p, "w", encoding="utf-8") as f:
                f.write("ANF_CONTENT")

        legs = [
            {"leg": "leg20", "anf_path": anf1},
            {"leg": "leg21", "anf_path": anf1},  # duplicate ANF -> must deduplicate!
            {"leg": "leg25", "anf_path": anf2},
        ]
        wbpj_out = os.path.join(self.tmpdir, "build", "multi_direct.wbpj")
        bridge = _MockBuildBridge()
        report = DB.build_multi_direct_project(
            legs=legs,
            out_wbpj=wbpj_out,
            bridge=bridge,
            materials=[
                {
                    "material_name": "EMC_A01",
                    "density_kg_m3": 1950.0,
                    "tref_c": 175.0,
                    "temps_c": [25.0, 250.0],
                    "youngs_modulus_pa": [2.1183e10, 1.52e9],
                    "poissons_ratio": [0.235, 0.235],
                    "secant_cte_per_c": [1.55e-5, 4.2e-5],
                }
            ],
        )
        self.assertEqual(report["status"], "PASS")
        self.assertTrue(report["topology_ok"])
        self.assertTrue(report["saved"])
        self.assertEqual(len(bridge.created_ed), 2)  # deduplicated from 3 legs to 2 unique ANF sources!
        self.assertEqual(len(bridge.created_ss), 3)
        self.assertEqual(len(bridge.transfers), 3)
        self.assertEqual(len(bridge.chain_arg), 3)
        # Materials imported once at chain head only
        self.assertEqual(len(bridge.upserted_mats), 1)
        self.assertEqual(bridge.upserted_mats[0][0], bridge.chain_arg[0])
        self.assertTrue(os.path.isfile(os.path.join(os.path.dirname(wbpj_out), "build_report.json")))

    def test_watch_run_controller_pause_resume_and_log_tail(self) -> None:
        direct_dir = os.path.join(self.tmpdir, "direct")
        os.makedirs(direct_dir, exist_ok=True)
        log_path = os.path.join(direct_dir, "run_log.txt")
        with open(log_path, "w", encoding="utf-8") as f:
            f.write("INFO | Starting run\nPROG | leg20 T25 solve running\nDEBUG | heartbeat\n")

        ctl = WR.RunMonitorController(direct_dir)
        self.assertFalse(ctl.is_paused())
        snap = ctl.read_snapshot(max_lines=5)
        self.assertIn("leg20 T25 solve running", snap["current_step"])
        self.assertEqual(len(snap["tail_lines"]), 3)

        # Click Pause -> writes pause_request {"stop_at": "next"}
        ctl.click_pause(stop_at="next")
        self.assertTrue(ctl.is_paused())
        with open(os.path.join(direct_dir, "pause_request"), "r", encoding="utf-8") as pf:
            req = json.load(pf)
        self.assertEqual(req["stop_at"], "next")

        # Click Resume -> removes pause_request
        ctl.click_resume()
        self.assertFalse(ctl.is_paused())
        self.assertFalse(os.path.exists(os.path.join(direct_dir, "pause_request")))

    def test_incremental_log_tailer_and_waiting_slot_continue(self) -> None:
        direct_dir = os.path.join(self.tmpdir, "hud_tail")
        os.makedirs(direct_dir, exist_ok=True)
        log_path = os.path.join(direct_dir, "run_log.txt")
        tailer = WR.IncrementalLogTailer(max_lines=40)

        # 1) Incremental append & StepLabel extraction
        with open(log_path, "w", encoding="utf-8") as f:
            f.write("2026-12-29T10:00:00Z [STAGE] bootstrap\n")
            f.write("2026-12-29T10:00:01Z [SOLVE] running T25C\n")
        r1 = tailer.poll(log_path)
        self.assertTrue(r1["changed"])
        self.assertIn("[SOLVE] running T25C", r1["current_step"])
        self.assertEqual(len(r1["lines"]), 2)

        # Second poll with no new bytes -> changed=False
        r2 = tailer.poll(log_path)
        self.assertFalse(r2["changed"])

        # 2) Append >40 lines -> capped at 40
        with open(log_path, "a", encoding="utf-8") as f:
            for i in range(45):
                f.write(f"2026-12-29T10:01:{i:02d}Z [PROG] step {i}\n")
        r3 = tailer.poll(log_path)
        self.assertTrue(r3["changed"])
        self.assertEqual(len(r3["lines"]), 40)
        self.assertIn("step 44", r3["current_step"])

        # 3) New-round marker clears prior lines
        with open(log_path, "a", encoding="utf-8") as f:
            f.write("2026-12-29T10:05:00Z === ROUND T250C r2 ===\n")
            f.write("2026-12-29T10:05:01Z [PAUSE] waiting_ed_materials.flag\n")
        r4 = tailer.poll(log_path)
        self.assertEqual(len(r4["lines"]), 2)
        self.assertIn("[PAUSE]", r4["current_step"])

        # 4) File truncation resets byte cursor
        with open(log_path, "w", encoding="utf-8") as f:
            f.write("2026-12-29T10:06:00Z [IRQ] resumed\n")
        r5 = tailer.poll(log_path)
        self.assertEqual(len(r5["lines"]), 1)
        self.assertIn("[IRQ] resumed", r5["current_step"])

        # 5) Single-run waiting_<slot>.flag -> click_resume creates continue_<slot>.flag
        wf = os.path.join(direct_dir, "waiting_ed_materials.flag")
        with open(wf, "w", encoding="utf-8") as f:
            f.write("WAIT\n")
        ctl = WR.RunMonitorController(direct_dir)
        self.assertTrue(ctl.is_paused())
        self.assertTrue(ctl.click_resume())
        self.assertTrue(os.path.isfile(os.path.join(direct_dir, "continue_ed_materials.flag")))


if __name__ == "__main__":
    unittest.main()
