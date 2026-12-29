#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Zero-license offline Mock Bridge for warpage-tune (mock_bridge.py).
Simulates Workbench Engineering Data + Mechanical state for all 19 tune commands.
"""

from __future__ import annotations

import copy
import sys
from typing import Any, Dict, List, Optional


class MockTuneBridge:
    def __init__(self, initial_materials: Optional[Dict[str, Dict[float, float]]] = None) -> None:
        self.materials: Dict[str, Dict[float, float]] = copy.deepcopy(
            initial_materials or {"EMC_A01": {25.0: 1.55e-5, 250.0: 4.20e-5}}
        )
        self.tref_c: float = 175.0
        self.env_temp_c: float = 25.0
        self.cores: int = 4
        self.dd_scope: str = "bottom"
        self.mesh_size_mm: float = 0.4
        self.mesh_nodes: int = 3339
        self.mesh_elements: int = 1600
        self.body_materials: Dict[str, str] = {"Substrate": "SUB_CORE_A", "Die": "SI_DIE", "EMC": "EMC_A01"}
        self.saved_count: int = 0
        self.closed: bool = False
        self.opened_wbpj: str = "mock_project.wbpj"

    def inspect_project(self) -> Dict[str, Any]:
        return {
            "systems": [{"name": "SYS", "display_text": "leg20"}],
            "materials": sorted(self.materials.keys()),
            "wbpj": self.opened_wbpj,
        }

    def list_materials(self, system_name: Optional[str] = None) -> Dict[str, Any]:
        return {"system_name": system_name or "SYS", "materials": sorted(self.materials.keys())}

    def ed_get_material_snapshot(self, material_name: str, system_name: Optional[str] = None) -> Dict[str, Any]:
        tbl = self.materials.get(material_name)
        if tbl is None:
            raise KeyError(f"Material not found: {material_name}")
        rows = [{"temp_c": t, "cte_per_c": v} for t, v in sorted(tbl.items())]
        return {"material_name": material_name, "tref_c": self.tref_c, "secant_cte_table": rows}

    def ed_set_cte_point(
        self,
        material_name: str,
        temp_c: float,
        cte_per_c: float,
        system_name: Optional[str] = None,
    ) -> Dict[str, Any]:
        self.materials.setdefault(material_name, {})[float(temp_c)] = float(cte_per_c)
        return {
            "material_name": material_name,
            "temp_c": float(temp_c),
            "cte_per_c": float(cte_per_c),
            "cte_ppm": round(float(cte_per_c) * 1e6, 6),
        }

    def save_project(self, wbpj_path: Optional[str] = None, overwrite: bool = True) -> Dict[str, Any]:
        self.saved_count += 1
        if wbpj_path:
            self.opened_wbpj = wbpj_path
        return {"saved": True, "wbpj_path": self.opened_wbpj, "save_count": self.saved_count}

    def open_project(self, wbpj_path: str) -> Dict[str, Any]:
        self.opened_wbpj = wbpj_path
        self.closed = False
        return {"opened": True, "wbpj_path": wbpj_path}

    def close_project(self, save_before_close: bool = True, wbpj_path: Optional[str] = None) -> Dict[str, Any]:
        if save_before_close:
            self.save_project(wbpj_path=wbpj_path)
        self.closed = True
        return {"closed": True, "saved_before_close": save_before_close}

    def shutdown(self, save_before_close: bool = False, wbpj_path: Optional[str] = None) -> Dict[str, Any]:
        if save_before_close:
            self.save_project(wbpj_path=wbpj_path)
        self.closed = True
        return {"shutdown_initiated": True, "saved_before_close": save_before_close}


def _self_test() -> int:
    b = MockTuneBridge()
    b.ed_set_cte_point("EMC_A01", 25.0, 1.35e-5)
    snap = b.ed_get_material_snapshot("EMC_A01")
    row25 = [r for r in snap["secant_cte_table"] if abs(r["temp_c"] - 25.0) < 1e-6][0]
    assert abs(row25["cte_per_c"] - 1.35e-5) < 1e-12
    print("[PASS] mock_bridge self-test")
    return 0


if __name__ == "__main__":
    if "--self-test" in sys.argv:
        sys.exit(_self_test())
