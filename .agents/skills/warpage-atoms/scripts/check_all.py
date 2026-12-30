#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Single Authoritative Zero-License Quality Gate for warpage-atoms:
1. Syntax & SyntaxWarning compileall gate across scripts/
2. Fail-closed discovery assertion: every *.py under scripts/ MUST be registered in SELF_TESTS or NO_SELF_TEST
3. Sequential execution of all SELF_TESTS
4. Offline end-to-end cases_build -> warpage_pipeline --mock verification
"""

from __future__ import annotations

import compileall
import json
import os
import shutil
import subprocess
import sys
import tempfile
from typing import Dict, List, Tuple

SCRIPTS_DIR = os.path.dirname(os.path.abspath(__file__))
SKILL_DIR = os.path.abspath(os.path.join(SCRIPTS_DIR, ".."))

# Single source of truth for module self-tests (relative path under scripts/ -> CLI args)
SELF_TESTS: List[Tuple[str, List[str]]] = [
    ("metrics_atoms.py", ["--self-test"]),
    ("fit_surface.py", ["--self-test"]),
    ("slot_bundler.py", ["--self-test"]),
    ("viewer_3d.py", ["--self-test"]),
    ("cases_build.py", ["--self-test"]),
    ("wb_lifecycle.py", ["--self-test"]),
    ("wb_atoms.py", ["--self-test"]),
    ("ws_inject.py", ["--self-test"]),
    ("gen_registry.py", ["--self-test"]),
    ("atom_runner.py", ["--self-test"]),
    ("warpage_pipeline.py", ["--self-test"]),
    ("test_metrics_and_bundler.py", []),
    ("test_pipeline_offline.py", []),
    ("test_viewer_3d.py", []),
    ("test_gates.py", []),
]

# Explicit exemption registry with mandatory reason (e.g., IronPython snippet modules validated by slot_bundler AST check)
NO_SELF_TEST: Dict[str, str] = {
    "check_all.py": "Top-level test runner itself.",
    "sync_install.py": "Tested directly by test_gates.py.",
    "verify_real_ansys.py": "Live Ansys 2020 R2 hardware-in-the-loop verification runner (requires Workbench license).",
    "atoms/__init__.py": "Package marker.",
    "atoms/mech/__init__.py": "Package marker.",
    "atoms/mech/common.py": "IronPython 2.7 Mechanical snippet; AST-validated in slot_bundler.py.",
    "atoms/mech/atomic_ops.py": "Fine-grained IronPython 2.7 atomic op snippets; AST-validated in slot_bundler.py.",
    "atoms/mech/import_trace.py": "IronPython 2.7 Mechanical snippet; AST-validated in slot_bundler.py.",
    "atoms/mech/mesh.py": "IronPython 2.7 Mechanical snippet; AST-validated in slot_bundler.py.",
    "atoms/mech/settings.py": "IronPython 2.7 Mechanical snippet; AST-validated in slot_bundler.py.",
    "atoms/mech/solve.py": "IronPython 2.7 Mechanical snippet; AST-validated in slot_bundler.py.",
    "atoms/mech/results.py": "IronPython 2.7 Mechanical snippet; AST-validated in slot_bundler.py.",
}


def list_all_python_files(scripts_root: str) -> List[str]:
    found: List[str] = []
    for root, dirs, files in os.walk(scripts_root):
        dirs[:] = [d for d in dirs if d != "__pycache__"]
        for fn in files:
            if fn.endswith(".py"):
                rel = os.path.relpath(os.path.join(root, fn), scripts_root).replace("\\", "/")
                found.append(rel)
    return sorted(found)


def check_discovery_coverage(scripts_root: str) -> List[str]:
    """Return any *.py files under scripts_root missing from both SELF_TESTS and NO_SELF_TEST."""
    registered = {rel.replace("\\", "/") for (rel, _) in SELF_TESTS} | set(NO_SELF_TEST.keys())
    actual = list_all_python_files(scripts_root)
    return [rel for rel in actual if rel not in registered]


def run_compile_gate(scripts_root: str) -> bool:
    cmd = [
        sys.executable,
        "-X",
        "utf8",
        "-W",
        "error::SyntaxWarning",
        "-c",
        (
            "import compileall, sys; "
            f"ok = compileall.compile_dir(r'{scripts_root}', quiet=1, force=True); "
            "sys.exit(0 if ok else 1)"
        ),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        sys.stderr.write(res.stdout + "\n" + res.stderr + "\n")
        return False
    return True


def run_offline_e2e(scripts_root: str) -> bool:
    td = tempfile.mkdtemp(prefix="warpage_atoms_e2e_")
    try:
        cases_spec = {
            "tref_c": 175.0,
            "use_sample_materials": True,
            "body_map": {"Substrate": "SUB_CORE_A", "Die": "SI_DIE", "EMC": "EMC_A01"},
            "cases": [
                {"case_id": "e2e_T25", "temp_c": 25.0, "measure_surface": "bottom"},
                {
                    "case_id": "e2e_T250_reuse",
                    "temp_c": 250.0,
                    "measure_surface": "bottom",
                    "slots": ["import_trace", "settings", "solve", "results"],
                },
            ],
        }
        cases_path = os.path.join(td, "cases.json")
        plans_dir = os.path.join(td, "_plans")
        with open(cases_path, "w", encoding="utf-8") as f:
            json.dump(cases_spec, f, ensure_ascii=False, indent=2)

        r1 = subprocess.run(
            [sys.executable, "-X", "utf8", os.path.join(scripts_root, "cases_build.py"), "--cases", cases_path, "--out-dir", plans_dir],
            capture_output=True,
            text=True,
        )
        if r1.returncode != 0:
            sys.stderr.write(f"[FAIL] offline e2e cases_build:\n{r1.stdout}\n{r1.stderr}\n")
            return False

        for cid in ("e2e_T25", "e2e_T250_reuse"):
            p_file = os.path.join(plans_dir, f"plan_{cid}.json")
            out_dir = os.path.join(td, "runs", cid)
            r2 = subprocess.run(
                [sys.executable, "-X", "utf8", os.path.join(scripts_root, "warpage_pipeline.py"), "--atoms-plan", p_file, "--out-dir", out_dir, "--mock"],
                capture_output=True,
                text=True,
            )
            if r2.returncode != 0:
                sys.stderr.write(f"[FAIL] offline e2e pipeline ({cid}):\n{r2.stdout}\n{r2.stderr}\n")
                return False
            with open(os.path.join(out_dir, "result.json"), "r", encoding="utf-8") as rf:
                res_obj = json.load(rf)
            if res_obj.get("status") != "PASS":
                sys.stderr.write(f"[FAIL] offline e2e non-PASS status for {cid}: {res_obj}\n")
                return False
        return True
    finally:
        shutil.rmtree(td, ignore_errors=True)


def run_all_checks(scripts_root: str = SCRIPTS_DIR, inner_Gate: bool = False) -> int:
    print(f"[1/4] Compile gate on {scripts_root} ...")
    if not run_compile_gate(scripts_root):
        print("[FAIL] Compile gate failed.", file=sys.stderr)
        return 1

    print("[2/4] Discovery coverage assertion ...")
    unregistered = check_discovery_coverage(scripts_root)
    if unregistered:
        print(
            f"[FAIL] Unregistered Python files found (must be in SELF_TESTS or NO_SELF_TEST): {unregistered}",
            file=sys.stderr,
        )
        return 1

    print("[3/4] Running registered SELF_TESTS ...")
    is_inner = inner_Gate or (os.environ.get("WARPAGE_CHECK_ALL_INNER") == "1")
    child_env = dict(os.environ)
    child_env["WARPAGE_CHECK_ALL_INNER"] = "1"

    for rel_script, cli_args in SELF_TESTS:
        if is_inner and rel_script == "test_gates.py":
            continue
        script_abs = os.path.join(scripts_root, rel_script)
        if not os.path.isfile(script_abs):
            print(f"[FAIL] Registered self-test file missing: {script_abs}", file=sys.stderr)
            return 1
        res = subprocess.run(
            [sys.executable, "-X", "utf8", script_abs] + list(cli_args),
            capture_output=True,
            text=True,
            env=child_env,
        )
        if res.returncode != 0:
            print(f"[FAIL] Self-test failed: {rel_script}\n{res.stdout}\n{res.stderr}", file=sys.stderr)
            return 1
        print(f"  [OK] {rel_script}")

    print("[4/4] Running offline end-to-end mock workflow ...")
    if not run_offline_e2e(scripts_root):
        return 1

    print("[ALL GREEN] warpage-atoms check_all passed.")
    return 0


if __name__ == "__main__":
    sys.exit(run_all_checks(SCRIPTS_DIR))
