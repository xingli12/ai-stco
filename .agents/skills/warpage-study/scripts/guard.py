#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Read-Only Double-Open Process Guard (guard.py).
Inspects running Workbench processes via PowerShell Get-CimInstance Win32_Process
without EVER killing, suspending, or modifying any process.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from typing import Any, Dict, List, Optional


def check_double_open(
    project_dir: str,
    wbpj_path: Optional[str] = None,
    process_list_override: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """
    Returns {'status': 'OK' | 'WARN' | 'BLOCK', 'matches': [...], 'exit_code': 0 | 0 | 6}.
    """
    if process_list_override is not None:
        procs = process_list_override
    else:
        ps_cmd = (
            "Get-CimInstance Win32_Process | "
            "Where-Object { $_.Name -match 'RunWB2|AnsysFW' } | "
            "Select-Object ProcessId, Name, CommandLine | ConvertTo-Json -Compress"
        )
        try:
            r = subprocess.run(
                ["powershell", "-NoProfile", "-Command", ps_cmd],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=15,
            )
            if r.returncode != 0:
                return {
                    "status": "WARN",
                    "exit_code": 0,
                    "matches": [],
                    "reason": f"process probe failed rc={r.returncode}: {(r.stderr or '').strip()[:200]}",
                }
            txt = (r.stdout or "").strip()
            if not txt:
                procs = []
            else:
                parsed = json.loads(txt)
                procs = parsed if isinstance(parsed, list) else [parsed]
        except Exception as ex:
            return {"status": "WARN", "exit_code": 0, "matches": [], "reason": f"process probe unavailable: {ex}"}

    if not procs:
        return {"status": "OK", "exit_code": 0, "matches": []}

    needles = []
    if wbpj_path:
        needles.append(os.path.basename(wbpj_path).lower())
        needles.append(os.path.normpath(wbpj_path).lower())
    if project_dir:
        needles.append(os.path.normpath(project_dir).lower())

    blocked_matches = []
    unknown_cmd_matches = []
    for p in procs:
        cmd = str(p.get("CommandLine") or "").strip()
        if not cmd:
            unknown_cmd_matches.append(p)
            continue
        low_cmd = os.path.normpath(cmd).lower()
        if any(n and n in low_cmd for n in needles):
            blocked_matches.append({"pid": p.get("ProcessId"), "name": p.get("Name"), "command_line": cmd})

    if blocked_matches:
        return {
            "status": "BLOCK",
            "exit_code": 6,
            "matches": blocked_matches,
            "reason": "Same project is already open in another Workbench process (refusing double-open).",
        }
    if unknown_cmd_matches:
        return {
            "status": "WARN",
            "exit_code": 0,
            "matches": unknown_cmd_matches,
            "reason": "Workbench process detected but command line unreadable; proceeding with warning.",
        }
    return {"status": "OK", "exit_code": 0, "matches": []}


def _self_test() -> int:
    ok_res = check_double_open("F:/proj", "F:/proj/demo.wbpj", process_list_override=[])
    assert ok_res["status"] == "OK" and ok_res["exit_code"] == 0
    blk_res = check_double_open(
        "F:/proj",
        "F:/proj/demo.wbpj",
        process_list_override=[{"ProcessId": 123, "Name": "RunWB2.exe", "CommandLine": "RunWB2.exe -F F:\\proj\\demo.wbpj"}],
    )
    assert blk_res["status"] == "BLOCK" and blk_res["exit_code"] == 6
    print("[PASS] guard self-test")
    return 0


if __name__ == "__main__":
    if "--self-test" in sys.argv or "self-test" in sys.argv:
        sys.exit(_self_test())
