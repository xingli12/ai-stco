#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Workbench & Mechanical Lifecycle Atomic CLI (wb_atoms.py).
Turns common ad-hoc Ansys Python snippets into clean, repeatable, JSON-outputting CLI atoms:
  open-wb       : Launch managed Ansys Workbench 2020 R2 + bridge (writes process_record.txt)
  close-wb      : Gracefully close own managed Workbench PID tree (writes close_report.json)
  status        : Instant bridge ping + get_status
  inspect       : Read-only project topology & systems inspection
  open-project  : Open an existing .wbpj in running bridge
  save-project  : Save active .wbpj (optional --wbpj Save As)
  refresh-models: Dedicated WB-side Model.Refresh() (never calls Model.RefreshMaterials())
  open-mech     : Sync & open Mechanical GUI for a system
  close-mech    : Save (optional) & close Mechanical database(s) without killing Workbench
  hold-ai       : Toggle Pause AI human-exclusive hold (--on / --off)
  list-materials: List Engineering Data materials for a system
  export-xml    : Export Engineering Data materials to XML
  import-xml    : Import Engineering Data materials from XML
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import tempfile
import time
from typing import Any, Dict, List, Optional, Sequence

SCRIPTS_DIR = os.path.dirname(os.path.abspath(__file__))
SKILL_DIR = os.path.abspath(os.path.join(SCRIPTS_DIR, ".."))


def _resolve_repo_root(start_dir: str) -> str:
    env_root = os.environ.get("AI_STCO_REPO_ROOT", "").strip()
    if env_root and os.path.isdir(os.path.join(env_root, "ai_controller")):
        return os.path.abspath(env_root)
    cur = os.path.abspath(start_dir)
    for _ in range(6):
        if os.path.isdir(os.path.join(cur, "ai_controller")):
            return cur
        parent = os.path.dirname(cur)
        if parent == cur:
            break
        cur = parent
    return os.path.abspath(os.path.join(start_dir, "..", ".."))


REPO_ROOT = _resolve_repo_root(SKILL_DIR)
for _p in (SCRIPTS_DIR, REPO_ROOT):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import wb_lifecycle as WBL

try:
    from ai_controller.ansys_client import Ansys2020BridgeClient
except ImportError:
    Ansys2020BridgeClient = None  # type: ignore[assignment,misc]


def _make_client(host: str, port: int, timeout: float = 120.0, client: Optional[Any] = None) -> Any:
    if client is not None:
        return client
    if Ansys2020BridgeClient is None:
        raise RuntimeError("ai_controller.ansys_client not found; set AI_STCO_REPO_ROOT or run inside repo.")
    return Ansys2020BridgeClient(host=host, port=port, timeout=timeout)


def _read_proc_record(run_dir: str) -> Dict[str, Any]:
    pr_path = os.path.join(os.path.abspath(run_dir), "process_record.txt")
    if not os.path.isfile(pr_path):
        return {}
    rec: Dict[str, Any] = {}
    with open(pr_path, "r", encoding="utf-8", errors="replace") as f:
        for ln in f:
            if "=" in ln:
                k, v = ln.split("=", 1)
                rec[k.strip()] = v.strip()
    return rec


def atom_open_wb(
    run_dir: str,
    wbpj_path: Optional[str] = None,
    port: str = "auto",
    bridge_wbjn: Optional[str] = None,
    wait_ready_sec: int = 90,
    mock: bool = False,
) -> Dict[str, Any]:
    default_wbjn = os.path.join(REPO_ROOT, "ansys_bridge", "bridge_server.wbjn")
    wbjn = bridge_wbjn or default_wbjn
    info = WBL.launch_managed_wb(
        run_dir=os.path.abspath(run_dir),
        bridge_wbjn=wbjn,
        wbpj_path=os.path.abspath(wbpj_path) if wbpj_path else None,
        port=port,
        mock=mock,
    )
    if mock:
        return {"ok": True, "op": "open-wb", "mock": True, **info}

    br = _make_client("127.0.0.1", int(info["port"]), timeout=30.0)
    ready = False
    for _ in range(max(1, int(wait_ready_sec))):
        try:
            br.ping()
            ready = True
            break
        except Exception:
            time.sleep(1.0)
    return {"ok": ready, "op": "open-wb", "bridge_ready": ready, **info}


def atom_close_wb(
    run_dir: str,
    host: str = "127.0.0.1",
    port: Optional[int] = None,
    save_before_close: bool = False,
    mock: bool = False,
    client: Optional[Any] = None,
) -> Dict[str, Any]:
    rec = _read_proc_record(run_dir)
    eff_port = int(port if port is not None else (rec.get("port") or 18080))
    if mock and client is None:
        close_res = {
            "shutdown_sent": True,
            "exited_gracefully": True,
            "force_killed": False,
            "terminated_own_pid": int(rec.get("RunWB2_pid") or 0) or None,
        }
    else:
        br = _make_client(host, eff_port, timeout=30.0, client=client)
        close_res = WBL.graceful_close_wb(
            br,
            proc_record=rec if rec else None,
            save_before_close=save_before_close,
            kill_own_tree=bool(rec),
        )
    out_p = os.path.join(os.path.abspath(run_dir), "close_report.json")
    os.makedirs(os.path.abspath(run_dir), exist_ok=True)
    with open(out_p, "w", encoding="utf-8") as f:
        json.dump(close_res, f, ensure_ascii=False, indent=2)
    return {"ok": True, "op": "close-wb", "close_report_path": out_p, **close_res}


def atom_dispatch(
    cmd: str,
    args: argparse.Namespace,
    client: Optional[Any] = None,
) -> Dict[str, Any]:
    # --- Offline / Zero-License Diagnostics (never need a running bridge) ---
    if cmd == "hpc-precheck":
        import warpage_pipeline as WP
        return {"ok": True, "op": cmd, **WP.probe_hpc_licenses(int(args.cores))}
    if cmd == "read-solve-out":
        import warpage_pipeline as WP
        so_path = WP.resolve_solve_out_path(os.path.abspath(args.wbpj), str(args.system))
        if not so_path:
            return {"ok": False, "op": cmd, "error": "SOLVE_OUT_PATH_UNKNOWN"}
        return {"ok": True, "op": cmd, "solve_out_path": so_path, **WP.parse_hpc_license_from_solve_out(so_path)}
    if cmd == "fit-surface":
        import metrics_atoms as MA
        with open(args.nodes_json, "r", encoding="utf-8") as nf:
            payload = json.load(nf)
        nodes = payload.get("nodes") if isinstance(payload, dict) else payload
        fit_res = MA.fit_warpage_surface(nodes or [])
        if args.out_json:
            with open(args.out_json, "w", encoding="utf-8") as of:
                json.dump(fit_res, of, ensure_ascii=False, indent=2)
        return {"ok": True, "op": cmd, **fit_res}
    if cmd == "check-flags":
        rdir = os.path.abspath(args.run_dir)
        waiting = sorted(fn for fn in os.listdir(rdir) if fn.startswith("waiting_") and fn.endswith(".flag")) if os.path.isdir(rdir) else []
        has_pr = os.path.isfile(os.path.join(rdir, "pause_request"))
        return {"ok": True, "op": cmd, "run_dir": rdir, "pause_request": has_pr, "waiting_flags": waiting}

    if cmd == "open-wb":
        return atom_open_wb(
            run_dir=args.run_dir,
            wbpj_path=args.wbpj,
            port=args.port,
            bridge_wbjn=args.bridge_wbjn,
            wait_ready_sec=args.wait_sec,
            mock=args.mock,
        )
    if cmd == "close-wb":
        eff_port = int(args.port) if (args.port and str(args.port).lower() != "auto") else None
        return atom_close_wb(
            run_dir=args.run_dir,
            host=args.host,
            port=eff_port,
            save_before_close=bool(args.save),
            mock=args.mock,
            client=client,
        )

    br = _make_client(args.host, int(args.port), timeout=args.timeout, client=client)
    if cmd == "status":
        return {"ok": True, "op": cmd, "ping": br.ping(), "status": br.get_status()}
    if cmd == "inspect":
        return {"ok": True, "op": cmd, "project": br.inspect_project()}
    if cmd == "open-project":
        return {"ok": True, "op": cmd, **br.open_project(os.path.abspath(args.wbpj))}
    if cmd == "save-project":
        return {"ok": True, "op": cmd, **br.save_project(wbpj_path=os.path.abspath(args.wbpj) if args.wbpj else None)}
    if cmd == "refresh-models":
        names = [s.strip() for s in args.systems.split(",") if s.strip()] if args.systems else None
        return {"ok": True, "op": cmd, **br.refresh_models(system_names=names)}
    if cmd == "open-mech":
        return {"ok": True, "op": cmd, **br.sync_and_open_mechanical(system_name=args.system)}
    if cmd == "close-mech":
        return {"ok": True, "op": cmd, **br.close_project(save_before_close=bool(args.save))}
    if cmd == "hold-ai":
        held = not bool(args.off)
        return {"ok": True, "op": cmd, **br.set_human_hold(held=held)}
    if cmd == "list-materials":
        return {"ok": True, "op": cmd, **br.list_materials(system_name=args.system)}
    if cmd == "export-xml":
        return {"ok": True, "op": cmd, **br.ed_export_xml(xml_path=os.path.abspath(args.xml), system_name=args.system)}
    if cmd == "import-xml":
        return {"ok": True, "op": cmd, **br.ed_import_xml(xml_path=os.path.abspath(args.xml), system_name=args.system)}
    # --- SpaceClaim ---
    if cmd == "build-sip-1q":
        return {
            "ok": True,
            "op": cmd,
            **br.build_parametric_sip_1q(
                system_name=args.system,
                half_pkg_x_mm=float(args.half_x),
                half_pkg_y_mm=float(args.half_y),
                substrate_thk_mm=float(args.sub_thk),
                die_half_x_mm=float(args.die_hx),
                die_half_y_mm=float(args.die_hy),
                die_thk_mm=float(args.die_thk),
                total_thk_mm=float(args.total_thk),
                interactive=not bool(args.headless),
            ),
        }
    if cmd == "import-geom":
        return {"ok": True, "op": cmd, **br.import_geometry_file(os.path.abspath(args.file), system_name=args.system)}
    if cmd == "close-sc":
        return {"ok": True, "op": cmd, **br.close_spaceclaim(system_name=args.system)}
    # --- Engineering Data ---
    if cmd == "get-material":
        return {"ok": True, "op": cmd, **br.ed_get_material_snapshot(args.material, system_name=args.system)}
    if cmd == "set-cte":
        cte_val = float(args.cte)
        # Convert ppm/C to 1/C unless already passed in scientific 1/C
        cte_per_c = cte_val * 1e-6 if (abs(cte_val) >= 1e-2 or cte_val == 0.0) else cte_val
        return {
            "ok": True,
            "op": cmd,
            **br.ed_set_cte_point(
                material_name=args.material,
                temp_c=float(args.temp),
                cte_per_c=cte_per_c,
                system_name=args.system,
                allow_insert=bool(args.allow_insert),
            ),
        }
    if cmd == "upsert-material":
        spec = json.loads(open(args.spec_json, "r", encoding="utf-8").read()) if os.path.isfile(args.spec_json) else json.loads(args.spec_json)
        return {"ok": True, "op": cmd, **br.ed_upsert_material(system_name=args.system, **spec)}
    if cmd == "delete-material":
        return {"ok": True, "op": cmd, **br.ed_delete_material(args.material, system_name=args.system)}
    if cmd == "share-ed-chain":
        names = [s.strip() for s in args.systems.split(",") if s.strip()]
        return {"ok": True, "op": cmd, **br.share_ed_chain(names)}
    # --- Mechanical ---
    if cmd == "inspect-mech":
        return {"ok": True, "op": cmd, **br.inspect_mechanical(system_name=args.system)}
    if cmd == "run-atomic-op":
        import slot_bundler as SB
        plan_obj = json.loads(open(args.plan, "r", encoding="utf-8").read()) if args.plan else {"case_id": "atomic_op"}
        out_json = os.path.abspath(args.out_json) if args.out_json else os.path.join(tempfile.gettempdir(), f"atomic_{args.op_name}.json")
        extra = {"views_dir": os.path.abspath(args.views_dir)} if args.views_dir else None
        script_code = SB.bundle_atomic_op(args.op_name, plan_obj, out_json, extra_paths=extra)
        return {
            "ok": True,
            "op": cmd,
            "atomic_op": args.op_name,
            **br.run_mech_slot(slot_name=args.op_name, script_code=script_code, result_file=out_json, system_name=args.system),
        }
    # --- Workbench Topology & External Data & HUD ---
    if cmd == "create-ss":
        return {"ok": True, "op": cmd, **br.create_static_structural(display_name=args.name)}
    if cmd == "create-ed-anf":
        return {"ok": True, "op": cmd, **br.create_external_data(display_name=args.name, file_path=os.path.abspath(args.anf) if args.anf else "")}
    if cmd == "link-ed-to-model":
        return {
            "ok": True,
            "op": cmd,
            **br.transfer_external_data_to_setup(
                source_system_name=args.source,
                target_system_name=args.target,
                target_component=args.component,
            ),
        }
    if cmd == "reset-project":
        return {"ok": True, "op": cmd, **br.reset_project()}
    if cmd == "hud-status":
        return {"ok": True, "op": cmd, **br.hud_status(text=args.text, run_dir=os.path.abspath(args.run_dir) if args.run_dir else None)}
    if cmd == "hud-continue":
        return {"ok": True, "op": cmd, **br.hud_continue_click(run_dir=os.path.abspath(args.run_dir) if args.run_dir else None)}
    raise ValueError(f"Unsupported wb_atoms command: {cmd}")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Atomic CLI for Ansys Workbench / Mechanical lifecycle ops.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    def _add_conn(p: argparse.ArgumentParser, default_port: str = "18080") -> None:
        p.add_argument("--host", default="127.0.0.1")
        p.add_argument("--port", default=default_port)
        p.add_argument("--timeout", type=float, default=120.0)

    p_open = sub.add_parser("open-wb", help="Launch managed Workbench + bridge.")
    p_open.add_argument("--run-dir", required=True)
    p_open.add_argument("--wbpj", default=None)
    p_open.add_argument("--port", default="auto")
    p_open.add_argument("--bridge-wbjn", default=None)
    p_open.add_argument("--wait-sec", type=int, default=90)
    p_open.add_argument("--mock", action="store_true")

    p_close = sub.add_parser("close-wb", help="Gracefully close own managed Workbench tree.")
    p_close.add_argument("--run-dir", required=True)
    p_close.add_argument("--save", action="store_true")
    p_close.add_argument("--mock", action="store_true")
    _add_conn(p_close, default_port="auto")

    p_st = sub.add_parser("status", help="Instant ping + bridge status.")
    _add_conn(p_st)

    p_in = sub.add_parser("inspect", help="Inspect Workbench project systems.")
    _add_conn(p_in)

    p_op = sub.add_parser("open-project", help="Open existing .wbpj.")
    p_op.add_argument("--wbpj", required=True)
    _add_conn(p_op)

    p_sv = sub.add_parser("save-project", help="Save active .wbpj.")
    p_sv.add_argument("--wbpj", default=None)
    _add_conn(p_sv)

    p_rf = sub.add_parser("refresh-models", help="WB-side Model.Refresh() only.")
    p_rf.add_argument("--systems", default="", help="Comma-separated system names (empty = all).")
    _add_conn(p_rf)

    p_om = sub.add_parser("open-mech", help="Sync & open Mechanical GUI.")
    p_om.add_argument("--system", default=None)
    _add_conn(p_om)

    p_cm = sub.add_parser("close-mech", help="Close Mechanical database(s) without killing Workbench.")
    p_cm.add_argument("--save", action="store_true")
    _add_conn(p_cm)

    p_hd = sub.add_parser("hold-ai", help="Pause/Resume AI human-exclusive hold.")
    p_hd.add_argument("--off", action="store_true", help="Release hold and resume AI queue.")
    _add_conn(p_hd)

    p_lm = sub.add_parser("list-materials", help="List Engineering Data materials.")
    p_lm.add_argument("--system", default=None)
    _add_conn(p_lm)

    p_ex = sub.add_parser("export-xml", help="Export Engineering Data materials to XML.")
    p_ex.add_argument("--xml", required=True)
    p_ex.add_argument("--system", default=None)
    _add_conn(p_ex)

    p_im = sub.add_parser("import-xml", help="Import Engineering Data materials from XML.")
    p_im.add_argument("--xml", required=True)
    p_im.add_argument("--system", default=None)
    _add_conn(p_im)

    # --- SpaceClaim ---
    p_sc = sub.add_parser("build-sip-1q", help="Build parametric 1/4 SIP package in SpaceClaim.")
    p_sc.add_argument("--system", default=None)
    p_sc.add_argument("--half-x", type=float, default=5.5)
    p_sc.add_argument("--half-y", type=float, default=5.75)
    p_sc.add_argument("--sub-thk", type=float, default=0.14)
    p_sc.add_argument("--die-hx", type=float, default=4.241)
    p_sc.add_argument("--die-hy", type=float, default=4.247)
    p_sc.add_argument("--die-thk", type=float, default=0.22)
    p_sc.add_argument("--total-thk", type=float, default=0.68)
    p_sc.add_argument("--headless", action="store_true")
    _add_conn(p_sc)

    p_ig = sub.add_parser("import-geom", help="Import .scdoc/.step geometry file.")
    p_ig.add_argument("--file", required=True)
    p_ig.add_argument("--system", default=None)
    _add_conn(p_ig)

    p_cs = sub.add_parser("close-sc", help="Close SpaceClaim Geometry container.")
    p_cs.add_argument("--system", default=None)
    _add_conn(p_cs)

    # --- Engineering Data ---
    p_gm = sub.add_parser("get-material", help="Read full material snapshot.")
    p_gm.add_argument("--material", required=True)
    p_gm.add_argument("--system", default=None)
    _add_conn(p_gm)

    p_ct = sub.add_parser("set-cte", help="Update a single temperature Secant CTE (ppm/C or 1/C).")
    p_ct.add_argument("--material", required=True)
    p_ct.add_argument("--temp", type=float, required=True)
    p_ct.add_argument("--cte", type=float, required=True)
    p_ct.add_argument("--system", default=None)
    p_ct.add_argument("--allow-insert", action="store_true")
    _add_conn(p_ct)

    p_um = sub.add_parser("upsert-material", help="Create or update temp-dependent material from JSON file or string.")
    p_um.add_argument("--spec-json", required=True)
    p_um.add_argument("--system", default=None)
    _add_conn(p_um)

    p_dm = sub.add_parser("delete-material", help="Delete material from Engineering Data.")
    p_dm.add_argument("--material", required=True)
    p_dm.add_argument("--system", default=None)
    _add_conn(p_dm)

    p_ch = sub.add_parser("share-ed-chain", help="Establish 1-to-1 ED sharing chain.")
    p_ch.add_argument("--systems", required=True, help="Comma-separated ordered system names.")
    _add_conn(p_ch)

    # --- Mechanical ---
    p_imch = sub.add_parser("inspect-mech", help="Inspect Mechanical bodies, materials, Named Selections.")
    p_imch.add_argument("--system", default=None)
    _add_conn(p_imch)

    p_aop = sub.add_parser("run-atomic-op", help="Execute a single fine-grained Mechanical atomic op.")
    p_aop.add_argument("--op-name", required=True)
    p_aop.add_argument("--plan", default=None)
    p_aop.add_argument("--out-json", default=None)
    p_aop.add_argument("--views-dir", default=None)
    p_aop.add_argument("--system", default=None)
    _add_conn(p_aop)

    # --- Offline / Zero-License Diagnostics ---
    p_hp = sub.add_parser("hpc-precheck", help="Read-only anshpc license pool probe (no Workbench needed).")
    p_hp.add_argument("--cores", type=int, default=8)

    p_so = sub.add_parser("read-solve-out", help="Read solve.out HPC N/M diagnostics (no Workbench needed).")
    p_so.add_argument("--wbpj", required=True)
    p_so.add_argument("--system", default="SYS")

    p_ft = sub.add_parser("fit-surface", help="Run pure-stdlib biquadratic fit on surface_nodes.json.")
    p_ft.add_argument("--nodes-json", required=True)
    p_ft.add_argument("--out-json", default=None)

    p_cf = sub.add_parser("check-flags", help="Check waiting_*.flag / pause_request in run-dir.")
    p_cf.add_argument("--run-dir", required=True)

    # --- Workbench Topology & External Data & HUD ---
    p_css = sub.add_parser("create-ss", help="Create Static Structural system.")
    p_css.add_argument("--name", default="AI_Static_Structural")
    _add_conn(p_css)

    p_ced = sub.add_parser("create-ed-anf", help="Create External Data system with optional .anf.")
    p_ced.add_argument("--name", default="ED_Trace")
    p_ced.add_argument("--anf", default="")
    _add_conn(p_ced)

    p_lnk = sub.add_parser("link-ed-to-model", help="Transfer External Data Setup to target Model.")
    p_lnk.add_argument("--source", required=True)
    p_lnk.add_argument("--target", required=True)
    p_lnk.add_argument("--component", default="Model")
    _add_conn(p_lnk)

    p_rst = sub.add_parser("reset-project", help="Reset current unsaved Workbench session.")
    _add_conn(p_rst)

    p_hs = sub.add_parser("hud-status", help="Update HUD status text and register run_dir.")
    p_hs.add_argument("--text", required=True)
    p_hs.add_argument("--run-dir", default=None)
    _add_conn(p_hs)

    p_hc = sub.add_parser("hud-continue", help="Trigger HUD Continue button handler.")
    p_hc.add_argument("--run-dir", default=None)
    _add_conn(p_hc)

    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    raw = list(argv) if argv is not None else sys.argv[1:]
    if "--self-test" in raw or "self-test" in raw:
        return _self_test()
    parser = build_parser()
    cmd_hint = raw[0] if raw else ""
    try:
        args = parser.parse_args(raw)
        cmd_hint = str(getattr(args, "cmd", cmd_hint))
        res = atom_dispatch(args.cmd, args)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res.get("ok", True) else 1
    except SystemExit as se:
        code = int(se.code) if isinstance(se.code, int) else 1
        if code != 0:
            print(json.dumps({"ok": False, "op": cmd_hint, "error": f"CLI_ARGUMENT_ERROR (exit={code})"}, ensure_ascii=False))
        return code
    except Exception as ex:
        print(json.dumps({"ok": False, "op": cmd_hint, "error": f"{type(ex).__name__}: {ex}"}, ensure_ascii=False))
        return 1


def _self_test() -> int:
    td = tempfile.mkdtemp(prefix="wb_atoms_st_")
    try:
        # 1. open-wb / close-wb mock round-trip
        r_open = atom_open_wb(run_dir=td, port="auto", mock=True)
        assert r_open["ok"] is True and os.path.isfile(os.path.join(td, "process_record.txt"))
        r_close = atom_close_wb(run_dir=td, mock=True)
        assert r_close["ok"] is True and os.path.isfile(r_close["close_report_path"])

        # 2. Dispatch coverage with fake bridge client
        class _FakeBr:
            def ping(self) -> Dict[str, Any]:
                return {"pong": True}

            def get_status(self) -> Dict[str, Any]:
                return {"port": 18080}

            def inspect_project(self) -> Dict[str, Any]:
                return {"systems": [{"name": "SYS"}]}

            def open_project(self, p: str) -> Dict[str, Any]:
                return {"opened": True, "wbpj_path": p}

            def save_project(self, wbpj_path: Optional[str] = None) -> Dict[str, Any]:
                return {"saved": True, "wbpj_path": wbpj_path}

            def refresh_models(self, system_names: Optional[List[str]] = None) -> Dict[str, Any]:
                return {"refreshed": system_names or ["SYS"], "count": 1}

            def sync_and_open_mechanical(self, system_name: Optional[str] = None) -> Dict[str, Any]:
                return {"opened": True, "system_name": system_name or "SYS"}

            def close_project(self, save_before_close: bool = True) -> Dict[str, Any]:
                return {"closed": True, "saved_before_close": save_before_close}

            def set_human_hold(self, held: bool = True) -> Dict[str, Any]:
                return {"held": held}

            def list_materials(self, system_name: Optional[str] = None) -> Dict[str, Any]:
                return {"materials": ["EMC_A01"]}

            def ed_export_xml(self, xml_path: str, system_name: Optional[str] = None) -> Dict[str, Any]:
                return {"exported": True, "xml_path": xml_path}

            def ed_import_xml(self, xml_path: str, system_name: Optional[str] = None) -> Dict[str, Any]:
                return {"imported": True, "xml_path": xml_path}

            def build_parametric_sip_1q(self, **kw: Any) -> Dict[str, Any]:
                return {"built": True}

            def import_geometry_file(self, geometry_path: str, system_name: Optional[str] = None) -> Dict[str, Any]:
                return {"imported": True, "geometry_path": geometry_path}

            def close_spaceclaim(self, system_name: Optional[str] = None) -> Dict[str, Any]:
                return {"closed_spaceclaim_systems": ["SYS"]}

            def ed_get_material_snapshot(self, material_name: str, system_name: Optional[str] = None) -> Dict[str, Any]:
                return {"material_name": material_name}

            def ed_set_cte_point(self, **kw: Any) -> Dict[str, Any]:
                return {"updated": True, **kw}

            def ed_upsert_material(self, **kw: Any) -> Dict[str, Any]:
                return {"upserted": True}

            def ed_delete_material(self, material_name: str, system_name: Optional[str] = None) -> Dict[str, Any]:
                return {"deleted": True}

            def share_ed_chain(self, system_names: List[str]) -> Dict[str, Any]:
                return {"links": []}

            def inspect_mechanical(self, system_name: Optional[str] = None) -> Dict[str, Any]:
                return {"bodies": []}

            def run_mech_slot(self, **kw: Any) -> Dict[str, Any]:
                return {"slot_ok": True, "slot": kw.get("slot_name")}

            def create_static_structural(self, display_name: str = "SS") -> Dict[str, Any]:
                return {"system_name": "SYS", "display_text": display_name}

            def create_external_data(self, display_name: str, file_path: str = "") -> Dict[str, Any]:
                return {"system_name": "SYS 1", "file_path": file_path}

            def transfer_external_data_to_setup(self, **kw: Any) -> Dict[str, Any]:
                return {"linked": True}

            def reset_project(self) -> Dict[str, Any]:
                return {"reset": True}

            def hud_status(self, **kw: Any) -> Dict[str, Any]:
                return {"ok": True}

            def hud_continue_click(self, **kw: Any) -> Dict[str, Any]:
                return {"continued": True}

        parser = build_parser()
        fb = _FakeBr()
        mat_spec = json.dumps({
            "material_name": "EMC", "density_kg_m3": 1950.0, "tref_c": 175.0,
            "temps_c": [25.0], "youngs_modulus_pa": [2e10], "poissons_ratio": [0.24], "secant_cte_per_c": [1.5e-5],
        })
        nodes_file = os.path.join(td, "nodes.json")
        with open(nodes_file, "w", encoding="utf-8") as nf:
            json.dump({"nodes": [[ix, iy, 0.0, 10.0 - 0.5 * (ix * ix + iy * iy)] for ix in range(4) for iy in range(4)]}, nf)
        for argv_case in (
            ["status"],
            ["inspect"],
            ["open-project", "--wbpj", os.path.join(td, "a.wbpj")],
            ["save-project", "--wbpj", os.path.join(td, "a.wbpj")],
            ["refresh-models", "--systems", "SYS,SYS 1"],
            ["open-mech", "--system", "SYS"],
            ["close-mech", "--save"],
            ["hold-ai"],
            ["hold-ai", "--off"],
            ["list-materials", "--system", "SYS"],
            ["export-xml", "--xml", os.path.join(td, "m.xml")],
            ["import-xml", "--xml", os.path.join(td, "m.xml")],
            ["build-sip-1q", "--system", "SYS", "--headless"],
            ["import-geom", "--file", os.path.join(td, "a.scdoc")],
            ["close-sc", "--system", "SYS"],
            ["get-material", "--material", "EMC"],
            ["set-cte", "--material", "EMC", "--temp", "30", "--cte", "15.5"],
            ["upsert-material", "--spec-json", mat_spec],
            ["delete-material", "--material", "EMC"],
            ["share-ed-chain", "--systems", "SYS,SYS 1"],
            ["inspect-mech", "--system", "SYS"],
            ["run-atomic-op", "--op-name", "set_solver_cores", "--system", "SYS"],
            ["fit-surface", "--nodes-json", nodes_file],
            ["check-flags", "--run-dir", td],
            ["create-ss", "--name", "SS1"],
            ["create-ed-anf", "--name", "ED1"],
            ["link-ed-to-model", "--source", "SYS 1", "--target", "SYS"],
            ["reset-project"],
            ["hud-status", "--text", "hi"],
            ["hud-continue", "--run-dir", td],
        ):
            out = atom_dispatch(argv_case[0], parser.parse_args(argv_case), client=fb)
            assert out["ok"] is True, f"Failed {argv_case}: {out}"
    finally:
        shutil.rmtree(td, ignore_errors=True)
    print("[PASS] wb_atoms self-test")
    return 0


if __name__ == "__main__":
    sys.exit(main())
