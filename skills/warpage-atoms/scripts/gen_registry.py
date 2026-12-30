#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Atom Registry Generator (gen_registry.py).
Generates skills/warpage-atoms/atoms/registry.json from canonical slot & atom metadata.
Do NOT hand-edit atoms/registry.json; re-run this script after changing atom schemas.
"""

from __future__ import annotations

import json
import os
import sys
from typing import Any, Dict, List

SCRIPTS_DIR = os.path.dirname(os.path.abspath(__file__))
SKILL_DIR = os.path.abspath(os.path.join(SCRIPTS_DIR, ".."))
REGISTRY_PATH = os.path.join(SKILL_DIR, "atoms", "registry.json")

SLOT_ORDER = ["ed_materials", "import_trace", "mesh", "settings", "solve", "results"]

REGISTRY_DATA: Dict[str, Any] = {
    "schema_version": "1.0",
    "generated_by": "scripts/gen_registry.py",
    "slot_order": SLOT_ORDER,
    "atoms": {
        "ed_materials": {
            "slot": "ed_materials",
            "intent": "Upsert/manage temperature-dependent SIP materials in Workbench Engineering Data (CTE externally in ppm/C).",
            "requires": [],
            "idempotent": True,
            "verified": True,
            "bridge_operations": [
                "list_materials",
                "ed_upsert_material",
                "ed_get_material_snapshot",
                "ed_set_cte_point",
                "ed_delete_material",
                "ed_import_xml",
                "ed_export_xml",
            ],
            "params": {
                "tref_c": {"type": "number", "range": [-50.0, 400.0], "default": 175.0, "required": False},
                "definitions": {"type": "array", "required": True},
                "import_xml_path": {"type": "string", "required": False, "ascii_only": True},
                "delete_materials": {"type": "array", "required": False},
                "export_xml_path": {"type": "string", "required": False, "ascii_only": True},
            },
        },
        "import_trace": {
            "slot": "import_trace",
            "intent": "Assign body/layer materials with 4-state audit, 1/4 Symmetry Region (Symmetric/Frictionless), and optional External Data trace mapping.",
            "requires": ["ed_materials"],
            "idempotent": True,
            "verified": True,
            "params": {
                "body_map": {"type": "object", "required": True},
                "body_materials": {"type": "object", "required": False},
                "layer_materials": {"type": "object", "required": False},
                "symmetry_type": {"type": "enum", "values": ["Symmetric", "Frictionless"], "default": "Symmetric", "required": False},
                "weak_springs": {"type": "enum", "values": ["On", "Off", "ProgramControlled"], "default": "On", "required": False},
                "number_of_steps": {"type": "integer", "range": [1, 10], "default": 1, "required": False},
                "trace_material": {"type": "string", "default": "Copper", "required": False},
                "trace_discretization": {"type": "string", "default": "Element", "required": False},
                "trace_scope_all_bodies": {"type": "boolean", "default": True, "required": False},
                "anf_path": {"type": "string", "required": False, "ascii_only": True},
                "scdoc_path": {"type": "string", "required": False, "ascii_only": True},
            },
        },
        "mesh": {
            "slot": "mesh",
            "intent": "Generate conformal shared-topology 3D mesh (linear or quadratic).",
            "requires": ["import_trace"],
            "idempotent": True,
            "verified": True,
            "params": {
                "element_size_mm": {"type": "number", "range": [0.05, 5.0], "default": 0.4, "required": False},
                "element_order": {"type": "enum", "values": ["linear", "quadratic"], "default": "linear", "required": False},
                "resolution": {"type": "integer", "range": [1, 7], "default": 4, "required": False},
                "transition": {"type": "enum", "values": ["Fast", "Slow"], "default": "Fast", "required": False},
                "span_angle_center": {"type": "enum", "values": ["Coarse", "Medium", "Fine"], "default": "Medium", "required": False},
            },
        },
        "settings": {
            "slot": "settings",
            "intent": "Configure thermal load temperature, symmetry/Z-pin BCs, Large Deflection, result unit, save-after-solution, and solver cores.",
            "requires": ["mesh"],
            "idempotent": True,
            "verified": True,
            "params": {
                "temp_c": {"type": "number", "range": [-65.0, 350.0], "default": 25.0, "required": True},
                "tref_c": {"type": "number", "range": [-50.0, 400.0], "default": 175.0, "required": False},
                "cores": {"type": "integer", "range": [1, 12], "default": 4, "required": False},
                "result_unit": {"type": "enum", "values": ["um", "mm"], "default": "um", "required": False},
                "save_after_solution": {"type": "boolean", "default": False, "required": False},
                "large_deflection": {"type": "boolean", "default": True, "required": False},
                "quarter_symmetry": {"type": "boolean", "default": True, "required": False},
            },
        },
        "solve": {
            "slot": "solve",
            "intent": "Run Static Structural thermo-mechanical solve with HPC core fallback, optional equivalent stress, and license detection.",
            "requires": ["settings"],
            "idempotent": True,
            "verified": True,
            "params": {
                "channel": {"type": "enum", "values": ["bridge", "ws"], "default": "bridge", "required": False},
                "autofix": {"type": "enum", "values": ["off", "on"], "default": "off", "required": False},
                "add_equivalent_stress": {"type": "boolean", "default": False, "required": False},
            },
        },
        "results": {
            "slot": "results",
            "intent": "Extract single-surface directional Z warpage, signed bow, quadratic surface fit (fit.json), 3D WebGL HTML, VTU, and 4-view PNGs.",
            "requires": ["solve"],
            "idempotent": True,
            "verified": True,
            "params": {
                "measure_surface": {"type": "enum", "values": ["bottom", "top"], "default": "bottom", "required": False},
                "dd_scope": {"type": "enum", "values": ["bottom", "top", "all"], "default": "bottom", "required": False},
                "clim_min_um": {"type": "number", "required": False},
                "clim_max_um": {"type": "number", "required": False},
                "display_unit": {"type": "enum", "values": ["um", "mm"], "default": "um", "required": False},
            },
        },
    },
    "atomic_ops": {
        "set_symmetry_bc": {
            "parent_slot": "import_trace",
            "intent": "Attach 1/4 symmetry regions (Symmetric or Frictionless) with 2020 R2 safe auto face detection.",
            "idempotent": True,
            "plan_allowed": True,
            "channel": "mech",
        },
        "import_external_trace": {
            "parent_slot": "import_trace",
            "intent": "Recursively discover Imported Trace objects, apply trace_material/discretization/scope, ImportLoad, and emit tree_dump.",
            "idempotent": True,
            "plan_allowed": True,
            "channel": "mech",
        },
        "assign_body_materials": {
            "parent_slot": "import_trace",
            "intent": "Assign body/layer materials with 4-state readback audit (VERIFIED/PARTIAL/MISMATCH/UNREAD).",
            "idempotent": True,
            "plan_allowed": True,
            "channel": "mech",
        },
        "set_thermal_condition": {
            "parent_slot": "import_trace",
            "intent": "Idempotently maintain exactly 1 ThermalCondition and update EnvironmentTemperature/Tref.",
            "idempotent": True,
            "plan_allowed": True,
            "channel": "mech",
        },
        "set_solver_cores": {
            "parent_slot": "settings",
            "intent": "Update MaxNumberOfCores only (used by HPC dynamic fallback without re-running full settings).",
            "idempotent": True,
            "plan_allowed": True,
            "channel": "mech",
        },
        "add_result_probes": {
            "parent_slot": "solve",
            "intent": "Attach AI_DDZ_Surface (single_largest), AI_DDZ_All, and optional AI_EqvStress_All probes.",
            "idempotent": True,
            "plan_allowed": True,
            "channel": "mech",
        },
        "extract_surface_nodes_meta": {
            "parent_slot": "results",
            "intent": "Resolve single_largest inner-window measurement face selection and emit diagnostic scope metadata.",
            "idempotent": True,
            "plan_allowed": True,
            "channel": "mech",
        },
        "export_contour_views": {
            "parent_slot": "results",
            "intent": "Export 4-view (iso/top/bottom/side) Mechanical PNG contour screenshots.",
            "idempotent": True,
            "plan_allowed": True,
            "channel": "mech",
        },
        "fit_warpage_surface": {
            "parent_slot": "results",
            "intent": "Pure-stdlib biquadratic surface least-squares fit (A..F, R^2, RMS, sign) -> fit.json.",
            "idempotent": True,
            "plan_allowed": True,
            "channel": "offline_python",
        },
    },
    "lifecycle_atoms": {
        "wb_open_project": {
            "intent": "Open an existing Workbench .wbpj project (assistant/manual only; forbidden in plan.steps).",
            "plan_allowed": False,
            "bridge_action": "open_project",
        },
        "wb_save_project": {
            "intent": "Save active Workbench .wbpj project (assistant/manual only; forbidden in plan.steps).",
            "plan_allowed": False,
            "bridge_action": "save_project",
        },
        "wb_refresh_models": {
            "intent": "Dedicated WB-side Model.Refresh() action decoupled from ALLOW_CUSTOM_EXEC=0 (never calls RefreshMaterials).",
            "plan_allowed": False,
            "bridge_action": "refresh_models",
        },
        "wb_close_mechanical": {
            "intent": "Gracefully close open Mechanical database(s) (assistant/manual only; forbidden in plan.steps).",
            "plan_allowed": False,
            "bridge_action": "close_project",
        },
        "wb_shutdown": {
            "intent": "Stop bridge TCP/HUD cleanly (assistant/manual only; forbidden in plan.steps).",
            "plan_allowed": False,
            "bridge_action": "shutdown",
        },
    },
}


def generate_registry(out_path: str = REGISTRY_PATH) -> str:
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(REGISTRY_DATA, f, ensure_ascii=False, indent=2)
    return out_path


def _self_test() -> int:
    path = generate_registry(REGISTRY_PATH)
    with open(path, "r", encoding="utf-8") as f:
        loaded = json.load(f)
    assert loaded["slot_order"] == SLOT_ORDER
    assert len(loaded["atoms"]) == 6
    assert len(loaded["atomic_ops"]) == 9
    assert len(loaded["lifecycle_atoms"]) == 5
    assert all(v["plan_allowed"] is False for v in loaded["lifecycle_atoms"].values())
    print("[PASS] gen_registry self-test")
    return 0


if __name__ == "__main__":
    if "--self-test" in sys.argv:
        sys.exit(_self_test())
    out = generate_registry()
    print(f"[OK] Generated {out}")
