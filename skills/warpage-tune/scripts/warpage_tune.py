#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Runtime Attach Tuning CLI (warpage-tune).
Executes atomic read/write interventions against a live Ansys Workbench 2020 R2 Bridge (:18080)
and records every command into <run_dir>/interrupts.jsonl for warpage-study checkpoint consumption.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from typing import Any, Dict, List, Optional

SCRIPTS_DIR = os.path.dirname(os.path.abspath(__file__))
SKILL_DIR = os.path.abspath(os.path.join(SCRIPTS_DIR, ".."))


def _resolve_repo_root(start_dir: str) -> str:
    env_root = os.environ.get("AI_STCO_REPO_ROOT", "").strip()
    if env_root and os.path.isdir(os.path.join(env_root, "ai_controller")):
        return os.path.abspath(env_root)
    marker = os.path.join(start_dir, ".repo_root")
    if os.path.isfile(marker):
        with open(marker, "r", encoding="utf-8") as mf:
            cand = mf.read().strip()
        if cand and os.path.isdir(os.path.join(cand, "ai_controller")):
            return os.path.abspath(cand)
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
ATOMS_SCRIPTS_DIR = os.path.join(REPO_ROOT, "skills", "warpage-atoms", "scripts")

for _p in (SCRIPTS_DIR, REPO_ROOT, ATOMS_SCRIPTS_DIR):
    if _p not in sys.path:
        sys.path.insert(0, _p)

try:
    from ai_controller.ansys_client import Ansys2020BridgeClient
except ImportError:
    class Ansys2020BridgeClient:  # type: ignore[no-redef]
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            raise RuntimeError("ai_controller.ansys_client not found; set AI_STCO_REPO_ROOT or pass --mock.")

import interrupt_ledger as IL
import mock_bridge as MB
import session as TS

try:
    import metrics_atoms as M
except ImportError:
    class _FallbackMetrics:
        @staticmethod
        def ppm_to_per_c(ppm: float) -> tuple[float, Optional[str]]:
            val = float(ppm)
            if abs(val) > 0.0 and abs(val) < 1e-2:
                raise ValueError(f"CTE value {val} appears to be in 1/C rather than ppm/C.")
            warn = f"Unusually large CTE {val} ppm/C" if abs(val) > 250.0 else None
            return val * 1.0e-6, warn

    M = _FallbackMetrics()  # type: ignore[assignment]

VALID_STOP_AT = (
    "next",
    "build-ed",
    "build-leg",
    "build-saved",
    "build-end",
    "round-start",
    "prep",
    "settings",
    "solve",
    "results",
    "restore",
)


def _client_or_default(client: Optional[Any], host: str = "127.0.0.1", port: int = 18080) -> Any:
    return client if client is not None else Ansys2020BridgeClient(host=host, port=port, timeout=120.0)


def pause_request_path(run_dir: str) -> str:
    return os.path.join(os.path.abspath(run_dir), "pause_request")


def cmd_inspect(run_dir: str, host: str = "127.0.0.1", port: int = 18080, client: Optional[Any] = None) -> Dict[str, Any]:
    br = _client_or_default(client, host, port)
    data = br.inspect_project()
    IL.append_interrupt(run_dir, op="inspect", applied_to_bridge=True)
    return data


def cmd_get_material(
    run_dir: str,
    material: str,
    system_name: Optional[str] = None,
    host: str = "127.0.0.1",
    port: int = 18080,
    client: Optional[Any] = None,
) -> Dict[str, Any]:
    br = _client_or_default(client, host, port)
    snap = br.ed_get_material_snapshot(material_name=material, system_name=system_name)
    IL.append_interrupt(
        run_dir,
        op="get_material",
        target={"system_name": system_name, "material": material},
        applied_to_bridge=True,
    )
    return snap


def cmd_set_cte(
    run_dir: str,
    material: str,
    temp_c: float,
    cte_ppm: float,
    system_name: Optional[str] = None,
    leg: Optional[str] = None,
    allow_insert: bool = False,
    host: str = "127.0.0.1",
    port: int = 18080,
    client: Optional[Any] = None,
) -> Dict[str, Any]:
    # Strict Review P0 #1: validate ppm/C externally, convert to 1/C ONLY at bridge boundary
    cte_per_c, warn = M.ppm_to_per_c(float(cte_ppm))
    br = _client_or_default(client, host, port)
    br_res = br.ed_set_cte_point(
        material_name=material,
        temp_c=float(temp_c),
        cte_per_c=cte_per_c,
        system_name=system_name,
        allow_insert=allow_insert,
    )
    entry = IL.append_interrupt(
        run_dir,
        op="set_cte",
        target={"system_name": system_name, "material": material, "temp_c": float(temp_c), "leg": leg},
        value={"cte_ppm": float(cte_ppm), "cte_per_c": cte_per_c, "warning": warn},
        applied_to_bridge=True,
    )
    return {"ledger_entry": entry, "bridge_result": br_res, "warning": warn}


def cmd_set_cores(run_dir: str, cores: int, leg: Optional[str] = None) -> Dict[str, Any]:
    if int(cores) < 1 or int(cores) > 12:
        raise ValueError(f"cores must be in 1..12, got {cores}")
    entry = IL.append_interrupt(
        run_dir,
        op="set_cores",
        target={"leg": leg},
        value={"cores": int(cores)},
        applied_to_bridge=False,
        note="Non-math operational override; takes effect at next settings gate without invalidating current round.",
    )
    return {"ledger_entry": entry}


def cmd_set_env_temp(run_dir: str, temp_c: float, leg: Optional[str] = None) -> Dict[str, Any]:
    """Set thermal load environment temperature temp_c (NEVER Tref)."""
    entry = IL.append_interrupt(
        run_dir,
        op="set_env_temp",
        target={"leg": leg},
        value={"temp_c": float(temp_c)},
        applied_to_bridge=False,
    )
    return {"ledger_entry": entry}


def cmd_set_mesh_size(run_dir: str, element_size_mm: float, leg: Optional[str] = None) -> Dict[str, Any]:
    if float(element_size_mm) <= 0.0:
        raise ValueError(f"element_size_mm must be > 0, got {element_size_mm}")
    entry = IL.append_interrupt(
        run_dir,
        op="set_mesh_size",
        target={"leg": leg},
        value={"element_size_mm": float(element_size_mm)},
        applied_to_bridge=False,
    )
    return {"ledger_entry": entry}


def cmd_save(
    run_dir: str,
    wbpj_path: Optional[str] = None,
    host: str = "127.0.0.1",
    port: int = 18080,
    client: Optional[Any] = None,
) -> Dict[str, Any]:
    br = _client_or_default(client, host, port)
    res = br.save_project(wbpj_path=wbpj_path, overwrite=True)
    IL.append_interrupt(run_dir, op="save", value={"wbpj_path": wbpj_path}, applied_to_bridge=True)
    return res


def cmd_pause(run_dir: str, stop_at: str = "next", leg: Optional[str] = None) -> Dict[str, Any]:
    if stop_at not in VALID_STOP_AT:
        raise ValueError(f"Invalid stop_at '{stop_at}'. Valid choices: {VALID_STOP_AT}")
    os.makedirs(run_dir, exist_ok=True)
    payload: Dict[str, Any] = {"stop_at": stop_at}
    if leg:
        payload["leg"] = str(leg)
    pr_path = pause_request_path(run_dir)
    with open(pr_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    entry = IL.append_interrupt(run_dir, op="pause", target={"leg": leg}, value=payload, applied_to_bridge=False)
    return {
        "pause_request": pr_path,
        "payload": payload,
        "ledger_entry": entry,
        "note": "Pause takes effect at the next checkpoint (not an immediate kill). Use 'resume' to continue.",
    }


def cmd_resume(run_dir: str) -> Dict[str, Any]:
    pr_path = pause_request_path(run_dir)
    existed = os.path.exists(pr_path)
    if existed:
        os.remove(pr_path)
    entry = IL.append_interrupt(run_dir, op="resume", value={"removed_pause_request": existed}, applied_to_bridge=False)
    return {"resumed": True, "removed_pause_request": existed, "ledger_entry": entry}


def _self_test() -> int:
    import shutil
    import tempfile

    td = tempfile.mkdtemp(prefix="wt_st_")
    try:
        r = cmd_pause(td, stop_at="next")
        assert os.path.isfile(r["pause_request"])
        cmd_resume(td)
        assert not os.path.exists(r["pause_request"])
    finally:
        shutil.rmtree(td, ignore_errors=True)
    print("[PASS] warpage_tune self-test")
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    raw = argv if argv is not None else sys.argv[1:]
    if "--self-test" in raw or "--selftest" in raw or "self-test" in raw:
        return _self_test()

    parser = argparse.ArgumentParser(description="Live Workbench tuning & interrupt ledger CLI (19 commands + attach 3-tier gate).")
    parser.add_argument("--run-dir", required=True, help="Active run directory holding interrupts.jsonl and pause_request.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=18080)

    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("inspect")
    sub.add_parser("commands", help="Print commands.json catalog.")

    p_gm = sub.add_parser("get-material")
    p_gm.add_argument("--material", required=True)
    p_gm.add_argument("--system", default=None)

    p_cte = sub.add_parser("set-cte")
    p_cte.add_argument("--material", required=True)
    p_cte.add_argument("--temp", type=float, required=True)
    p_cte.add_argument("--cte-ppm", type=float, required=True, help="Secant CTE strictly in ppm/C.")
    p_cte.add_argument("--system", default=None)
    p_cte.add_argument("--leg", default=None)
    p_cte.add_argument("--allow-insert", action="store_true")

    p_cor = sub.add_parser("set-cores")
    p_cor.add_argument("--cores", type=int, required=True)
    p_cor.add_argument("--leg", default=None)

    p_tr = sub.add_parser("set-env-temp")
    p_tr.add_argument("--temp-c", type=float, required=True, help="Load environment temperature in C (NOT Tref).")
    p_tr.add_argument("--leg", default=None)

    p_ms = sub.add_parser("set-mesh-size")
    p_ms.add_argument("--element-size-mm", type=float, required=True)
    p_ms.add_argument("--leg", default=None)

    p_sv = sub.add_parser("save")
    p_sv.add_argument("--wbpj", default=None)

    p_ps = sub.add_parser("pause")
    p_ps.add_argument("--stop-at", default="next", choices=VALID_STOP_AT)
    p_ps.add_argument("--leg", default=None)

    sub.add_parser("resume")
    sub.add_parser("history")

    p_ex = sub.add_parser("exec", help="Execute any catalog command with before/after ledger recording.")
    p_ex.add_argument("--id", dest="cmd_id", required=True)
    p_ex.add_argument("--args", dest="args_json", default="{}")
    p_ex.add_argument("--leg", default=None)
    p_ex.add_argument("--mode", choices=["standalone", "attach"], default="attach")
    p_ex.add_argument("--active-leg", default=None)
    p_ex.add_argument("--source", choices=["user", "restore", "attach"], default="user")
    p_ex.add_argument("--mock", action="store_true")

    args = parser.parse_args(raw)
    if args.cmd == "inspect":
        out = cmd_inspect(args.run_dir, args.host, args.port)
    elif args.cmd == "commands":
        out = TS.load_commands_catalog()
    elif args.cmd == "get-material":
        out = cmd_get_material(args.run_dir, args.material, args.system, args.host, args.port)
    elif args.cmd == "set-cte":
        out = cmd_set_cte(args.run_dir, args.material, args.temp, args.cte_ppm, args.system, args.leg, args.allow_insert, args.host, args.port)
    elif args.cmd == "set-cores":
        out = cmd_set_cores(args.run_dir, args.cores, args.leg)
    elif args.cmd == "set-env-temp":
        out = cmd_set_env_temp(args.run_dir, args.temp_c, args.leg)
    elif args.cmd == "set-mesh-size":
        out = cmd_set_mesh_size(args.run_dir, args.element_size_mm, args.leg)
    elif args.cmd == "save":
        out = cmd_save(args.run_dir, args.wbpj, args.host, args.port)
    elif args.cmd == "pause":
        out = cmd_pause(args.run_dir, args.stop_at, args.leg)
    elif args.cmd == "resume":
        out = cmd_resume(args.run_dir)
    elif args.cmd == "history":
        out = {"entries": IL.read_all_interrupts(args.run_dir)}
    elif args.cmd == "exec":
        br = MB.MockTuneBridge() if args.mock else _client_or_default(None, args.host, args.port)
        sess = TS.TuneSession(
            session_dir=args.run_dir,
            mode=args.mode,
            bridge=br,
            direct_dir=args.run_dir,
            active_leg=args.active_leg or args.leg,
        )
        out = sess.exec_command(args.cmd_id, json.loads(args.args_json), leg=args.leg, source=args.source)
    else:
        raise ValueError(args.cmd)

    print(json.dumps(out, ensure_ascii=False, indent=2))
    if isinstance(out, dict) and str(out.get("status") or "").upper() in ("REJECTED", "FAIL", "ERROR", "BLOCKED"):
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
