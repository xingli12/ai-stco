#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Project Inbox Scanner & Scaffold Helper (scaffold.py).
Scans a read-only input folder for .anf, .scdoc, and leg naming candidates
to help initialize 01_specs/profile.json and cases.json.
"""

from __future__ import annotations

import os
import re
import sys
from typing import Any, Dict, List

_LEG_RE = re.compile(r"(leg\d+)", re.IGNORECASE)


def scan_inbox(inbox_dir: str) -> Dict[str, Any]:
    root = os.path.abspath(inbox_dir)
    anf_files: List[str] = []
    scdoc_files: List[str] = []
    leg_candidates: Dict[str, Dict[str, str]] = {}

    if os.path.isdir(root):
        for dirpath, _, filenames in os.walk(root):
            for fn in sorted(filenames):
                full = os.path.join(dirpath, fn)
                low = fn.lower()
                m = _LEG_RE.search(fn)
                leg_key = m.group(1).lower() if m else None
                if low.endswith(".anf"):
                    anf_files.append(full)
                    if leg_key:
                        leg_candidates.setdefault(leg_key, {})["anf_path"] = full
                elif low.endswith(".scdoc"):
                    scdoc_files.append(full)
                    if leg_key:
                        leg_candidates.setdefault(leg_key, {})["scdoc_path"] = full

    return {
        "inbox_dir": root,
        "anf_files": anf_files,
        "scdoc_files": scdoc_files,
        "leg_candidates": leg_candidates,
    }


def _self_test() -> int:
    import shutil
    import tempfile

    td = tempfile.mkdtemp(prefix="scaffold_st_")
    try:
        for fn in ("leg20_trace.anf", "leg20_pkg.scdoc", "leg25_trace.anf"):
            with open(os.path.join(td, fn), "w", encoding="utf-8") as f:
                f.write("MOCK")
        res = scan_inbox(td)
        assert len(res["anf_files"]) == 2
        assert len(res["scdoc_files"]) == 1
        assert "leg20" in res["leg_candidates"] and "leg25" in res["leg_candidates"]
    finally:
        shutil.rmtree(td, ignore_errors=True)
    print("[PASS] scaffold self-test")
    return 0


if __name__ == "__main__":
    if "--self-test" in sys.argv:
        sys.exit(_self_test())
