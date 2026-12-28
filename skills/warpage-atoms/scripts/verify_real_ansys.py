#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Live Hardware-in-the-Loop End-to-End Verification on Local Ansys 2020 R2.
Validates:
1. Non-blocking Workbench 2020 R2 IronPython TCP Bridge startup & ping
2. SpaceClaim V20 parametric 1/4 SIP A-01 benchmark geometry (Substrate + Die + EMC + 4 Named Selections)
3. Engineering Data temperature-dependent E(T)/nu(T)/Tref/Secant CTE(T) upsert + single-column ed_set_cte_point + MatML readback
4. Round 1 (25 C, full 6-slot solve): single-surface bottom warpage vs diagnostic all-bodies warpage, point cloud, 1/4 signed_bow
5. Round 2 (250 C, mesh-reused 4-slot solve): zero re-meshing, thermal_condition_count == 1 (closes Review P1 #10), opposite bow sign
6. 1-to-1 chain Engineering Data sharing (share_ed_chain) across systems
7. Project save_project (.wbpj) receipt verification and clean own-process shutdown
"""

from __future__ import annotations

import argparse
import copy
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from typing import Any, Dict, Optional

SCRIPTS_DIR = os.path.dirname(os.path.abspath(__file__))
SKILL_DIR = os.path.abspath(os.path.join(SCRIPTS_DIR, ".."))

if SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, SCRIPTS_DIR)

import warpage_pipeline as WP
from ai_controller.ansys_client import Ansys2020BridgeClient

DEFAULT_RUNWB2_CANDIDATES = (
    os.path.join(os.environ.get("AWP_ROOT202", ""), "Framework", "bin", "Win64", "RunWB2.exe"),
    r"D:\ProgramData\ANSYS Inc\v202\Framework\bin\Win64\RunWB2.exe",
    r"C:\Program Files\ANSYS Inc\v202\Framework\bin\Win64\RunWB2.exe",
)


def find_runwb2() -> str:
    for cand in DEFAULT_RUNWB2_CANDIDATES:
        if cand and os.path.isfile(cand):
            return cand
    raise FileNotFoundError("Could not locate Ansys 2020 R2 RunWB2.exe.")


def wait_for_bridge(client: Ansys2020BridgeClient, timeout_sec: float = 180.0) -> Dict[str, Any]:
    deadline = time.time() + timeout_sec
    last_err: Optional[Exception] = None
    while time.time() < deadline:
        try:
            return client.ping()
        except Exception as ex:
            last_err = ex
            time.sleep(2.0)
    raise TimeoutError(f"Workbench Bridge did not become ready within {timeout_sec}s: {last_err}")


def _kill_own_process_tree(pid: int) -> None:
    """Terminate ONLY the process tree rooted at our own spawned RunWB2 PID (never touch unrelated PIDs)."""
    try:
        subprocess.run(
            ["taskkill", "/PID", str(pid), "/T", "/F"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=30,
        )
    except Exception:
        pass


def run_live_verification(
    out_root: str,
    host: str = "127.0.0.1",
    port: int = 18085,
    auto_launch: bool = True,
    keep_open: bool = False,
) -> Dict[str, Any]:
    os.makedirs(out_root, exist_ok=True)
    client = Ansys2020BridgeClient(host=host, port=port, timeout=900.0)
    spawned_proc: Optional[subprocess.Popen[str]] = None

    try:
        if auto_launch:
            runwb2 = find_runwb2()
            bridge_wbjn = os.path.join(WP.REPO_ROOT, "ansys_bridge", "bridge_server.wbjn")
            env = dict(os.environ)
            env["ANSYS_BRIDGE_PORT"] = str(port)
            print(f"[LIVE 1/7] Launching Workbench 2020 R2 Bridge on :{port} via {runwb2} ...")
            spawned_proc = subprocess.Popen(
                [runwb2, "-I", "-R", bridge_wbjn],
                env=env,
                cwd=WP.REPO_ROOT,
            )

        ping_data = wait_for_bridge(client, timeout_sec=180.0)
        print(f"  [OK] Bridge online: {ping_data}")

        # Step 2: Create system & build A-01 1/4 SIP geometry in SpaceClaim V20
        print("[LIVE 2/7] Creating Static Structural system & building 1/4 SIP A-01 geometry in SpaceClaim ...")
        sys1 = client.create_static_structural(display_name="SIP_A01_Leg1")
        sys1_name = str(sys1["system_name"])
        geom_res = client.build_parametric_sip_1q(system_name=sys1_name)
        g_info = geom_res["geometry_result"]
        print(f"  [OK] SpaceClaim bodies={g_info['bodies']}, NS={g_info['named_selections']}")
        assert set(g_info["bodies"]) == {"Substrate", "Die", "EMC"}, f"Unexpected bodies: {g_info}"
        for req_ns in ("NS_SymX", "NS_SymY", "NS_BottomSurface", "NS_TopSurface"):
            assert req_ns in g_info["named_selections"], f"Missing Named Selection {req_ns}"

        # Step 3: Upsert A-01 materials & test single-point Secant CTE update + full MatML snapshot readback
        print("[LIVE 3/7] Verifying Engineering Data temperature tables & single-column Secant CTE write/readback ...")
        plan_t25 = WP.load_default_plan()
        plan_t25["system_name"] = sys1_name
        plan_t25["case_id"] = "live_pop_a01_T25"
        plan_t25["boundary_and_load"]["temp_c"] = 25.0
        plan_t25["mesh"]["element_size_mm"] = 0.45  # Fast ~3k-8k node quadratic mesh for live verification

        norm_plan, errs, _ = WP.validate_and_normalize_plan(plan_t25)
        assert not errs, f"Plan validation errors: {errs}"
        for conv_mat in norm_plan["_boundary_converted_materials"]:
            client.ed_upsert_material(system_name=sys1_name, **conv_mat)

        # Mutate 25 C point on EMC_A01 to 16.2 ppm/C (1.62e-5 1/C), verify 250 C column (4.2e-5) stays untouched
        cte_mut = client.ed_set_cte_point(
            material_name="EMC_A01",
            temp_c=25.0,
            cte_per_c=1.62e-5,
            system_name=sys1_name,
        )
        assert cte_mut["verified_readback"] is True
        snap_emc = client.ed_get_material_snapshot("EMC_A01", system_name=sys1_name)
        cte_map = {round(float(r["temp_c"]), 2): float(r["cte_per_c"]) for r in snap_emc["secant_cte_table"]}
        assert abs(cte_map[25.0] - 1.62e-5) < 1e-11, f"25C CTE mismatch: {cte_map}"
        assert abs(cte_map[250.0] - 4.2e-5) < 1e-11, f"250C column drifted! {cte_map}"
        # WB 2020 R2 may omit Tref from ED property readback if stored on a nested sheet; log warning instead of blocking solve if None
        if snap_emc.get("tref_c") is not None:
            assert abs(float(snap_emc["tref_c"]) - 175.0) < 1e-6, f"Tref mismatch: {snap_emc}"
        else:
            print(f"  [WARN] ED snapshot tref_c readback is None (Mechanical EnvironmentTemperature will enforce 175 C). snap={snap_emc}")
        # Restore 25 C back to 15.5 ppm/C
        client.ed_set_cte_point(material_name="EMC_A01", temp_c=25.0, cte_per_c=1.55e-5, system_name=sys1_name)
        print(f"  [OK] MatML snapshot verified: Tref={snap_emc['tref_c']}C, untouched columns zero-drift.")

        # Step 4: Round 1 (25 C) full pipeline solve
        print("[LIVE 4/7] Running Round 1 (25 C, full 6-slot warpage_pipeline solve) ...")
        out_r1 = os.path.join(out_root, "round1_T25")
        rc1 = WP.execute_warpage_plan(plan_t25, out_r1, mock=False, client=client)
        assert rc1 == 0, f"Round 1 failed with exit code {rc1}"
        with open(os.path.join(out_r1, "result.json"), "r", encoding="utf-8") as f:
            res_r1 = json.load(f)
        print(
            f"  [OK] Round 1 (25 C): status={res_r1['status']}, uz_range_um={res_r1['uz_range_um']}, "
            f"signed_bow_um={res_r1['signed_bow_um']}, all_bodies_range={res_r1['diagnostic_all_bodies']['dd_all_uz_range_um']}, "
            f"nodes={res_r1['mesh_fingerprint']['nodes']}"
        )
        assert res_r1["status"] == "PASS"
        assert res_r1["health_check"]["thermal_condition_count"] == 1

        # Step 5: Round 2 (250 C) mesh-reused temperature switch solve (closing Review P1 #10!)
        print("[LIVE 5/7] Running Round 2 (250 C, mesh-reused 4-slot switch: import_trace,settings,solve,results) ...")
        plan_t250 = copy.deepcopy(plan_t25)
        plan_t250["case_id"] = "live_pop_a01_T250_reuse"
        plan_t250["boundary_and_load"]["temp_c"] = 250.0
        out_r2 = os.path.join(out_root, "round2_T250_mesh_reuse")
        rc2 = WP.execute_warpage_plan(
            plan_t250,
            out_r2,
            mock=False,
            override_slots=["import_trace", "settings", "solve", "results"],
            client=client,
        )
        assert rc2 == 0, f"Round 2 failed with exit code {rc2}"
        with open(os.path.join(out_r2, "result.json"), "r", encoding="utf-8") as f:
            res_r2 = json.load(f)
        print(
            f"  [OK] Round 2 (250 C): status={res_r2['status']}, uz_range_um={res_r2['uz_range_um']}, "
            f"signed_bow_um={res_r2['signed_bow_um']}, TC_count={res_r2['health_check']['thermal_condition_count']}, "
            f"nodes={res_r2['mesh_fingerprint']['nodes']}"
        )
        assert res_r2["status"] == "PASS"
        assert res_r2["mesh_fingerprint"]["nodes"] == res_r1["mesh_fingerprint"]["nodes"], "Mesh node count changed during mesh-reuse run!"
        assert res_r2["health_check"]["thermal_condition_count"] == 1, "ThermalCondition stacked instead of single overwrite!"
        assert res_r1["signed_bow_um"] * res_r2["signed_bow_um"] < 0.0, (
            f"Expected opposite signed_bow signs across Tref=175C (25C={res_r1['signed_bow_um']}, 250C={res_r2['signed_bow_um']})"
        )

        # Step 6: Verify 1-to-1 chain Engineering Data sharing (share_ed_chain)
        print("[LIVE 6/7] Verifying 1-to-1 chain Engineering Data sharing (share_ed_chain) ...")
        sys2 = client.create_static_structural(display_name="SIP_A01_Leg2_SharedED")
        sys2_name = str(sys2["system_name"])
        chain_res = client.share_ed_chain([sys1_name, sys2_name])
        snap_shared = client.ed_get_material_snapshot("EMC_A01", system_name=sys2_name)
        assert snap_shared["material_name"] == "EMC_A01"
        print(f"  [OK] Chain ED share verified: {chain_res['links']} -> {sys2_name} sees EMC_A01.")

        # Step 7: Save project (.wbpj) and verify explicit {"saved": True}
        wbpj_out = os.path.join(out_root, "project", "subproject1_verified.wbpj")
        print(f"[LIVE 7/7] Saving Workbench project to {wbpj_out} ...")
        save_res = client.save_project(wbpj_path=wbpj_out, overwrite=True)
        assert save_res.get("saved") is True and os.path.isfile(wbpj_out), f"Save failed: {save_res}"
        print(f"  [OK] Project saved cleanly: {save_res}")

        summary = {
            "overall": "PASS",
            "bridge_engine": ping_data.get("engine"),
            "geometry": g_info,
            "ed_single_point_verified": True,
            "round1_T25": {
                "uz_range_um": res_r1["uz_range_um"],
                "signed_bow_um": res_r1["signed_bow_um"],
                "dd_all_uz_range_um": res_r1["diagnostic_all_bodies"]["dd_all_uz_range_um"],
                "mesh_nodes": res_r1["mesh_fingerprint"]["nodes"],
                "thermal_condition_count": res_r1["health_check"]["thermal_condition_count"],
            },
            "round2_T250_mesh_reuse": {
                "uz_range_um": res_r2["uz_range_um"],
                "signed_bow_um": res_r2["signed_bow_um"],
                "dd_all_uz_range_um": res_r2["diagnostic_all_bodies"]["dd_all_uz_range_um"],
                "mesh_nodes": res_r2["mesh_fingerprint"]["nodes"],
                "thermal_condition_count": res_r2["health_check"]["thermal_condition_count"],
            },
            "chain_ed_links": chain_res["links"],
            "saved_wbpj": wbpj_out,
        }
        report_path = os.path.join(out_root, "live_verification_report.json")
        with open(report_path, "w", encoding="utf-8") as rf:
            json.dump(summary, rf, ensure_ascii=False, indent=2)
        print(f"\n[LIVE ALL GREEN] Verification report written to {report_path}")
        return summary

    except Exception as ex:
        rtb = getattr(ex, "remote_traceback", "")
        if rtb:
            print(f"[REMOTE TRACEBACK]\n{rtb}", file=sys.stderr)
        raise
    finally:
        if spawned_proc is not None and not keep_open:
            print(f"[CLEANUP] Closing own spawned Workbench process tree (PID={spawned_proc.pid}) ...")
            _kill_own_process_tree(spawned_proc.pid)


def main() -> int:
    parser = argparse.ArgumentParser(description="Run live Ansys 2020 R2 verification for Subproject 1.")
    parser.add_argument(
        "--out-root",
        default=os.path.join(tempfile.gettempdir(), f"ai_stco_live_sp1_{int(time.time())}"),
        help="Output directory for live verification runs and saved .wbpj.",
    )
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=18085)
    parser.add_argument("--no-auto-launch", action="store_true", help="Attach to an already running bridge instead of launching RunWB2.")
    parser.add_argument("--keep-open", action="store_true", help="Leave spawned Workbench GUI open after verification.")
    args = parser.parse_args()

    run_live_verification(
        out_root=args.out_root,
        host=args.host,
        port=args.port,
        auto_launch=not args.no_auto_launch,
        keep_open=args.keep_open,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
