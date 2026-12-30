#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
External Python 3 SDK / Toolset Client for Ansys 2020 R2 Bridge
Zero third-party dependencies required (uses standard library socket + json).
Can run on the same Windows workstation OR remotely from macOS / Linux / Cloud AI Agent.
"""

from __future__ import annotations

import json
import os
import socket
import uuid
from typing import Any, Dict, List, Optional


class AnsysBridgeError(RuntimeError):
    """Raised when Ansys 2020 R2 UI-thread execution returns an error."""

    def __init__(self, message: str, remote_traceback: str = "") -> None:
        super().__init__(message)
        self.remote_traceback = remote_traceback


class Ansys2020BridgeClient:
    """
    Client for the non-blocking Ansys Workbench 2020 R2 IronPython TCP Bridge.
    Every public method corresponds 1-to-1 to an LLM Function-Calling / MCP atomic tool.
    """

    def __init__(self, host: str = "127.0.0.1", port: int = 18080, timeout: float = 600.0, token: Optional[str] = None) -> None:
        self.host = host
        self.port = port
        self.timeout = timeout
        self.token = token if token is not None else os.environ.get("ANSYS_BRIDGE_TOKEN", "").strip()

    def call_action(
        self,
        action: str,
        params: Optional[Dict[str, Any]] = None,
        timeout_sec: Optional[float] = None,
    ) -> Dict[str, Any]:
        req_id = uuid.uuid4().hex[:8]
        eff_timeout = float(timeout_sec if timeout_sec is not None else self.timeout)
        payload: Dict[str, Any] = {
            "id": req_id,
            "action": action,
            "params": params or {},
            "timeout_ms": int(eff_timeout * 1000),
        }
        if self.token:
            payload["token"] = self.token
        raw_req = (json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8")

        with socket.create_connection((self.host, self.port), timeout=eff_timeout) as sock:
            sock.settimeout(eff_timeout)
            sock.sendall(raw_req)

            buf = bytearray()
            while True:
                chunk = sock.recv(65536)
                if not chunk:
                    break
                buf.extend(chunk)
                if b"\n" in chunk:
                    break

        line = buf.decode("utf-8-sig").strip()
        if not line:
            raise AnsysBridgeError(f"Empty response from Ansys Bridge ({self.host}:{self.port}).")

        resp = json.loads(line)
        if not resp.get("ok"):
            raise AnsysBridgeError(
                resp.get("error", "Unknown Ansys Bridge error"),
                remote_traceback=resp.get("traceback", ""),
            )
        return resp.get("data", {})

    # ------------------------------------------------------------------
    # Project & Topology Lifecycle
    # ------------------------------------------------------------------
    def ping(self) -> Dict[str, Any]:
        """Verify connection to running Ansys Workbench 2020 R2 GUI session."""
        return self.call_action("ping")

    def inspect_project(self) -> Dict[str, Any]:
        """Read-before-Write: inspect all Workbench systems, cell states, and materials."""
        return self.call_action("inspect_project")

    def open_project(self, wbpj_path: str) -> Dict[str, Any]:
        """Open an existing Workbench project (.wbpj)."""
        return self.call_action("open_project", {"wbpj_path": wbpj_path})

    def save_project(self, wbpj_path: Optional[str] = None, overwrite: bool = True) -> Dict[str, Any]:
        """Save current Workbench project and return explicit {'saved': bool, 'wbpj_path': str}."""
        params: Dict[str, Any] = {"overwrite": overwrite}
        if wbpj_path:
            params["wbpj_path"] = wbpj_path
        return self.call_action("save_project", params)

    def reset_project(self) -> Dict[str, Any]:
        """Reset current unsaved Workbench session."""
        return self.call_action("reset_project")

    def create_static_structural(self, display_name: str = "AI_Human_Structural") -> Dict[str, Any]:
        """Create a Static Structural system with Named Selection import enabled."""
        return self.call_action("create_static_structural", {"display_name": display_name})

    def share_ed_chain(self, system_names: List[str]) -> Dict[str, Any]:
        """Establish 1-to-1 chain Engineering Data sharing across system_names."""
        return self.call_action("share_ed_chain", {"system_names": system_names})

    def create_external_data(self, display_name: str, file_path: str = "") -> Dict[str, Any]:
        """Create an External Data system and optionally attach a trace/CSV/ANF file."""
        return self.call_action(
            "create_external_data",
            {"display_name": display_name, "file_path": file_path},
        )

    def transfer_external_data_to_setup(
        self,
        source_system_name: str,
        target_system_name: str,
        target_component: str = "Setup",
    ) -> Dict[str, Any]:
        """Connect an External Data system Setup cell to a target Mechanical Setup/Model cell."""
        return self.call_action(
            "transfer_external_data_to_setup",
            {
                "source_system_name": source_system_name,
                "target_system_name": target_system_name,
                "target_component": target_component,
            },
        )

    # ------------------------------------------------------------------
    # Engineering Data & Temperature-Dependent Secant CTE Tools
    # ------------------------------------------------------------------
    def list_materials(self, system_name: Optional[str] = None) -> Dict[str, Any]:
        """Read live material list in Engineering Data (including manual user edits)."""
        params: Dict[str, Any] = {}
        if system_name:
            params["system_name"] = system_name
        return self.call_action("list_materials", params)

    def create_isotropic_material(
        self,
        material_name: str,
        density_kg_m3: float,
        youngs_modulus_pa: float,
        poissons_ratio: float,
        system_name: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Create a constant isotropic linear elastic material in Engineering Data."""
        params: Dict[str, Any] = {
            "material_name": material_name,
            "density_kg_m3": density_kg_m3,
            "youngs_modulus_pa": youngs_modulus_pa,
            "poissons_ratio": poissons_ratio,
        }
        if system_name:
            params["system_name"] = system_name
        return self.call_action("create_isotropic_material", params)

    def ed_upsert_material(
        self,
        material_name: str,
        density_kg_m3: float,
        tref_c: float,
        temps_c: List[float],
        youngs_modulus_pa: List[float],
        poissons_ratio: List[float],
        secant_cte_per_c: List[float],
        system_name: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Create or overwrite a temperature-dependent warpage material (E(T), nu(T), Tref, Secant CTE(T))."""
        params: Dict[str, Any] = {
            "material_name": material_name,
            "density_kg_m3": density_kg_m3,
            "tref_c": tref_c,
            "temps_c": temps_c,
            "youngs_modulus_pa": youngs_modulus_pa,
            "poissons_ratio": poissons_ratio,
            "secant_cte_per_c": secant_cte_per_c,
        }
        if system_name:
            params["system_name"] = system_name
        return self.call_action("ed_upsert_material", params)

    def ed_get_material_snapshot(
        self,
        material_name: str,
        system_name: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Read full snapshot (Density, Tref, E(T), nu(T), Secant CTE(T)) via MatML readback."""
        params: Dict[str, Any] = {"material_name": material_name}
        if system_name:
            params["system_name"] = system_name
        return self.call_action("ed_get_material_snapshot", params)

    def ed_set_cte_point(
        self,
        material_name: str,
        temp_c: float,
        cte_per_c: float,
        system_name: Optional[str] = None,
        allow_insert: bool = False,
    ) -> Dict[str, Any]:
        """Update a single temperature column in a material's Secant CTE table with readback verification."""
        params: Dict[str, Any] = {
            "material_name": material_name,
            "temp_c": temp_c,
            "cte_per_c": cte_per_c,
            "allow_insert": allow_insert,
        }
        if system_name:
            params["system_name"] = system_name
        return self.call_action("ed_set_cte_point", params)

    def ed_delete_material(
        self,
        material_name: str,
        system_name: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Delete a material from Engineering Data."""
        params: Dict[str, Any] = {"material_name": material_name}
        if system_name:
            params["system_name"] = system_name
        return self.call_action("ed_delete_material", params)

    def ed_import_xml(
        self,
        xml_path: str,
        system_name: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Import materials from an Ansys Engineering Data MatML XML file."""
        params: Dict[str, Any] = {"xml_path": xml_path}
        if system_name:
            params["system_name"] = system_name
        return self.call_action("ed_import_xml", params)

    def ed_export_xml(
        self,
        xml_path: str,
        system_name: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Export Engineering Data materials to a MatML XML file."""
        params: Dict[str, Any] = {"xml_path": xml_path}
        if system_name:
            params["system_name"] = system_name
        return self.call_action("ed_export_xml", params)

    def refresh_models(
        self,
        system_names: Optional[List[str]] = None,
        system_name: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Refresh Workbench-side Model component(s) without opening Mechanical or using exec_custom_script."""
        params: Dict[str, Any] = {}
        if system_names is not None:
            params["system_names"] = list(system_names)
        if system_name is not None:
            params["system_name"] = system_name
        return self.call_action("refresh_models", params)

    # ------------------------------------------------------------------
    # Geometry & Mechanical Slot Execution
    # ------------------------------------------------------------------
    def import_geometry_file(self, geometry_path: str, system_name: Optional[str] = None) -> Dict[str, Any]:
        """Attach a staged read-only CAD/SpaceClaim geometry file (.scdoc / .step) to Geometry cell."""
        params: Dict[str, Any] = {"geometry_path": geometry_path}
        if system_name:
            params["system_name"] = system_name
        return self.call_action("import_geometry_file", params)

    def build_parametric_sip_1q(
        self,
        system_name: Optional[str] = None,
        half_pkg_x_mm: float = 5.5,
        half_pkg_y_mm: float = 5.75,
        substrate_thk_mm: float = 0.14,
        die_half_x_mm: float = 4.241,
        die_half_y_mm: float = 4.247,
        die_thk_mm: float = 0.22,
        total_thk_mm: float = 0.68,
        share_topology: bool = True,
        interactive: bool = True,
    ) -> Dict[str, Any]:
        """Build 1/4-symmetry multilayer SIP package (or B-03 bi-material plate) in SpaceClaim V20."""
        params: Dict[str, Any] = {
            "half_pkg_x_mm": half_pkg_x_mm,
            "half_pkg_y_mm": half_pkg_y_mm,
            "substrate_thk_mm": substrate_thk_mm,
            "die_half_x_mm": die_half_x_mm,
            "die_half_y_mm": die_half_y_mm,
            "die_thk_mm": die_thk_mm,
            "total_thk_mm": total_thk_mm,
            "share_topology": share_topology,
            "interactive": interactive,
        }
        if system_name:
            params["system_name"] = system_name
        return self.call_action("build_parametric_sip_1q", params)

    def build_demo_beam_in_spaceclaim(
        self,
        length_mm: float = 100.0,
        width_mm: float = 20.0,
        height_mm: float = 10.0,
        system_name: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Open SpaceClaim GUI interactively and build a parameterized cantilever beam."""
        params: Dict[str, Any] = {
            "length_mm": length_mm,
            "width_mm": width_mm,
            "height_mm": height_mm,
        }
        if system_name:
            params["system_name"] = system_name
        return self.call_action("build_demo_beam_in_spaceclaim", params)

    def sync_and_open_mechanical(self, system_name: Optional[str] = None) -> Dict[str, Any]:
        """Refresh upstream changes (Engineering Data / SpaceClaim) into Model and open Mechanical GUI."""
        params: Dict[str, Any] = {}
        if system_name:
            params["system_name"] = system_name
        return self.call_action("sync_and_open_mechanical", params)

    def ensure_mech_listener(
        self,
        system_name: Optional[str] = None,
        mech_port: int = 19080,
        open_interactive: bool = True,
    ) -> Dict[str, Any]:
        """Idempotently start a non-blocking direct TCP listener inside Mechanical 2020 R2."""
        params: Dict[str, Any] = {"mech_port": int(mech_port), "open_interactive": bool(open_interactive)}
        if system_name:
            params["system_name"] = system_name
        return self.call_action("ensure_mech_listener", params)

    def run_mech_slot(
        self,
        slot_name: str,
        script_code: str,
        result_file: Optional[str] = None,
        system_name: Optional[str] = None,
        refresh_model: bool = False,
        open_interactive: bool = True,
        timeout_sec: float = 900.0,
    ) -> Dict[str, Any]:
        """Execute a bundled Mechanical slot script and return structured JSON receipt."""
        params: Dict[str, Any] = {
            "slot_name": slot_name,
            "script_code": script_code,
            "refresh_model": refresh_model,
            "open_interactive": open_interactive,
        }
        if result_file:
            params["result_file"] = result_file
        if system_name:
            params["system_name"] = system_name
        return self.call_action("run_mech_slot", params, timeout_sec=timeout_sec)

    def inspect_mechanical(self, system_name: Optional[str] = None) -> Dict[str, Any]:
        """Inspect bodies, assigned materials, and Named Selections inside Mechanical."""
        params: Dict[str, Any] = {}
        if system_name:
            params["system_name"] = system_name
        return self.call_action("inspect_mechanical", params)

    def setup_and_solve_beam(
        self,
        material_name: str = "Structural Steel",
        mesh_size_mm: float = 5.0,
        force_z_newton: float = -1000.0,
        fixed_ns_name: str = "NS_FixedFace",
        load_ns_name: str = "NS_LoadFace",
        system_name: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Assign material, generate mesh, apply BCs, solve, and return max deformation & stress."""
        params: Dict[str, Any] = {
            "material_name": material_name,
            "mesh_size_mm": mesh_size_mm,
            "force_z_newton": force_z_newton,
            "fixed_ns_name": fixed_ns_name,
            "load_ns_name": load_ns_name,
        }
        if system_name:
            params["system_name"] = system_name
        return self.call_action("setup_and_solve_beam", params)

    def exec_custom_script(
        self,
        target: str,
        code: str,
        system_name: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Execute custom IronPython code in 'workbench', 'spaceclaim', or 'mechanical'."""
        params: Dict[str, Any] = {"target": target, "code": code}
        if system_name:
            params["system_name"] = system_name
        return self.call_action("exec_custom_script", params)

    def get_status(self) -> Dict[str, Any]:
        """Query bridge runtime status (port, pid, system_count, recent_events)."""
        return self.call_action("get_status", {})

    def log_event(self, message: str, level: str = "INFO", log_path: Optional[str] = None) -> Dict[str, Any]:
        """Record a progress event on the bridge and optionally append to a log file."""
        params: Dict[str, Any] = {"message": message, "level": level}
        if log_path:
            params["log_path"] = log_path
        return self.call_action("log_event", params)

    def close_spaceclaim(self, system_name: Optional[str] = None) -> Dict[str, Any]:
        """Gracefully exit SpaceClaim Geometry container(s) if open."""
        params: Dict[str, Any] = {}
        if system_name:
            params["system_name"] = system_name
        return self.call_action("close_spaceclaim", params)

    def close_project(self, save_before_close: bool = True, wbpj_path: Optional[str] = None) -> Dict[str, Any]:
        """Save (if requested) and gracefully close open Mechanical databases."""
        params: Dict[str, Any] = {"save_before_close": save_before_close}
        if wbpj_path:
            params["wbpj_path"] = wbpj_path
        return self.call_action("close_project", params)

    def shutdown(self, save_before_close: bool = False, wbpj_path: Optional[str] = None) -> Dict[str, Any]:
        """Gracefully shut down the Workbench bridge server."""
        params: Dict[str, Any] = {"save_before_close": save_before_close}
        if wbpj_path:
            params["wbpj_path"] = wbpj_path
        return self.call_action("shutdown", params)

    def hud_status(self, text: str = "", bg_rgb: Optional[List[int]] = None, run_dir: Optional[str] = None) -> Dict[str, Any]:
        """Update Bridge HUD status text/color and register active run_dir."""
        params: Dict[str, Any] = {"text": text}
        if bg_rgb is not None:
            params["bg_rgb"] = list(bg_rgb)
        if run_dir is not None:
            params["run_dir"] = run_dir
        return self.call_action("hud_status", params)

    def hud_continue_click(self, run_dir: Optional[str] = None) -> Dict[str, Any]:
        """Trigger the exact same Continue handler as clicking the Bridge HUD button."""
        params: Dict[str, Any] = {}
        if run_dir is not None:
            params["run_dir"] = run_dir
        return self.call_action("hud_continue_click", params)

    def set_human_hold(self, held: bool = True) -> Dict[str, Any]:
        """Toggle Human Exclusive Hold (Pause AI queue dispatch while keeping ping responsive)."""
        return self.call_action("set_human_hold", {"held": bool(held)})


def get_llm_tool_schemas() -> List[Dict[str, Any]]:
    """OpenAI / MCP compatible JSON tool definitions for direct LLM Agent integration."""
    return [
        {
            "type": "function",
            "function": {
                "name": "inspect_project",
                "description": "在执行任何写操作前必须优先调用：读取当前 Workbench 所有系统、单元格状态和材料列表。",
                "parameters": {"type": "object", "properties": {}},
            },
        },
        {
            "type": "function",
            "function": {
                "name": "create_static_structural",
                "description": "在 Workbench 中创建静力学分析系统并开启 Named Selection 自动导入。",
                "parameters": {
                    "type": "object",
                    "properties": {"display_name": {"type": "string", "default": "AI_Human_Structural"}},
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "ed_upsert_material",
                "description": "在 Engineering Data 中创建或覆写温变封装材料（含 Density、Tref、温变 E/nu 与温变 Secant CTE）。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "material_name": {"type": "string"},
                        "density_kg_m3": {"type": "number"},
                        "tref_c": {"type": "number"},
                        "temps_c": {"type": "array", "items": {"type": "number"}},
                        "youngs_modulus_pa": {"type": "array", "items": {"type": "number"}},
                        "poissons_ratio": {"type": "array", "items": {"type": "number"}},
                        "secant_cte_per_c": {"type": "array", "items": {"type": "number"}},
                        "system_name": {"type": "string"},
                    },
                    "required": [
                        "material_name",
                        "density_kg_m3",
                        "tref_c",
                        "temps_c",
                        "youngs_modulus_pa",
                        "poissons_ratio",
                        "secant_cte_per_c",
                    ],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "ed_set_cte_point",
                "description": "仅修改指定材料 Secant CTE 温变表中某一温度点的值（1/℃），保持其余列不变并强制只读回对。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "material_name": {"type": "string"},
                        "temp_c": {"type": "number"},
                        "cte_per_c": {"type": "number"},
                        "system_name": {"type": "string"},
                    },
                    "required": ["material_name", "temp_c", "cte_per_c"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "build_parametric_sip_1q",
                "description": "在 SpaceClaim V20 中生成 1/4 对称多层 SIP 封装几何（Substrate/Die/EMC）及 4 个标准命名面。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "system_name": {"type": "string"},
                        "half_pkg_x_mm": {"type": "number", "default": 5.5},
                        "half_pkg_y_mm": {"type": "number", "default": 5.75},
                        "substrate_thk_mm": {"type": "number", "default": 0.14},
                        "die_half_x_mm": {"type": "number", "default": 4.241},
                        "die_half_y_mm": {"type": "number", "default": 4.247},
                        "die_thk_mm": {"type": "number", "default": 0.22},
                        "total_thk_mm": {"type": "number", "default": 0.68},
                    },
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "run_mech_slot",
                "description": "在目标系统 Mechanical 中执行模块化槽位脚本并通过临时 JSON 文件获取结构化回执。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "slot_name": {"type": "string"},
                        "script_code": {"type": "string"},
                        "system_name": {"type": "string"},
                        "refresh_model": {"type": "boolean", "default": False},
                    },
                    "required": ["slot_name", "script_code"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "build_demo_beam_in_spaceclaim",
                "description": "以交互式前台模式打开 SpaceClaim，自动构建悬臂梁并标记固定端 NS_FixedFace 与加载端 NS_LoadFace。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "length_mm": {"type": "number", "default": 100.0},
                        "width_mm": {"type": "number", "default": 20.0},
                        "height_mm": {"type": "number", "default": 10.0},
                    },
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "setup_and_solve_beam",
                "description": "自动同步上游材料/几何改动、打开前台 Mechanical、赋予指定材料、划分网格、施加载荷求解并返回最大变形与等效应力。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "material_name": {"type": "string"},
                        "mesh_size_mm": {"type": "number", "default": 5.0},
                        "force_z_newton": {"type": "number", "default": -1000.0},
                    },
                    "required": ["material_name"],
                },
            },
        },
    ]
