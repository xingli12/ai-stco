#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
External Python 3 SDK / Toolset Client for Ansys 2020 R2 Bridge
Zero third-party dependencies required (uses standard library socket + json).
Can run on the same Windows workstation OR remotely from macOS / Linux / Cloud AI Agent.
"""

from __future__ import annotations

import json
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

    def __init__(self, host: str = "127.0.0.1", port: int = 18080, timeout: float = 600.0) -> None:
        self.host = host
        self.port = port
        self.timeout = timeout

    def call_action(self, action: str, params: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        req_id = uuid.uuid4().hex[:8]
        payload = {
            "id": req_id,
            "action": action,
            "params": params or {},
        }
        raw_req = (json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8")

        with socket.create_connection((self.host, self.port), timeout=self.timeout) as sock:
            sock.settimeout(self.timeout)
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
    # Atomic Tools (Designed for Read-before-Write Human-AI Co-building)
    # ------------------------------------------------------------------
    def ping(self) -> Dict[str, Any]:
        """Verify connection to running Ansys Workbench 2020 R2 GUI session."""
        return self.call_action("ping")

    def inspect_project(self) -> Dict[str, Any]:
        """Read-before-Write: inspect all Workbench systems, cell states, and materials."""
        return self.call_action("inspect_project")

    def create_static_structural(self, display_name: str = "AI_Human_Structural") -> Dict[str, Any]:
        """Create a Static Structural system with Named Selection import enabled."""
        return self.call_action("create_static_structural", {"display_name": display_name})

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
        """Create an isotropic linear elastic material in Engineering Data."""
        params: Dict[str, Any] = {
            "material_name": material_name,
            "density_kg_m3": density_kg_m3,
            "youngs_modulus_pa": youngs_modulus_pa,
            "poissons_ratio": poissons_ratio,
        }
        if system_name:
            params["system_name"] = system_name
        return self.call_action("create_isotropic_material", params)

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


def get_llm_tool_schemas() -> List[Dict[str, Any]]:
    """OpenAI / MCP compatible JSON tool definitions for direct LLM Agent integration."""
    return [
        {
            "type": "function",
            "function": {
                "name": "inspect_project",
                "description": "在执行任何写操作前必须优先调用：读取当前 Workbench 所有系统、单元格状态（如 Refresh Required）和材料列表，感知用户手动 GUI 修改。",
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
                        "material_name": {"type": "string", "description": "Engineering Data 中存在的材料名称"},
                        "mesh_size_mm": {"type": "number", "default": 5.0},
                        "force_z_newton": {"type": "number", "default": -1000.0},
                    },
                    "required": ["material_name"],
                },
            },
        },
    ]
