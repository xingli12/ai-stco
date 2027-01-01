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


def _port_lock_dir() -> str:
    import tempfile
    d = os.path.join(tempfile.gettempdir(), "ansys_bridge_port_locks")
    os.makedirs(d, exist_ok=True)
    return d


def _try_claim_port_lock(port: int, ttl_sec: float = 120.0) -> bool:
    """Atomically claim a per-port lockfile (O_CREAT|O_EXCL) to prevent concurrent --port auto races (#20)."""
    lock_path = os.path.join(_port_lock_dir(), f"port_{int(port)}.lock")
    if os.path.isfile(lock_path):
        try:
            age = time.time() - os.path.getmtime(lock_path)
            if age > ttl_sec:
                os.remove(lock_path)
        except OSError:
            pass
    try:
        fd = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        try:
            os.write(fd, f"{os.getpid()} {time.time():.3f}\n".encode("ascii"))
        finally:
            os.close(fd)
        return True
    except OSError:
        return False


def release_port_lock(port: int) -> None:
    lock_path = os.path.join(_port_lock_dir(), f"port_{int(port)}.lock")
    try:
        if os.path.isfile(lock_path):
            os.remove(lock_path)
    except OSError:
        pass


def find_free_bridge_port(
    start_port: int = 18080,
    max_scan: int = 120,
    host: str = "127.0.0.1",
    claim_lock: bool = True,
) -> int:
    """Scan sequentially from start_port and return the first bindable, non-listening, unlocked TCP port."""
    for p in range(int(start_port), int(start_port) + int(max_scan)):
        if is_port_free(p, host=host):
            if not claim_lock or _try_claim_port_lock(p):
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


def _is_pid_alive(pid: int) -> bool:
    """Best-effort cross-platform liveness probe (read-only)."""
    if int(pid) <= 0:
        return False
    if os.name == "nt":
        import re
        try:
            res = subprocess.run(
                ["tasklist", "/FI", f"PID eq {int(pid)}", "/NH"],
                capture_output=True,
                text=True,
                timeout=10,
            )
            return bool(re.search(rf"\b{int(pid)}\b", res.stdout or ""))
        except Exception:
            return False
    try:
        os.kill(int(pid), 0)
        return True
    except OSError:
        return False


def graceful_close_wb(
    client: Optional[Any],
    proc_record: Optional[Dict[str, Any]] = None,
    save_before_close: bool = True,
    wbpj_path: Optional[str] = None,
    kill_own_tree: bool = True,
    allow_force_kill_on_save_error: bool = False,
    wait_timeout_sec: float = 3.0,
    poll_interval_sec: float = 0.5,
    pid_alive_fn: Optional[Any] = None,
    force_kill_fn: Optional[Any] = None,
) -> Dict[str, Any]:
    """
    Graceful shutdown protocol:
    1. Save & shutdown via bridge (never force-kill an unsaved dirty project!)
    2. Briefly poll own RunWB2_pid (default 3s, since bridge tool_shutdown stops TCP/HUD
       without terminating RunWB2.exe itself—longer waits just idle-hang every run)
    3. Force-terminate own PID tree ONLY if still alive, allowed, and not blocked by save error.
    """
    shutdown_sent = False
    shutdown_error: Optional[str] = None
    if client is not None and hasattr(client, "shutdown"):
        try:
            sd_res = client.shutdown(save_before_close=save_before_close, wbpj_path=wbpj_path)
            if save_before_close and not (isinstance(sd_res, dict) and sd_res.get("saved_before_close") is True):
                shutdown_sent = False
                shutdown_error = "BRIDGE_SAVE_BEFORE_CLOSE_FAILED_OR_UNCONFIRMED"
            else:
                shutdown_sent = True
        except Exception as exc:
            shutdown_sent = False
            shutdown_error = str(exc)

    own_pid = int((proc_record or {}).get("RunWB2_pid", 0))
    alive_check = pid_alive_fn if pid_alive_fn is not None else _is_pid_alive
    exited_gracefully = False
    force_killed = False
    kill_blocked_reason: Optional[str] = None
    kill_returncode: Optional[int] = None
    killed_pid: Optional[int] = None

    if own_pid > 0 and own_pid != os.getpid():
        if shutdown_sent:
            deadline = time.time() + max(0.0, float(wait_timeout_sec))
            while True:
                if not alive_check(own_pid):
                    exited_gracefully = True
                    break
                if time.time() >= deadline:
                    break
                time.sleep(max(0.01, float(poll_interval_sec)))
        else:
            exited_gracefully = not alive_check(own_pid)

        if not exited_gracefully and kill_own_tree:
            if save_before_close and not shutdown_sent and not allow_force_kill_on_save_error:
                kill_blocked_reason = "SAVE_OR_SHUTDOWN_FAILED_KEEP_PROCESS"
            elif force_kill_fn is not None:
                res_k = force_kill_fn(own_pid)
                if res_k is False:
                    force_killed = False
                    kill_returncode = 1
                else:
                    force_killed = True
                    kill_returncode = 0
                    killed_pid = own_pid
            else:
                try:
                    proc = subprocess.run(
                        ["taskkill", "/PID", str(own_pid), "/T", "/F"],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        timeout=20,
                    )
                    kill_returncode = int(proc.returncode)
                    if proc.returncode == 0:
                        force_killed = True
                        killed_pid = own_pid
                except Exception as exc:
                    kill_returncode = -1
                    shutdown_error = shutdown_error or str(exc)

    if proc_record and proc_record.get("port"):
        try:
            release_port_lock(int(proc_record["port"]))
        except Exception:
            pass

    return {
        "shutdown_sent": shutdown_sent,
        "shutdown_error": shutdown_error,
        "exited_gracefully": exited_gracefully,
        "force_killed": force_killed,
        "kill_blocked_reason": kill_blocked_reason,
        "kill_returncode": kill_returncode,
        "terminated_own_pid": killed_pid,
    }


def _self_test() -> int:
    import shutil
    import tempfile

    p1 = find_free_bridge_port(start_port=18120, claim_lock=True)
    p2 = find_free_bridge_port(start_port=18120, claim_lock=True)
    assert p1 >= 18120 and p2 != p1, f"Concurrent port claim must return distinct ports: {p1} vs {p2}"
    release_port_lock(p1)
    release_port_lock(p2)
    # Verify subtree logic with synthetic ppid map
    pmap = {200: 100, 300: 200, 999: 1}
    assert is_pid_in_subtree(300, 100, ppid_map=pmap) is True
    assert is_pid_in_subtree(999, 100, ppid_map=pmap) is False

    # Verify graceful_close_wb branches:
    # (a) shutdown_sent=True and PID exits -> NO force kill
    class _OkClient:
        def shutdown(self, **kw: Any) -> Dict[str, Any]:
            return {"shutdown_initiated": True, "saved_before_close": True}

    kills_a: List[int] = []
    r_a = graceful_close_wb(
        _OkClient(),
        proc_record={"RunWB2_pid": 999991},
        wait_timeout_sec=0.2,
        poll_interval_sec=0.05,
        pid_alive_fn=lambda pid: False,
        force_kill_fn=lambda pid: kills_a.append(pid),
    )
    assert r_a["shutdown_sent"] is True and r_a["exited_gracefully"] is True
    assert r_a["force_killed"] is False and kills_a == []

    # (b) shutdown/save fails & PID stays alive with save_before_close=True -> MUST NOT force-kill unsaved project!
    class _FailClient:
        def shutdown(self, **kw: Any) -> None:
            raise RuntimeError("boom")

    kills_b: List[int] = []
    r_b = graceful_close_wb(
        _FailClient(),
        proc_record={"RunWB2_pid": 999992},
        save_before_close=True,
        wait_timeout_sec=0.1,
        poll_interval_sec=0.05,
        pid_alive_fn=lambda pid: True,
        force_kill_fn=lambda pid: kills_b.append(pid),
    )
    assert r_b["shutdown_sent"] is False and r_b["exited_gracefully"] is False
    assert r_b["force_killed"] is False and kills_b == []
    assert r_b["kill_blocked_reason"] == "SAVE_OR_SHUTDOWN_FAILED_KEEP_PROCESS"

    # (c) explicit allow_force_kill_on_save_error=True -> force kill own PID
    kills_c: List[int] = []
    r_c = graceful_close_wb(
        _FailClient(),
        proc_record={"RunWB2_pid": 999993},
        save_before_close=True,
        allow_force_kill_on_save_error=True,
        wait_timeout_sec=0.1,
        poll_interval_sec=0.05,
        pid_alive_fn=lambda pid: True,
        force_kill_fn=lambda pid: kills_c.append(pid),
    )
    assert r_c["shutdown_sent"] is False and r_c["force_killed"] is True and kills_c == [999993]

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
