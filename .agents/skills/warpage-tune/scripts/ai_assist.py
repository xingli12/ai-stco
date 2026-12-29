#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Lightweight AI Assist Mode CLI (ai_assist.py).
- open --wbpj <path> --session-dir <dir> [--mock] : writes assist_session.json (port, pid, wbpj)
- inspect --session-dir <dir> [--mock]            : deduplicates materials & Secant CTE tables across systems
                                                    into project_summary.json (read-only).
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
from typing import Any, Dict, List, Optional, Sequence

SCRIPTS_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, SCRIPTS_DIR)

import mock_bridge as MB


def _is_pid_in_subtree(root_pid: int, candidate_pid: int, ppid_map: Dict[int, int]) -> bool:
    if int(candidate_pid) == int(root_pid):
        return True
    cur = int(candidate_pid)
    visited = set()
    while cur in ppid_map and cur not in visited:
        visited.add(cur)
        parent = int(ppid_map[cur])
        if parent == int(root_pid):
            return True
        if parent <= 0 or parent == cur:
            break
        cur = parent
    return False


def assert_own_bridge(
    session_dir: str,
    port: int,
    pid_owner_fn: Optional[Any] = None,
    ppid_map: Optional[Dict[int, int]] = None,
) -> Dict[str, Any]:
    """
    Own-bridge ownership guard (P2-11):
    Verifies the TCP listener PID on `port` belongs to the `bridge_pid` subtree
    recorded in `<session_dir>/assist_session.json`. Refuses foreign bridges.
    """
    sess_path = os.path.join(os.path.abspath(session_dir), "assist_session.json")
    if not os.path.isfile(sess_path):
        raise PermissionError(f"OWN_BRIDGE_SESSION_MISSING: {sess_path} not found; refusing blind connect.")
    with open(sess_path, "r", encoding="utf-8") as sf:
        meta = json.load(sf)
    expected_root = int(meta.get("bridge_pid", -1))
    recorded_port = int(meta.get("port", -1))
    if recorded_port != int(port):
        raise PermissionError(
            f"OWN_BRIDGE_PORT_MISMATCH: session recorded port={recorded_port}, requested port={port} (may belong to another bridge)."
        )
    if pid_owner_fn is None:
        return {"verified": True, "mode": "no_probe", "root_pid": expected_root, "port": int(port)}

    owner_pid = pid_owner_fn(int(port))
    if owner_pid is None:
        raise PermissionError(f"OWN_BRIDGE_UNLISTENING: no listener found on port {port}.")
    tree = ppid_map if ppid_map is not None else {}
    if not _is_pid_in_subtree(expected_root, int(owner_pid), tree):
        raise PermissionError(
            f"OWN_BRIDGE_MISMATCH: port {port} listener PID {owner_pid} is NOT inside own bridge PID {expected_root} subtree "
            "(可能连到别人的桥，已拒绝)."
        )
    return {"verified": True, "root_pid": expected_root, "listener_pid": int(owner_pid), "port": int(port)}


def open_assist_session(
    wbpj_path: str,
    session_dir: str,
    port: int = 18080,
    pid: Optional[int] = None,
    bridge: Optional[Any] = None,
    mock: bool = False,
) -> Dict[str, Any]:
    os.makedirs(session_dir, exist_ok=True)
    if not mock and not os.path.isfile(wbpj_path):
        raise FileNotFoundError(f"wbpj not found: {wbpj_path}")
    if bridge is not None and hasattr(bridge, "open_project"):
        bridge.open_project(wbpj_path)
    meta = {
        "opened_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "wbpj_path": os.path.abspath(wbpj_path),
        "port": int(port),
        "bridge_pid": int(pid if pid is not None else os.getpid()),
        "mode": "mock" if mock else "live",
    }
    sess_path = os.path.join(os.path.abspath(session_dir), "assist_session.json")
    with open(sess_path, "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)
    return meta


def inspect_assist_project(
    session_dir: str,
    bridge: Any,
    port: Optional[int] = None,
    pid_owner_fn: Optional[Any] = None,
    ppid_map: Optional[Dict[int, int]] = None,
) -> Dict[str, Any]:
    """Read-only probe of all systems + deduplicated materials & Secant CTE tables -> project_summary.json."""
    if port is not None:
        assert_own_bridge(session_dir, port=port, pid_owner_fn=pid_owner_fn, ppid_map=ppid_map)
    proj = bridge.inspect_project()
    systems = list(proj.get("systems") or [])
    dedup_mats: Dict[str, Dict[str, Any]] = {}
    for s in systems:
        sname = s.get("name")
        mat_names = list(s.get("materials") or [])
        if not mat_names and hasattr(bridge, "list_materials"):
            mat_names = list((bridge.list_materials(system_name=sname) or {}).get("materials") or [])
        for mname in mat_names:
            if mname in dedup_mats:
                dedup_mats[mname]["systems"].append(sname)
                continue
            snap = bridge.ed_get_material_snapshot(mname, system_name=sname)
            dedup_mats[mname] = {
                "tref_c": snap.get("tref_c"),
                "secant_cte_table": snap.get("secant_cte_table") or [],
                "systems": [sname],
            }

    summary = {
        "inspected_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "system_count": len(systems),
        "systems": systems,
        "materials": dedup_mats,
    }
    out_path = os.path.join(os.path.abspath(session_dir), "project_summary.json")
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)
    return summary


def main(argv: Optional[Sequence[str]] = None) -> int:
    raw = list(argv) if argv is not None else sys.argv[1:]
    if "--self-test" in raw:
        return _self_test()

    parser = argparse.ArgumentParser(description="warpage-tune AI Assist read-only project inspector.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_op = sub.add_parser("open")
    p_op.add_argument("--wbpj", required=True)
    p_op.add_argument("--session-dir", required=True)
    p_op.add_argument("--port", type=int, default=18080)
    p_op.add_argument("--mock", action="store_true")

    p_in = sub.add_parser("inspect")
    p_in.add_argument("--session-dir", required=True)
    p_in.add_argument("--port", type=int, default=None)
    p_in.add_argument("--mock", action="store_true")

    args = parser.parse_args(raw)
    if args.cmd == "open":
        br = MB.MockTuneBridge() if args.mock else None
        out = open_assist_session(args.wbpj, args.session_dir, port=args.port, bridge=br, mock=args.mock)
    elif args.cmd == "inspect":
        br = MB.MockTuneBridge() if args.mock else None
        if br is None:
            raise RuntimeError("Live ai_assist inspect requires a connected Ansys2020BridgeClient or --mock.")
        out = inspect_assist_project(args.session_dir, bridge=br)
    else:
        raise ValueError(args.cmd)
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


def _self_test() -> int:
    import shutil
    import tempfile

    td = tempfile.mkdtemp(prefix="ai_assist_st_")
    try:
        br = MB.MockTuneBridge()
        meta = open_assist_session(os.path.join(td, "demo.wbpj"), td, port=18080, pid=5000, bridge=br, mock=True)
        assert os.path.isfile(os.path.join(td, "assist_session.json")) and meta["port"] == 18080
        # Own-bridge ownership guard: child PID 5001 in subtree of 5000 passes; foreign PID 9999 fails
        ok_own = assert_own_bridge(td, port=18080, pid_owner_fn=lambda _p: 5001, ppid_map={5001: 5000})
        assert ok_own["verified"] and ok_own["listener_pid"] == 5001
        failed_foreign = False
        try:
            assert_own_bridge(td, port=18080, pid_owner_fn=lambda _p: 9999, ppid_map={9999: 1})
        except PermissionError as pe:
            failed_foreign = "OWN_BRIDGE_MISMATCH" in str(pe)
        assert failed_foreign, "Foreign bridge PID must be rejected"
        summ = inspect_assist_project(td, bridge=br, port=18080, pid_owner_fn=lambda _p: 5001, ppid_map={5001: 5000})
        assert os.path.isfile(os.path.join(td, "project_summary.json"))
        assert "EMC_A01" in summ["materials"]
    finally:
        shutil.rmtree(td, ignore_errors=True)
    print("[PASS] ai_assist self-test")
    return 0


if __name__ == "__main__":
    sys.exit(main())
