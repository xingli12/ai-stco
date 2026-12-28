#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Single zero-license quality gate for sip-to-anf."""

from __future__ import annotations

import os
import subprocess
import sys

SCRIPTS_DIR = os.path.dirname(os.path.abspath(__file__))
SELF_TESTS = [("sip_export.py", ["--self-test"])]
NO_SELF_TEST = {"check_all.py": "Test runner itself.", "sync_install.py": "Sync installer."}


def main() -> int:
    c_res = subprocess.run(
        [
            sys.executable,
            "-X",
            "utf8",
            "-W",
            "error::SyntaxWarning",
            "-c",
            f"import compileall, sys; sys.exit(0 if compileall.compile_dir(r'{SCRIPTS_DIR}', quiet=1, force=True) else 1)",
        ],
        capture_output=True,
        text=True,
    )
    if c_res.returncode != 0:
        sys.stderr.write(c_res.stdout + "\n" + c_res.stderr + "\n")
        return 1

    registered = {rel for (rel, _) in SELF_TESTS} | set(NO_SELF_TEST.keys())
    actual = sorted(fn for fn in os.listdir(SCRIPTS_DIR) if fn.endswith(".py"))
    missing = [fn for fn in actual if fn not in registered]
    if missing:
        print(f"[FAIL] Unregistered scripts in sip-to-anf: {missing}", file=sys.stderr)
        return 1

    for rel, args in SELF_TESTS:
        r = subprocess.run([sys.executable, "-X", "utf8", os.path.join(SCRIPTS_DIR, rel)] + args, capture_output=True, text=True)
        if r.returncode != 0:
            sys.stderr.write(r.stdout + "\n" + r.stderr + "\n")
            return 1
        print(f"  [OK] {rel}")

    print("[ALL GREEN] sip-to-anf check_all passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
