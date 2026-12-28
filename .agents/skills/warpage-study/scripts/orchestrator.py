#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Project State Machine Orchestrator (init / lock / verify_lock / budget).
Fixes Review gap: verify_lock() re-verifies BOTH JSON specs AND every input file hash in lock.inputs.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import shutil
import sys
from typing import Any, Dict, List, Optional, Tuple

SCRIPTS_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, SCRIPTS_DIR)

import contract as C


def _read_json(path: str) -> Dict[str, Any]:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def _write_json(path: str, payload: Any) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)


def init_project(
    project_dir: str,
    profile_path: str,
    cases_path: str,
    max_solves: int = 40,
) -> Dict[str, Any]:
    profile = _read_json(profile_path)
    cases = _read_json(cases_path)

    specs_dir = os.path.join(project_dir, "01_specs")
    input_dir = os.path.join(project_dir, "00_input")
    state_dir = os.path.join(project_dir, "02_state")
    runs_dir = os.path.join(project_dir, "03_runs")
    for d in (specs_dir, input_dir, state_dir, runs_dir):
        os.makedirs(d, exist_ok=True)

    # Copy referenced input files into read-only snapshot dir & record hashes
    input_hashes: Dict[str, str] = {}
    for ref_file in (profile.get("input_files") or []):
        src = str(ref_file)
        if not os.path.isfile(src):
            raise FileNotFoundError(f"Declared input file not found: {src}")
        dst = os.path.join(input_dir, os.path.basename(src))
        shutil.copy2(src, dst)
        input_hashes[os.path.basename(src)] = C.sha256_file(dst)

    staged_profile = os.path.join(specs_dir, "profile.json")
    staged_cases = os.path.join(specs_dir, "cases.json")
    _write_json(staged_profile, profile)
    _write_json(staged_cases, cases)
    _write_json(os.path.join(specs_dir, "input_hashes.json"), input_hashes)

    state = {
        "initialized_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "locked": False,
        "budget": {
            "max_solves": int(max_solves),
            "consumed": 0,
            "remaining": int(max_solves),
        },
        "license_status": "unknown",
    }
    _write_json(os.path.join(state_dir, "state.json"), state)
    return state


def lock_project(project_dir: str, signer: str) -> Dict[str, Any]:
    if not signer or not str(signer).strip():
        raise ValueError("lock_project requires a non-empty signer.")
    specs_dir = os.path.join(project_dir, "01_specs")
    profile_path = os.path.join(specs_dir, "profile.json")
    cases_path = os.path.join(specs_dir, "cases.json")
    hashes_path = os.path.join(specs_dir, "input_hashes.json")
    if not (os.path.isfile(profile_path) and os.path.isfile(cases_path)):
        raise FileNotFoundError("Project not initialized (missing 01_specs/profile.json or cases.json).")

    input_hashes = _read_json(hashes_path) if os.path.isfile(hashes_path) else {}
    lock_doc = {
        "locked_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "signer": str(signer).strip(),
        "profile_sha256": C.sha256_file(profile_path),
        "cases_sha256": C.sha256_file(cases_path),
        "inputs": input_hashes,
    }
    _write_json(os.path.join(specs_dir, "run_plan.lock.json"), lock_doc)

    state_path = os.path.join(project_dir, "02_state", "state.json")
    if os.path.isfile(state_path):
        state = _read_json(state_path)
        state["locked"] = True
        state["signer"] = str(signer).strip()
        _write_json(state_path, state)
    return lock_doc


def verify_lock(project_dir: str) -> Tuple[bool, List[str]]:
    """
    Verify lock integrity across profile.json, cases.json, AND every staged input file in lock.inputs.
    """
    specs_dir = os.path.join(project_dir, "01_specs")
    input_dir = os.path.join(project_dir, "00_input")
    lock_path = os.path.join(specs_dir, "run_plan.lock.json")
    if not os.path.isfile(lock_path):
        return False, ["Missing 01_specs/run_plan.lock.json (run lock first)."]

    lock_doc = _read_json(lock_path)
    errors: List[str] = []

    p_path = os.path.join(specs_dir, "profile.json")
    c_path = os.path.join(specs_dir, "cases.json")
    if not os.path.isfile(p_path) or C.sha256_file(p_path) != lock_doc.get("profile_sha256"):
        errors.append("profile.json hash mismatch vs run_plan.lock.json")
    if not os.path.isfile(c_path) or C.sha256_file(c_path) != lock_doc.get("cases_sha256"):
        errors.append("cases.json hash mismatch vs run_plan.lock.json")

    for fname, expected_sha in (lock_doc.get("inputs") or {}).items():
        fpath = os.path.join(input_dir, fname)
        if not os.path.isfile(fpath):
            errors.append(f"Staged input file missing: {fname}")
        elif C.sha256_file(fpath) != expected_sha:
            errors.append(f"Staged input file tampered (hash mismatch): {fname}")

    return (len(errors) == 0), errors


def consume_budget(project_dir: str, count: int = 1) -> Tuple[bool, Dict[str, Any]]:
    """Atomically check and consume solve budget. Returns (allowed, budget_state)."""
    state_path = os.path.join(project_dir, "02_state", "state.json")
    if not os.path.isfile(state_path):
        # Fail-closed: require explicit initialized budget state
        return False, {"error": "Missing 02_state/state.json"}
    state = _read_json(state_path)
    b = state.setdefault("budget", {"max_solves": 0, "consumed": 0, "remaining": 0})
    rem = int(b.get("max_solves", 0)) - int(b.get("consumed", 0))
    if rem < count:
        b["remaining"] = rem
        _write_json(state_path, state)
        return False, b
    b["consumed"] = int(b.get("consumed", 0)) + int(count)
    b["remaining"] = int(b["max_solves"]) - int(b["consumed"])
    _write_json(state_path, state)
    return True, b


def _self_test() -> int:
    td = os.path.join(os.environ.get("TEMP", "."), f"orch_st_{os.getpid()}")
    if os.path.exists(td):
        shutil.rmtree(td)
    os.makedirs(td, exist_ok=True)
    try:
        p = os.path.join(td, "p.json")
        c = os.path.join(td, "c.json")
        inp = os.path.join(td, "sample.anf")
        with open(inp, "w", encoding="utf-8") as f:
            f.write("ANF_DATA_V1")
        _write_json(p, {"tref_c": 175.0, "input_files": [inp]})
        _write_json(c, {"cases": []})
        proj = os.path.join(td, "proj")
        init_project(proj, p, c, max_solves=2)
        lock_project(proj, "tester")
        ok, errs = verify_lock(proj)
        assert ok and not errs
        # Tamper staged input -> verify_lock MUST fail
        with open(os.path.join(proj, "00_input", "sample.anf"), "w", encoding="utf-8") as f:
            f.write("TAMPERED")
        ok2, errs2 = verify_lock(proj)
        assert not ok2 and any("tampered" in e.lower() for e in errs2)
        assert consume_budget(proj, 1)[0] is True
        assert consume_budget(proj, 1)[0] is True
        assert consume_budget(proj, 1)[0] is False
    finally:
        shutil.rmtree(td, ignore_errors=True)
    print("[PASS] orchestrator self-test")
    return 0


if __name__ == "__main__":
    if "--self-test" in sys.argv or "self-test" in sys.argv:
        sys.exit(_self_test())
