#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Single authoritative zero-license quality gate for warpage-study."""

from __future__ import annotations

import os
import subprocess
import sys
from typing import Dict, List, Tuple

SCRIPTS_DIR = os.path.dirname(os.path.abspath(__file__))

SELF_TESTS: List[Tuple[str, List[str]]] = [
    ("contract.py", ["--self-test"]),
    ("guard.py", ["--self-test"]),
    ("orchestrator.py", ["--self-test"]),
    ("calibration_fit.py", ["--self-test"]),
    ("rounds.py", ["--self-test"]),
    ("planbuild.py", ["--self-test"]),
    ("phases.py", ["--self-test"]),
    ("refresh.py", ["--self-test"]),
    ("coupling.py", ["--self-test"]),
    ("scaffold.py", ["--self-test"]),
    ("calib_direct.py", ["--self-test"]),
    ("direct_build.py", ["--self-test"]),
    ("watch_run.py", ["--self-test"]),
    ("statement.py", ["--self-test"]),
    ("report.py", ["--self-test"]),
    ("test_warpage_study.py", []),
    ("test_build_and_watch.py", []),
    ("test_offline_e2e.py", []),
    ("test_project_w_fixture.py", []),
    ("test_project_w_behavior.py", []),
]

NO_SELF_TEST: Dict[str, str] = {
    "check_all.py": "Top-level test runner itself.",
    "sync_install.py": "Verified directly during sync.",
}


def run_all_checks(scripts_root: str = SCRIPTS_DIR) -> int:
    c_res = subprocess.run(
        [
            sys.executable,
            "-X",
            "utf8",
            "-W",
            "error::SyntaxWarning",
            "-c",
            f"import compileall, sys; sys.exit(0 if compileall.compile_dir(r'{scripts_root}', quiet=1, force=True) else 1)",
        ],
        capture_output=True,
        text=True,
    )
    if c_res.returncode != 0:
        sys.stderr.write(c_res.stdout + "\n" + c_res.stderr + "\n")
        return 1

    registered = {rel for (rel, _) in SELF_TESTS} | set(NO_SELF_TEST.keys())
    actual = sorted(
        fn for fn in os.listdir(scripts_root) if fn.endswith(".py") and os.path.isfile(os.path.join(scripts_root, fn))
    )
    missing = [fn for fn in actual if fn not in registered]
    if missing:
        print(f"[FAIL] Unregistered scripts in warpage-study: {missing}", file=sys.stderr)
        return 1

    for rel, args in SELF_TESTS:
        res = subprocess.run(
            [sys.executable, "-X", "utf8", os.path.join(scripts_root, rel)] + args,
            capture_output=True,
            text=True,
        )
        if res.returncode != 0:
            sys.stderr.write(f"[FAIL] {rel}:\n{res.stdout}\n{res.stderr}\n")
            return 1
        print(f"  [OK] {rel}")

    print("[ALL GREEN] warpage-study check_all passed.")
    return 0


if __name__ == "__main__":
    sys.exit(run_all_checks(SCRIPTS_DIR))
