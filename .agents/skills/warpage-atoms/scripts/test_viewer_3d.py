#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
TDD Tests for Interactive 3D WebGL Contour HTML, VTK (.vtu), Mechanical PNG View Exports,
and Markdown Report Integration.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET

SCRIPTS_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, SCRIPTS_DIR)

import viewer_3d as V3D
import warpage_pipeline as WP

REPO_ROOT = WP._resolve_repo_root(SCRIPTS_DIR)
if REPO_ROOT and REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

STUDY_SCRIPTS_DIR = os.path.join(REPO_ROOT, "skills", "warpage-study", "scripts") if REPO_ROOT else ""
StudyReport = None
if STUDY_SCRIPTS_DIR and os.path.isdir(STUDY_SCRIPTS_DIR):
    if STUDY_SCRIPTS_DIR not in sys.path:
        sys.path.insert(0, STUDY_SCRIPTS_DIR)
    try:
        import report as StudyReport  # type: ignore
    except ImportError:
        StudyReport = None


class TestViewer3DAndVisualPipeline(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.mkdtemp(prefix="v3d_test_")
        self.sample_mesh = {
            "quarter_symmetry": True,
            "measure_surface": "bottom",
            "bodies": ["Substrate", "Die", "EMC"],
            "nodes": [
                # [x_mm, y_mm, z_mm, ux_um, uy_um, uz_um]
                [0.0, 0.0, 0.0, 0.0, 0.0, -25.0],
                [5.5, 0.0, 0.0, -3.0, 0.0, -10.0],
                [5.5, 5.75, 0.0, -3.0, -3.2, 0.0],
                [0.0, 5.75, 0.0, 0.0, -3.2, -11.0],
                [0.0, 0.0, 0.68, 0.0, 0.0, -24.5],
                [5.5, 0.0, 0.68, -2.5, 0.0, -9.5],
                [5.5, 5.75, 0.68, -2.5, -2.8, 0.5],
                [0.0, 5.75, 0.68, 0.0, -2.8, -10.5],
            ],
            "faces": [
                # {"body_idx": int, "nodes": [i0, i1, i2, ...], "on_measure": 0|1}
                {"body_idx": 0, "nodes": [0, 3, 2, 1], "on_measure": 1},
                {"body_idx": 2, "nodes": [4, 5, 6, 7], "on_measure": 0},
                {"body_idx": 2, "nodes": [0, 1, 5, 4], "on_measure": 0},
            ],
        }
        self.sample_meta = {
            "case_id": "A01_T25",
            "temp_c": 25.0,
            "tref_c": 175.0,
            "measure_surface": "bottom",
            "uz_max_um": 0.0,
            "uz_min_um": -25.0,
            "uz_range_um": 25.0,
            "signed_bow_um": -23.5,
            "mesh_nodes": 3339,
            "mesh_elements": 807,
        }

    def tearDown(self) -> None:
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_offline_webgl_html_and_vtu_generation(self) -> None:
        html_path = os.path.join(self.tmpdir, "warpage_3d.html")
        vtu_path = os.path.join(self.tmpdir, "warpage_3d.vtu")

        V3D.export_warpage_html(self.sample_mesh, self.sample_meta, html_path)
        V3D.export_warpage_vtu(self.sample_mesh, vtu_path)

        self.assertTrue(os.path.isfile(html_path))
        with open(html_path, "r", encoding="utf-8") as hf:
            html_src = hf.read()

        # Zero external CDN / network URLs allowed (strict offline capability)
        ext_urls = re.findall(r"https?://", html_src)
        self.assertEqual(ext_urls, [], f"External URLs found in offline 3D HTML: {ext_urls}")

        # Must contain interactive WebGL canvas, XYZ triad, origin axes toggle, Max/Min markers, exploded view, scale slider, mirror toggle
        self.assertIn("<canvas", html_src)
        self.assertIn("triadCanvas", html_src)
        self.assertIn("axesToggle", html_src)
        self.assertIn("extremaToggle", html_src)
        self.assertIn("maxMarker", html_src)
        self.assertIn("minMarker", html_src)
        self.assertIn("updateExtremaMarkers", html_src)
        self.assertIn("explodeSlider", html_src)
        self.assertIn("uExplodeZ", html_src)
        self.assertIn("webgl", html_src.lower())
        self.assertIn("scaleSlider", html_src)
        self.assertIn("mirrorFull", html_src)
        self.assertIn("wireframeToggle", html_src)
        self.assertIn("A01_T25", html_src)

        # VTU must parse as valid XML VTKFile UnstructuredGrid
        self.assertTrue(os.path.isfile(vtu_path))
        tree = ET.parse(vtu_path)
        root = tree.getroot()
        self.assertEqual(root.tag, "VTKFile")
        self.assertIsNotNone(root.find(".//UnstructuredGrid/Piece/Points"))
        self.assertIsNotNone(root.find(".//PointData/DataArray[@Name='Displacement_um']"))
        self.assertIsNotNone(root.find(".//PointData/DataArray[@Name='UZ_um']"))

    def test_pipeline_mock_and_study_report_include_all_visual_artifacts(self) -> None:
        plan = WP.load_default_plan()
        plan["case_id"] = "vis_mock_T25"
        out_dir = os.path.join(self.tmpdir, "run_vis")
        rc = WP.execute_warpage_plan(plan, out_dir, mock=True)
        self.assertEqual(rc, 0)

        with open(os.path.join(out_dir, "result.json"), "r", encoding="utf-8") as rf:
            res = json.load(rf)

        self.assertIn("visual_artifacts", res)
        vis = res["visual_artifacts"]
        self.assertTrue(os.path.isfile(vis["html_3d"]))
        self.assertTrue(os.path.isfile(vis["vtu_3d"]))
        for view_key in ("iso", "top", "bottom"):
            png_p = vis["png_views"][view_key]
            self.assertTrue(os.path.isfile(png_p), f"Missing PNG view {view_key}: {png_p}")
            with open(png_p, "rb") as pf:
                sig = pf.read(8)
            self.assertEqual(sig, b"\x89PNG\r\n\x1a\n")

        # Verify warpage-study report.py embeds clickable links when installed alongside warpage-study
        if StudyReport is not None:
            summary = {
                "overall": "PASS",
                "doe_state": "FINAL",
                "clean_saved": True,
                "restore_status": "OK",
                "temps": {"25": {"material": "EMC_A01", "final_cte_ppm": 11.73, "verdict": "CONVERGED"}},
                "doe_rows": [
                    {
                        "leg": "Core-A",
                        "temp_c": 25.0,
                        "uz_range_um": 26.48,
                        "signed_bow_um": -23.47,
                        "calibration_group": "CALIBRATED",
                        "forced": False,
                        "visual_artifacts": vis,
                    }
                ],
            }
            md = StudyReport.build_report_md(summary, source="real_solve")
            self.assertIn("warpage_3d.html", md)
            self.assertIn("warpage_3d.vtu", md)
            self.assertIn("contour_iso.png", md)
            self.assertIn("contour_bottom.png", md)

    def test_large_mesh_100k_nodes_downsampling_protection(self) -> None:
        # Synthetic 100,000-node / 40,000-face mesh stress test (P1/P2-9)
        n_nodes = 100_000
        n_faces = 40_000
        nodes = [[float(i % 200) * 0.04, float((i // 200) % 200) * 0.04, 0.0, 0.0, 0.0, float(i % 50) * 0.5] for i in range(n_nodes)]
        faces = [{"body_idx": 0, "nodes": [i, i + 1, i + 2], "on_measure": 1 if i < 10000 else 0} for i in range(n_faces)]
        big_mesh = {"quarter_symmetry": True, "measure_surface": "bottom", "bodies": ["Substrate"], "nodes": nodes, "faces": faces}
        out_html = os.path.join(self.tmpdir, "big_100k.html")
        V3D.export_warpage_html(big_mesh, {"case_id": "stress_100k", "uz_min_um": 0.0, "uz_max_um": 25.0, "uz_range_um": 25.0}, out_html, max_faces=25000)
        self.assertTrue(os.path.isfile(out_html))
        with open(out_html, "r", encoding="utf-8") as hf:
            txt = hf.read()
        self.assertIn("大网格保护已启用", txt)
        self.assertIn('"downsampled":true', txt)


if __name__ == "__main__":
    unittest.main()
