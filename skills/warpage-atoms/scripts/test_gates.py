#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
TDD Tests for check_all.py (compileall + discovery assertion) and sync_install.py (source gate -> copy -> MD5 -> target gate).
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import unittest

SCRIPTS_DIR = os.path.dirname(os.path.abspath(__file__))
SKILL_DIR = os.path.abspath(os.path.join(SCRIPTS_DIR, ".."))
if SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, SCRIPTS_DIR)

import check_all as CA
import sync_install as SI


class TestQualityGates(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.mkdtemp(prefix="gates_test_")

    def tearDown(self) -> None:
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_discovery_assertion_catches_unregistered_python_file(self) -> None:
        # Clone scripts tree into temp dir and drop an unregistered .py file -> discovery MUST fail closed
        fake_skill = os.path.join(self.tmpdir, "warpage-atoms")
        shutil.copytree(SKILL_DIR, fake_skill)
        rogue_py = os.path.join(fake_skill, "scripts", "rogue_untested_module.py")
        with open(rogue_py, "w", encoding="utf-8") as f:
            f.write("def foo():\n    return 42\n")

        missing = CA.check_discovery_coverage(os.path.join(fake_skill, "scripts"))
        self.assertIn("rogue_untested_module.py", missing)

    def test_sync_install_blocks_broken_source_and_verifies_md5_on_clean_source(self) -> None:
        fake_src = os.path.join(self.tmpdir, "src_skill")
        fake_dst = os.path.join(self.tmpdir, "dst_skill")
        shutil.copytree(SKILL_DIR, fake_src)

        # 1. Inject syntax error in fake_src -> sync_install MUST return non-zero and NOT create fake_dst
        bad_py = os.path.join(fake_src, "scripts", "metrics_atoms.py")
        with open(bad_py, "a", encoding="utf-8") as f:
            f.write("\nif if broken_syntax:\n    pass\n")

        rc_bad = SI.sync_skill_directory(fake_src, fake_dst, run_target_check=False)
        self.assertNotEqual(rc_bad, 0)
        self.assertFalse(os.path.exists(fake_dst))

        # 2. Clean source -> sync_install copies, verifies every file MD5, and runs check_all on target
        clean_dst = os.path.join(self.tmpdir, "clean_dst_skill")
        rc_ok = SI.sync_skill_directory(SKILL_DIR, clean_dst, run_target_check=True)
        self.assertEqual(rc_ok, 0)
        self.assertTrue(os.path.isfile(os.path.join(clean_dst, "scripts", "warpage_pipeline.py")))


if __name__ == "__main__":
    unittest.main()
