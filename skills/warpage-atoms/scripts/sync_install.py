#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Deterministic Test-Before-Sync Installer for warpage-atoms:
1. Run check_all.py on source skill directory (abort immediately without touching target on failure)
2. Clean & copy source files to target directory (default: <repo>/.agents/skills/warpage-atoms)
3. Verify byte-for-byte MD5 parity on every copied file + write .repo_root pointer
4. Re-run check_all.py inside the installed target directory
"""

from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import subprocess
import sys
from typing import Dict

SCRIPTS_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_SRC_SKILL = os.path.abspath(os.path.join(SCRIPTS_DIR, ".."))
REPO_ROOT = os.path.abspath(os.path.join(DEFAULT_SRC_SKILL, "..", ".."))
DEFAULT_DST_SKILL = os.path.join(REPO_ROOT, ".agents", "skills", "warpage-atoms")


def _file_md5(path: str) -> str:
    h = hashlib.md5()
    with open(path, "rb") as f:
        while True:
            chunk = f.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def _collect_relative_files(root_dir: str) -> Dict[str, str]:
    manifest: Dict[str, str] = {}
    for cur_root, dirs, files in os.walk(root_dir):
        dirs[:] = [d for d in dirs if d != "__pycache__"]
        for fn in files:
            if fn.endswith(".pyc") or fn == ".repo_root":
                continue
            abs_p = os.path.join(cur_root, fn)
            rel_p = os.path.relpath(abs_p, root_dir).replace("\\", "/")
            manifest[rel_p] = _file_md5(abs_p)
    return manifest


def _run_check_all_in(skill_dir: str) -> int:
    check_script = os.path.join(skill_dir, "scripts", "check_all.py")
    if not os.path.isfile(check_script):
        print(f"[FAIL] check_all.py not found at {check_script}", file=sys.stderr)
        return 1
    env = dict(os.environ)
    env["WARPAGE_CHECK_ALL_INNER"] = "1"
    env["AI_STCO_REPO_ROOT"] = REPO_ROOT
    res = subprocess.run([sys.executable, "-X", "utf8", check_script], capture_output=True, text=True, env=env)
    if res.returncode != 0:
        sys.stderr.write(f"[FAIL] check_all failed in {skill_dir}:\n{res.stdout}\n{res.stderr}\n")
        return res.returncode
    return 0


def sync_skill_directory(src_skill_dir: str, dst_skill_dir: str, run_target_check: bool = True) -> int:
    src_abs = os.path.abspath(src_skill_dir)
    dst_abs = os.path.abspath(dst_skill_dir)

    if src_abs == dst_abs:
        print("[FAIL] Source and target skill directories cannot be identical.", file=sys.stderr)
        return 2

    # Step 1: Source gate MUST pass before touching destination
    rc_src = _run_check_all_in(src_abs)
    if rc_src != 0:
        return rc_src

    src_manifest = _collect_relative_files(src_abs)
    parent_dir = os.path.dirname(dst_abs)
    os.makedirs(parent_dir, exist_ok=True)
    stage_dir = f"{dst_abs}.staging.{os.getpid()}"
    bak_dir = f"{dst_abs}.bak.{os.getpid()}"
    for _p in (stage_dir, bak_dir):
        if os.path.exists(_p):
            shutil.rmtree(_p, ignore_errors=True)

    # Reject overlapping source/target trees
    try:
        if os.path.commonpath([src_abs, dst_abs]) in (src_abs, dst_abs):
            print("[FAIL] Source and target skill directories cannot overlap.", file=sys.stderr)
            return 2
    except ValueError:
        pass

    try:
        shutil.copytree(
            src_abs,
            stage_dir,
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".repo_root"),
        )
        with open(os.path.join(stage_dir, ".repo_root"), "w", encoding="utf-8") as mf:
            mf.write(REPO_ROOT + "\n")
        if src_manifest != _collect_relative_files(stage_dir):
            print("[FAIL] MD5 mismatch in staging directory before swap!", file=sys.stderr)
            shutil.rmtree(stage_dir, ignore_errors=True)
            return 3
    except Exception as exc:
        shutil.rmtree(stage_dir, ignore_errors=True)
        print(f"[FAIL] Staging copy failed (existing install untouched): {exc}", file=sys.stderr)
        return 3

    had_existing = os.path.exists(dst_abs)
    moved_old_to_bak = False
    placed_new = False
    rollback_failed = False
    try:
        if had_existing:
            os.replace(dst_abs, bak_dir)
            moved_old_to_bak = True
        os.replace(stage_dir, dst_abs)
        placed_new = True
        if run_target_check and _run_check_all_in(dst_abs) != 0:
            raise RuntimeError("target check_all failed")
    except Exception as exc:
        print(f"[FAIL] Swap/verify failed, rolling back: {exc}", file=sys.stderr)
        if placed_new and os.path.exists(dst_abs):
            shutil.rmtree(dst_abs, ignore_errors=True)
        if os.path.exists(stage_dir):
            shutil.rmtree(stage_dir, ignore_errors=True)
        if moved_old_to_bak and os.path.exists(bak_dir):
            try:
                os.replace(bak_dir, dst_abs)
            except Exception as rb_exc:
                rollback_failed = True
                print(f"[CRITICAL] Rollback failed! Backup preserved at: {bak_dir} ({rb_exc})", file=sys.stderr)
        return 1
    finally:
        if not rollback_failed and os.path.exists(bak_dir):
            shutil.rmtree(bak_dir, ignore_errors=True)

    print(f"[SYNC OK] {len(src_manifest)} files synced & verified -> {dst_abs}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run check_all, sync warpage-atoms to install dir, verify MD5, and re-test.")
    parser.add_argument("--source", default=DEFAULT_SRC_SKILL, help="Source skill directory.")
    parser.add_argument("--target", default=DEFAULT_DST_SKILL, help="Target installed skill directory.")
    args = parser.parse_args(argv)
    return sync_skill_directory(args.source, args.target, run_target_check=True)


if __name__ == "__main__":
    sys.exit(main())
