#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
TDD Unit & Contract Tests for Ansys2020BridgeClient and bridge_server.wbjn.
Runs zero-license using a local loopback mock TCP server + static checks on IronPython scripts.
"""

from __future__ import annotations

import json
import os
import re
import socketserver
import sys
import threading
import unittest
from typing import Any, Dict, List

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from ai_controller.ansys_client import Ansys2020BridgeClient, AnsysBridgeError, get_llm_tool_schemas


class _MockBridgeTCPServer(socketserver.ThreadingMixIn, socketserver.TCPServer):
    allow_reuse_address = True

    def __init__(self) -> None:
        self.received: List[Dict[str, Any]] = []
        self.next_response: Dict[str, Any] = {"ok": True, "data": {"mock": True}}
        super().__init__(("127.0.0.1", 0), _MockHandler)


class _MockHandler(socketserver.StreamRequestHandler):
    def handle(self) -> None:
        raw = self.rfile.readline()
        if not raw:
            return
        payload = json.loads(raw.decode("utf-8-sig"))
        server: _MockBridgeTCPServer = self.server  # type: ignore[assignment]
        server.received.append(payload)
        resp = dict(server.next_response)
        resp.setdefault("id", payload.get("id"))
        resp.setdefault("action", payload.get("action"))
        out = (json.dumps(resp, ensure_ascii=False) + "\n").encode("utf-8")
        self.wfile.write(out)
        self.wfile.flush()


class TestAnsysBridgeAndSDK(unittest.TestCase):
    def setUp(self) -> None:
        self.srv = _MockBridgeTCPServer()
        self.port = self.srv.server_address[1]
        self.thread = threading.Thread(target=self.srv.serve_forever, daemon=True)
        self.thread.start()
        self.client = Ansys2020BridgeClient(host="127.0.0.1", port=self.port, timeout=5.0)

    def tearDown(self) -> None:
        self.srv.shutdown()
        self.srv.server_close()

    def test_project_lifecycle_methods(self) -> None:
        self.srv.next_response = {"ok": True, "data": {"opened": True, "wbpj_path": "F:/demo.wbpj"}}
        r1 = self.client.open_project("F:/demo.wbpj")
        self.assertTrue(r1["opened"])
        self.assertEqual(self.srv.received[-1]["action"], "open_project")
        self.assertEqual(self.srv.received[-1]["params"]["wbpj_path"], "F:/demo.wbpj")

        self.srv.next_response = {"ok": True, "data": {"saved": True, "wbpj_path": "F:/demo.wbpj"}}
        r2 = self.client.save_project("F:/demo.wbpj", overwrite=True)
        self.assertTrue(r2["saved"])
        self.assertEqual(self.srv.received[-1]["action"], "save_project")

        self.srv.next_response = {"ok": True, "data": {"reset": True}}
        r3 = self.client.reset_project()
        self.assertTrue(r3["reset"])
        self.assertEqual(self.srv.received[-1]["action"], "reset_project")

    def test_ed_chain_and_external_data_methods(self) -> None:
        self.srv.next_response = {"ok": True, "data": {"links": [{"from": "SYS", "to": "SYS 1"}]}}
        res = self.client.share_ed_chain(["SYS", "SYS 1", "SYS 2"])
        self.assertEqual(self.srv.received[-1]["action"], "share_ed_chain")
        self.assertEqual(self.srv.received[-1]["params"]["system_names"], ["SYS", "SYS 1", "SYS 2"])
        self.assertIn("links", res)

        self.client.create_external_data("ED_ANF_1", "F:/trace.csv")
        self.assertEqual(self.srv.received[-1]["action"], "create_external_data")

        self.client.transfer_external_data_to_setup("SYS 1", "SYS")
        self.assertEqual(self.srv.received[-1]["action"], "transfer_external_data_to_setup")

    def test_temperature_dependent_material_and_cte_methods(self) -> None:
        self.client.ed_upsert_material(
            material_name="EMC_SG8900",
            density_kg_m3=1950.0,
            tref_c=175.0,
            temps_c=[25.0, 260.0],
            youngs_modulus_pa=[2.1183e10, 1.483e9],
            poissons_ratio=[0.235, 0.235],
            secant_cte_per_c=[9.0e-6, 4.2e-5],
            system_name="SYS",
        )
        last = self.srv.received[-1]
        self.assertEqual(last["action"], "ed_upsert_material")
        self.assertEqual(last["params"]["tref_c"], 175.0)
        self.assertEqual(last["params"]["secant_cte_per_c"], [9.0e-6, 4.2e-5])

        self.client.ed_get_material_snapshot("EMC_SG8900", system_name="SYS")
        self.assertEqual(self.srv.received[-1]["action"], "ed_get_material_snapshot")

        self.client.ed_set_cte_point(
            material_name="EMC_SG8900",
            temp_c=25.0,
            cte_per_c=1.05e-5,
            system_name="SYS",
            allow_insert=False,
        )
        last_cte = self.srv.received[-1]
        self.assertEqual(last_cte["action"], "ed_set_cte_point")
        self.assertAlmostEqual(last_cte["params"]["cte_per_c"], 1.05e-5)
        self.assertFalse(last_cte["params"]["allow_insert"])

    def test_geometry_and_mech_slot_methods(self) -> None:
        self.client.import_geometry_file("F:/staged.scdoc", system_name="SYS")
        self.assertEqual(self.srv.received[-1]["action"], "import_geometry_file")

        self.client.build_parametric_sip_1q(system_name="SYS", half_pkg_x_mm=5.5, half_pkg_y_mm=5.75)
        self.assertEqual(self.srv.received[-1]["action"], "build_parametric_sip_1q")
        self.assertEqual(self.srv.received[-1]["params"]["half_pkg_x_mm"], 5.5)

        self.client.run_mech_slot(
            slot_name="import_trace",
            script_code="print('ok')",
            result_file="F:/tmp/res.json",
            system_name="SYS",
            refresh_model=False,
        )
        self.assertEqual(self.srv.received[-1]["action"], "run_mech_slot")

    def test_bridge_server_registers_all_required_actions_and_forbids_refresh_materials(self) -> None:
        wbjn_path = os.path.join(REPO_ROOT, "ansys_bridge", "bridge_server.wbjn")
        with open(wbjn_path, "r", encoding="utf-8") as f:
            wbjn_src = f.read()

        required_actions = [
            "ping",
            "inspect_project",
            "create_static_structural",
            "list_materials",
            "create_isotropic_material",
            "build_demo_beam_in_spaceclaim",
            "sync_and_open_mechanical",
            "inspect_mechanical",
            "setup_and_solve_beam",
            "exec_custom_script",
            "open_project",
            "save_project",
            "reset_project",
            "share_ed_chain",
            "create_external_data",
            "transfer_external_data_to_setup",
            "ed_upsert_material",
            "ed_get_material_snapshot",
            "ed_set_cte_point",
            "import_geometry_file",
            "build_parametric_sip_1q",
            "run_mech_slot",
        ]
        for act in required_actions:
            self.assertRegex(
                wbjn_src,
                rf'"{re.escape(act)}"\s*:\s*tool_',
                msg=f"Missing ACTION_HANDLERS registration for '{act}' in bridge_server.wbjn",
            )

        # Hard rule: RefreshMaterials() freezes Mechanical 2020R2 UI and must never be called
        self.assertNotIn("RefreshMaterials(", wbjn_src)

        # Security contract: token auth & ALLOW_CUSTOM_EXEC gate must stay wired
        self.assertIn("ANSYS_BRIDGE_TOKEN", wbjn_src)
        self.assertIn("Unauthorized", wbjn_src)
        self.assertIn("ANSYS_BRIDGE_ALLOW_CUSTOM_EXEC", wbjn_src)
        self.assertIn("CUSTOM_EXEC_DISABLED", wbjn_src)

        sc_sip_path = os.path.join(REPO_ROOT, "ansys_bridge", "templates", "sc_create_sip_1q.py")
        self.assertTrue(os.path.isfile(sc_sip_path), "Missing templates/sc_create_sip_1q.py")

        bat_path = os.path.join(REPO_ROOT, "start_ansys_2020r2_bridge.bat")
        with open(bat_path, "r", encoding="utf-8") as f:
            bat_src = f.read()
        self.assertIn("D:\\ProgramData\\ANSYS Inc\\v202", bat_src)

        schemas = get_llm_tool_schemas()
        schema_names = {s["function"]["name"] for s in schemas}
        for key_tool in ("ed_upsert_material", "ed_set_cte_point", "build_parametric_sip_1q", "run_mech_slot"):
            self.assertIn(key_tool, schema_names)


if __name__ == "__main__":
    unittest.main()
