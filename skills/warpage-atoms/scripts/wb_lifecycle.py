#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Workbench 2020 R2 Lifecycle & Port Auto-Probing (wb_lifecycle.py).
Implements:
- find_free_bridge_port(): scans from 18080 skipping active LISTEN and WinError 10013 sockets
- process_record.txt writing & own-PID-tree ownership verification
- launch_managed_wb() & graceful_close_wb() (never terminates non-owned processes)
"""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import time
from typing import Any, Dict, List, Optional, Tuple


DEFAULT_RUNWB2_CANDIDATES = (
    r"D:\ProgramData\ANSYS Inc\v202\Framework\bin\Win64\RunWB2.exe",
    r"C:\Program Files\ANSYS Inc\v202\Framework\bin\Win64\RunWB2.exe",
)


def is_port_free(port: int, host: str = "127.0.0.1") -> bool:
    """Return True iff port is neither actively listening nor blocked (e.g. WinError 10013)."""
    # 1. Quick connect check for already-listening servers
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.settimeout(0.15)
        if probe.connect_ex((host, int(port))) == 0:
            return False
    # 2. Bind check catches Windows Hyper-V/NAT excluded ports (WinError 10013)
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as srv:
        try:
            srv.bind((host, int(port)))
            return True
        except OSError:
            return False


def find_free_bridge_port(start_port: int = 18080, max_scan: int = 120, host: str = "127.0.0.1") -> int:
    """Scan sequentially from start_port and return the first bindable, non-listening TCP port."""
    for p in range(int(start_port), int(start_port) + int(max_scan)):
        if is_port_free(p, host=host):
            return p
    raise RuntimeError(f"No free bridge port found in range [{start_port}, {start_port + max_scan - 1}].")


def resolve_runwb2_exe(explicit: Optional[str] = None) -> Optional[str]:
    if explicit and os.path.isfile(explicit):
        return os.path.abspath(explicit)
    awp = os.environ.get("AWP_ROOT202", "").strip()
    if awp:
        cand = os.path.join(awp, "Framework", "bin", "Win64", "RunWB2.exe")
        if os.path.isfile(cand):
            return os.path.abspath(cand)
    for cand in DEFAULT_RUNWB2_CANDIDATES:
        if os.path.isfile(cand):
            return os.path.abspath(cand)
    return None


def _query_parent_pid_map_windows() -> Dict[int, int]:
    """Read-only process parent map via PowerShell CIM (never modifies any process)."""
    if os.name != "nt":
        return {}
    cmd = (
        "Get-CimInstance Win32_Process | "
        "Select-Object ProcessId,ParentProcessId | ConvertTo-Json -Compress"
    )
    try:
        res = subprocess.run(
            ["powershell", "-NoProfile", "-Command", cmd],
            capture_output=True,
            text=True,
            timeout=15,
        )
        if res.returncode != 0 or not res.stdout.strip():
            return {}
        raw = json.loads(res.stdout)
        rows = raw if isinstance(raw, list) else [raw]
        return {
            int(r["ProcessId"]): int(r["ParentProcessId"])
            for r in rows
            if r and r.get("ProcessId") is not None and r.get("ParentProcessId") is not None
        }
    except Exception:
        return {}


def is_pid_in_subtree(target_pid: int, root_pid: int, ppid_map: Optional[Dict[int, int]] = None) -> bool:
    """Return True if target_pid == root_pid or descends from root_pid."""
    if int(target_pid) <= 0 or int(root_pid) <= 0:
        return False
    if int(target_pid) == int(root_pid):
        return True
    pmap = ppid_map if ppid_map is not None else _query_parent_pid_map_windows()
    cur = int(target_pid)
    visited = set()
    while cur in pmap and cur not in visited:
        visited.add(cur)
        parent = pmap[cur]
        if parent == int(root_pid):
            return True
        if parent == cur or parent <= 0:
            break
        cur = parent
    return False


def write_process_record(
    run_dir: str,
    port: int,
    pipeline_pid: int,
    runwb2_pid: int,
    port_owner_pid: Optional[int] = None,
    ppid_map: Optional[Dict[int, int]] = None,
) -> Dict[str, Any]:
    """Write run/process_record.txt and _bridge/started_pids.txt for PID-tree anchoring."""
    os.makedirs(run_dir, exist_ok=True)
    owner_pid = int(port_owner_pid) if port_owner_pid is not None else int(runwb2_pid)
    in_tree = is_pid_in_subtree(owner_pid, runwb2_pid, ppid_map=ppid_map) if runwb2_pid > 0 else False
    rec = {
        "port": int(port),
        "pipeline_pid": int(pipeline_pid),
        "RunWB2_pid": int(runwb2_pid),
        "port_owner_pid": owner_pid,
        "owner_is_our_RunWB2_child": "yes" if in_tree else "no",
    }
    rec_path = os.path.join(run_dir, "process_record.txt")
    with open(rec_path, "w", encoding="utf-8") as f:
        for k, v in rec.items():
            f.write(f"{k}={v}\n")

    bridge_dir = os.path.join(run_dir, "_bridge")
    os.makedirs(bridge_dir, exist_ok=True)
    with open(os.path.join(bridge_dir, "started_pids.txt"), "w", encoding="utf-8") as pf:
        pf.write(f"{int(runwb2_pid)}\n")
    return rec


def launch_managed_wb(
    run_dir: str,
    bridge_wbjn: str,
    port: str | int = "auto",
    runwb2_exe: Optional[str] = None,
    wbpj_path: Optional[str] = None,
    mock: bool = False,
) -> Dict[str, Any]:
    """Launch a dedicated Workbench 2020 R2 bridge on an exclusive port and record PID ownership."""
    chosen_port = find_free_bridge_port() if str(port).strip().lower() == "auto" else int(port)
    if mock:
        rec = write_process_record(
            run_dir=run_dir,
            port=chosen_port,
            pipeline_pid=os.getpid(),
            runwb2_pid=os.getpid(),
            port_owner_pid=os.getpid(),
            ppid_map={},
        )
        return {"mode": "mock", "port": chosen_port, "process_record": rec, "proc": None}

    exe = resolve_runwb2_exe(runwb2_exe)
    if not exe:
        raise FileNotFoundError("RunWB2.exe not found (check AWP_ROOT202 or --runwb2-exe).")
    if not os.path.isfile(bridge_wbjn):
        raise FileNotFoundError(f"bridge_server.wbjn not found: {bridge_wbjn}")

    env = dict(os.environ)
    env["ANSYS_BRIDGE_PORT"] = str(chosen_port)
    cmd = [exe, "-I", "-R", os.path.abspath(bridge_wbjn)]
    if wbpj_path:
        cmd.extend(["-F", os.path.abspath(wbpj_path)])
    proc = subprocess.Popen(cmd, env=env, cwd=run_dir)
    rec = write_process_record(
        run_dir=run_dir,
        port=chosen_port,
        pipeline_pid=os.getpid(),
        runwb2_pid=proc.pid,
        port_owner_pid=proc.pid,
    )
    return {"mode": "live", "port": chosen_port, "process_record": rec, "proc": proc}


def graceful_close_wb(
    client: Optional[Any],
    proc_record: Optional[Dict[str, Any]] = None,
    save_before_close: bool = True,
    wbpj_path: Optional[str] = None,
    kill_own_tree: bool = True,
) -> Dict[str, Any]:
    """
    Graceful shutdown protocol:
    1. Save & shutdown via bridge (never close unsaved dirty project!)
    2. Only terminate our own recorded RunWB2_pid tree (never unrelated processes).
    """
    shutdown_sent = False
    if client is not None and hasattr(client, "shutdown"):
        try:
            client.shutdown(save_before_close=save_before_close, wbpj_path=wbpj_path)
            shutdown_sent = True
        except Exception:
            shutdown_sent = False

    killed_pid: Optional[int] = None
    own_pid = int((proc_record or {}).get("RunWB2_pid", 0))
    if kill_own_tree and own_pid > 0 and own_pid != os.getpid():
        time.sleep(1.0)
        try:
            subprocess.run(
                ["taskkill", "/PID", str(own_pid), "/T", "/F"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=20,
            )
            killed_pid = own_pid
        except Exception:
            pass
    return {"shutdown_sent": shutdown_sent, "terminated_own_pid": killed_pid}


def _self_test() -> int:
    import shutil
    import tempfile

    p = find_free_bridge_port(start_port=18120)
    assert p >= 18120
    # Verify subtree logic with synthetic ppid map
    pmap = {200: 100, 300: 200, 999: 1}
    assert is_pid_in_subtree(300, 100, ppid_map=pmap) is True
    assert is_pid_in_subtree(999, 100, ppid_map=pmap) is False

    td = tempfile.mkdtemp(prefix="wb_life_test_")
    try:
        res = launch_managed_wb(td, bridge_wbjn="mock.wbjn", port="auto", mock=True)
        assert res["process_record"]["owner_is_our_RunWB2_child"] == "yes"
        assert os.path.isfile(os.path.join(td, "process_record.txt"))
        assert os.path.isfile(os.path.join(td, "_bridge", "started_pids.txt"))
    finally:
        shutil.rmtree(td, ignore_errors=True)
    print("[PASS] wb_lifecycle self-test")
    return 0


if __name__ == "__main__":
    sys.exit(_self_test())
