#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
TDD Tests for metrics_atoms.py and slot_bundler.py (covering Review P0#1, P0#2, P0#3, P1#8, P1#10, P2#13).
"""

from __future__ import annotations

import ast
import os
import sys
import unittest

SCRIPTS_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, SCRIPTS_DIR)

import metrics_atoms as M
import slot_bundler as SB


class TestMetricsAtoms(unittest.TestCase):
    def test_cte_unit_conversion_and_corridor_warning(self) -> None:
        # P0 #1: Unified ppm/C external interface -> 1/C Ansys boundary
        val_per_c, warn = M.ppm_to_per_c(14.5)
        self.assertAlmostEqual(val_per_c, 1.45e-5, places=12)
        self.assertIsNone(warn)

        # Negative CTE within physical range (e.g. ZUWW -134.5 ppm/C) is allowed without rejecting,
        # while extreme values beyond [-200, 200] emit OUT_OF_PHYSICAL_RANGE warning.
        neg_val, neg_warn = M.ppm_to_per_c(-134.5)
        self.assertAlmostEqual(neg_val, -1.345e-4, places=12)
        self.assertEqual(neg_warn, "NEGATIVE_CTE_MATERIAL")

        ext_val, ext_warn = M.ppm_to_per_c(250.0)
        self.assertAlmostEqual(ext_val, 2.5e-4, places=12)
        self.assertEqual(ext_warn, "OUT_OF_PHYSICAL_RANGE")

        # Reject accidental 1/C input passed where ppm/C is expected (e.g. 1.4e-5 instead of 14.0)
        with self.assertRaises(ValueError):
            M.validate_cte_ppm_input(1.4e-5)

        self.assertAlmostEqual(M.per_c_to_ppm(1.45e-5), 14.5, places=6)

    def test_signed_bow_quarter_symmetry_matches_full_package(self) -> None:
        # P0 #3: Analytical symmetric dome uz(x, y) = 30.0 - 0.8 * (x^2 + y^2) [um]
        # Over full package [-5, +5] x [-5, +5] mm vs 1/4 quadrant [0, +5] x [0, +5] mm
        full_nodes = []
        quarter_nodes = []
        steps = 50
        for ix in range(-steps, steps + 1):
            x = 5.0 * ix / steps
            for iy in range(-steps, steps + 1):
                y = 5.0 * iy / steps
                uz = 30.0 - 0.8 * (x * x + y * y)
                full_nodes.append((x, y, 0.0, uz))
                if x >= -1e-9 and y >= -1e-9:
                    quarter_nodes.append((max(0.0, x), max(0.0, y), 0.0, uz))

        res_full = M.compute_surface_metrics(full_nodes, quarter_symmetry=False, nominal_xy_mm=(10.0, 10.0))
        res_1q = M.compute_surface_metrics(quarter_nodes, quarter_symmetry=True, nominal_xy_mm=(5.0, 5.0))

        self.assertAlmostEqual(res_full["uz_range_um"], res_1q["uz_range_um"], places=4)
        # Signed bow between 1/4 symmetry and full model must agree within 0.3 um neighborhood discretization
        self.assertAlmostEqual(res_full["signed_bow_um"], res_1q["signed_bow_um"], delta=0.35)
        self.assertGreater(res_1q["signed_bow_um"], 25.0)
        self.assertGreater(res_1q["best_fit_plane_rms_um"], 1.0)

    def test_fail_closed_material_and_health_tables(self) -> None:
        # Unknown / None / empty must NEVER default to PASS
        self.assertEqual(M.audit_material_status("VERIFIED"), "PASS")
        self.assertEqual(M.audit_material_status("PARTIAL"), "MATERIAL_PARTIAL")
        self.assertEqual(M.audit_material_status("UNVERIFIED"), "MATERIAL_UNVERIFIED")
        self.assertEqual(M.audit_material_status("NOT_READ_BACK"), "MATERIAL_UNVERIFIED")
        self.assertEqual(M.audit_material_status("MISMATCH"), "MATERIAL_MISMATCH")
        self.assertEqual(M.audit_material_status(None), "MATERIAL_UNVERIFIED")
        self.assertEqual(M.audit_material_status("FUTURE_UNKNOWN_ENUM"), "MATERIAL_UNVERIFIED")

        # P2 #13: Zero / noise warpage (< 1e-3 um) or delta_T == 0 rejected
        h_zero_dt = M.evaluate_solve_health(
            temp_c=175.0,
            tref_c=175.0,
            uz_range_um=5.0,
            thermal_condition_count=1,
            surface_node_count=200,
            reaction_force_z_n=0.0,
        )
        self.assertNotEqual(h_zero_dt["status"], "PASS")
        self.assertEqual(h_zero_dt["verdict"], "ZERO_DELTA_T")

        h_noise = M.evaluate_solve_health(
            temp_c=30.0,
            tref_c=175.0,
            uz_range_um=5e-4,
            thermal_condition_count=1,
            surface_node_count=200,
            reaction_force_z_n=0.0,
        )
        self.assertNotEqual(h_noise["status"], "PASS")
        self.assertEqual(h_noise["verdict"], "ZERO_OR_NOISE_WARPAGE")

        # P1 #10: Stacked thermal conditions (count != 1) rejected
        h_stack = M.evaluate_solve_health(
            temp_c=260.0,
            tref_c=175.0,
            uz_range_um=20.0,
            thermal_condition_count=2,
            surface_node_count=200,
            reaction_force_z_n=0.0,
        )
        self.assertEqual(h_stack["verdict"], "LOAD_STACK_OR_MISSING")
        self.assertNotEqual(h_stack["status"], "PASS")

        # P1 #8: Excessive parasitic Z reaction force from weak springs emits warning
        h_parasitic = M.evaluate_solve_health(
            temp_c=30.0,
            tref_c=175.0,
            uz_range_um=20.0,
            thermal_condition_count=1,
            surface_node_count=200,
            reaction_force_z_n=15.0,
        )
        self.assertTrue(any("WEAK_SPRING_PARASITIC_REACTION" in w for w in h_parasitic["warnings"]))


class TestSlotBundler(unittest.TestCase):
    def setUp(self) -> None:
        self.sample_plan = {
            "case_id": "test_case_T30",
            "system_name": "SYS",
            "geometry": {"quarter_symmetry": True, "nominal_half_xy_mm": [5.5, 5.75]},
            "materials": {
                "tref_c": 175.0,
                "body_map": {"Substrate": "SUB_CORE_A", "Die": "SI_DIE", "EMC": "EMC_SG8900"},
                "trace_material": None,
            },
            "boundary_and_load": {
                "tref_c": 175.0,
                "temp_c": 30.0,
                "weak_springs": "On",
                "sym_x_ns": "NS_SymX",
                "sym_y_ns": "NS_SymY",
            },
            "mesh": {
                "element_size_mm": 0.35,
                "element_order": "Quadratic",
                "suppress_non_solid": True,
            },
            "solver": {"cores": 4, "unit_system": "mm"},
            "metrology": {
                "measure_surface": "bottom",
                "surface_ns_map": {"bottom": "NS_BottomSurface", "top": "NS_TopSurface"},
            },
        }

    def test_all_five_mech_slots_compile_and_enforce_review_rules(self) -> None:
        for slot in ("import_trace", "mesh", "settings", "solve", "results"):
            code = SB.bundle_mech_slot(
                slot_name=slot,
                plan=self.sample_plan,
                result_json_path=f"F:/tmp/{slot}_out.json",
                extra_paths={"surface_nodes_path": "F:/tmp/surface_nodes.json"},
            )
            # Must parse cleanly as valid Python AST
            ast.parse(code)
            self.assertNotIn("RefreshMaterials(", code)

        import_code = SB.bundle_mech_slot("import_trace", self.sample_plan, "F:/tmp/it.json")
        # P1 #10: Ensure add_thermal_condition never silently swallows extra deletion failures
        self.assertIn("extras_delete_failed", import_code)
        self.assertIn("ThermalCondition", import_code)

        solve_code = SB.bundle_mech_slot("solve", self.sample_plan, "F:/tmp/sv.json")
        # P0 #2: Separate primary single-surface probe from diagnostic all-bodies probe
        self.assertIn("AI_DDZ_Surface", solve_code)
        self.assertIn("AI_DDZ_All", solve_code)


if __name__ == "__main__":
    unittest.main()
