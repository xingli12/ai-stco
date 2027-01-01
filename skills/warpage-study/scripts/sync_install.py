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
    os.makedirs(os.path.dirname(DST_SKILL), exist_ok=True)
    stage_dir = f"{DST_SKILL}.staging.{os.getpid()}"
    bak_dir = f"{DST_SKILL}.bak.{os.getpid()}"
    for _p in (stage_dir, bak_dir):
        if os.path.exists(_p):
            shutil.rmtree(_p, ignore_errors=True)
    try:
        shutil.copytree(SRC_SKILL, stage_dir, ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".repo_root"))
        with open(os.path.join(stage_dir, ".repo_root"), "w", encoding="utf-8") as mf:
            mf.write(REPO_ROOT + "\n")
        if src_m != _md5_manifest(stage_dir):
            shutil.rmtree(stage_dir, ignore_errors=True)
            print("[FAIL] MD5 mismatch in staging directory.", file=sys.stderr)
            return 3
    except Exception as exc:
        shutil.rmtree(stage_dir, ignore_errors=True)
        print(f"[FAIL] Staging copy failed (existing install untouched): {exc}", file=sys.stderr)
        return 3
    had_existing = os.path.exists(DST_SKILL)
    moved_old_to_bak = False
    placed_new = False
    rollback_failed = False
    try:
        if had_existing:
            os.replace(DST_SKILL, bak_dir)
            moved_old_to_bak = True
        os.replace(stage_dir, DST_SKILL)
        placed_new = True
        if _run_check(DST_SKILL) != 0:
            raise RuntimeError("target check_all failed")
    except Exception as exc:
        print(f"[FAIL] Swap/verify failed, rolling back: {exc}", file=sys.stderr)
        if placed_new and os.path.exists(DST_SKILL):
            shutil.rmtree(DST_SKILL, ignore_errors=True)
        if os.path.exists(stage_dir):
            shutil.rmtree(stage_dir, ignore_errors=True)
        if moved_old_to_bak and os.path.exists(bak_dir):
            try:
                os.replace(bak_dir, DST_SKILL)
            except Exception as rb_exc:
                rollback_failed = True
                print(f"[CRITICAL] Rollback failed! Backup preserved at: {bak_dir} ({rb_exc})", file=sys.stderr)
        return 1
    finally:
        if not rollback_failed and os.path.exists(bak_dir):
            shutil.rmtree(bak_dir, ignore_errors=True)
    print(f"[SYNC OK] {len(src_m)} files synced & verified -> {DST_SKILL}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
