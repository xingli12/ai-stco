#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Test-before-sync installer for warpage-study."""

from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import sys
from typing import Dict

SCRIPTS_DIR = os.path.dirname(os.path.abspath(__file__))
SRC_SKILL = os.path.abspath(os.path.join(SCRIPTS_DIR, ".."))
REPO_ROOT = os.path.abspath(os.path.join(SRC_SKILL, "..", ".."))
DST_SKILL = os.path.join(REPO_ROOT, ".agents", "skills", "warpage-study")


def _md5_manifest(root: str) -> Dict[str, str]:
    out: Dict[str, str] = {}
    for cur, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d != "__pycache__"]
        for fn in files:
            if fn.endswith(".pyc") or fn == ".repo_root":
                continue
            ap = os.path.join(cur, fn)
            rel = os.path.relpath(ap, root).replace("\\", "/")
            h = hashlib.md5()
            with open(ap, "rb") as f:
                h.update(f.read())
            out[rel] = h.hexdigest()
    return out


def _run_check(skill_dir: str) -> int:
    env = dict(os.environ)
    env["AI_STCO_REPO_ROOT"] = REPO_ROOT
    return subprocess.run(
        [sys.executable, "-X", "utf8", os.path.join(skill_dir, "scripts", "check_all.py")],
        env=env,
    ).returncode


def main() -> int:
    if _run_check(SRC_SKILL) != 0:
        return 1
    src_m = _md5_manifest(SRC_SKILL)
    if os.path.exists(DST_SKILL):
        shutil.rmtree(DST_SKILL)
    os.makedirs(os.path.dirname(DST_SKILL), exist_ok=True)
    shutil.copytree(SRC_SKILL, DST_SKILL, ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".repo_root"))
    with open(os.path.join(DST_SKILL, ".repo_root"), "w", encoding="utf-8") as mf:
        mf.write(REPO_ROOT + "\n")
    if src_m != _md5_manifest(DST_SKILL):
        print("[FAIL] MD5 mismatch after copy.", file=sys.stderr)
        return 3
    if _run_check(DST_SKILL) != 0:
        return 1
    print(f"[SYNC OK] {len(src_m)} files synced & verified -> {DST_SKILL}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
