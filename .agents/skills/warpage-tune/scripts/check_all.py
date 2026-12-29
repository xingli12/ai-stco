#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Single authoritative zero-license quality gate for warpage-tune."""

from __future__ import annotations

import os
import subprocess
import sys
from typing import Dict, List, Tuple

SCRIPTS_DIR = os.path.dirname(os.path.abspath(__file__))

SELF_TESTS: List[Tuple[str, List[str]]] = [
    ("interrupt_ledger.py", ["--self-test"]),
    ("mock_bridge.py", ["--self-test"]),
    ("session.py", ["--self-test"]),
    ("ai_assist.py", ["--self-test"]),
    ("warpage_tune.py", ["--self-test"]),
    ("test_warpage_tune.py", []),
]

NO_SELF_TEST: Dict[str, str] = {
    "check_all.py": "Top-level test runner itself.",
    "sync_install.py": "Sync installer verified directly on run.",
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
        print(f"[FAIL] Unregistered scripts in warpage-tune: {missing}", file=sys.stderr)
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

    print("[ALL GREEN] warpage-tune check_all passed.")
    return 0


if __name__ == "__main__":
    sys.exit(run_all_checks(SCRIPTS_DIR))
