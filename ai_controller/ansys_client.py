#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
External Python 3 SDK / Toolset Client for Ansys 2020 R2 Bridge (Hardened v2)
Zero third-party dependencies required (uses standard library socket + json).
Features:
- Coordinated client/server tiered timeouts (prevents premature 600s solver drops)
- Socket timeout & OS connection errors unified into AnsysBridgeError
- Strict request/response ID correlation & multi-packet newline framing
- Optional shared-secret token authentication (ANSYS_BRIDGE_TOKEN)
"""

from __future__ import annotations

import json
import os
import socket
import uuid
from typing import Any, Dict, List, Optional


class AnsysBridgeError(RuntimeError):
    """Raised on network, timeout, auth, or Ansys UI-thread / subprocess execution errors."""

    def __init__(self, message: str, remote_traceback: str = "") -> None:
        super().__init__(message)
        self.remote_traceback = remote_traceback


class Ansys2020BridgeClient:
    """
    Client for the non-blocking Ansys Workbench 2020 R2 IronPython TCP Bridge.
    Every public method corresponds 1-to-1 to an LLM Function-Calling / MCP atomic tool.
    """

    def __init__(
        self,
        host: str = "127.0.0.1",
        port: int = 18080,
        default_timeout: float = 180.0,
        auth_token: Optional[str] = None,
    ) -> None:
        self.host = host
        self.port = port
        self.default_timeout = default_timeout
        self.auth_token = auth_token if auth_token is not None else os.environ.get("ANSYS_BRIDGE_TOKEN", "")

    def call_action(
        self,
        action: str,
        params: Optional[Dict[str, Any]] = None,
        timeout_sec: Optional[float] = None,
    ) -> Dict[str, Any]:
        eff_timeout = float(timeout_sec if timeout_sec is not None else self.default_timeout)
        req_id = uuid.uuid4().hex[:12]
        payload: Dict[str, Any] = {
            "id": req_id,
            "action": action,
            "params": params or {},
            "timeout_ms": int(eff_timeout * 1000),
        }
        if self.auth_token:
            payload["token"] = self.auth_token

        raw_req = (json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8")

        # Add a small 5-second grace margin on client socket over server WaitOne timeout
        sock_timeout = eff_timeout + 5.0
        buf = bytearray()
        try:
            with socket.create_connection((self.host, self.port), timeout=min(15.0, sock_timeout)) as sock:
                sock.settimeout(sock_timeout)
                sock.sendall(raw_req)

                while True:
                    chunk = sock.recv(65536)
                    if not chunk:
                        break
                    nl_pos = chunk.find(b"\n")
                    if nl_pos != -1:
                        buf.extend(chunk[:nl_pos])
                        break
                    buf.extend(chunk)
        except socket.timeout as exc:
            raise AnsysBridgeError(
                f"Action '{action}' timed out after {eff_timeout:.1f}s waiting for Ansys ({self.host}:{self.port})."
            ) from exc
        except OSError as exc:
            raise AnsysBridgeError(
                f"Network error communicating with Ansys Bridge ({self.host}:{self.port}): {exc}"
            ) from exc

        line = buf.decode("utf-8-sig").strip()
        if not line:
            raise AnsysBridgeError(f"Empty response from Ansys Bridge ({self.host}:{self.port}).")

        try:
            resp = json.loads(line)
        except json.JSONDecodeError as exc:
            raise AnsysBridgeError(f"Malformed JSON response from Ansys Bridge: {exc}") from exc

        resp_id = resp.get("id")
        if resp_id is not None and resp_id != req_id:
            raise AnsysBridgeError(f"Protocol correlation mismatch: sent id={req_id}, received id={resp_id}.")

        if not resp.get("ok"):
            raise AnsysBridgeError(
                resp.get("error", "Unknown Ansys Bridge error"),
                remote_traceback=resp.get("traceback", ""),
            )
        return resp.get("data", {})

    # ------------------------------------------------------------------
    # Atomic Tools (Tiered Timeouts + Clean Editor Lifecycle)
    # ------------------------------------------------------------------
    def ping(self) -> Dict[str, Any]:
        """Verify live connection, UI-thread tick count, and editor lock state."""
        return self.call_action("ping", timeout_sec=10.0)

    def inspect_project(self) -> Dict[str, Any]:
        """Read-before-Write: inspect all Workbench systems, cell states, and materials."""
        return self.call_action("inspect_project", timeout_sec=60.0)

    def create_static_structural(self, display_name: str = "AI_Human_Structural") -> Dict[str, Any]:
        """Create a Static Structural system with unrestricted Named Selection import."""
        return self.call_action("create_static_structural", {"display_name": display_name}, timeout_sec=60.0)

    def list_materials(self, system_name: Optional[str] = None) -> Dict[str, Any]:
        """Read live material list in Engineering Data (including manual user edits)."""
        params: Dict[str, Any] = {}
        if system_name:
            params["system_name"] = system_name
        return self.call_action("list_materials", params, timeout_sec=60.0)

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
        return self.call_action("create_isotropic_material", params, timeout_sec=60.0)

    def build_demo_beam_in_spaceclaim(
        self,
        length_mm: float = 100.0,
        width_mm: float = 20.0,
        height_mm: float = 10.0,
        keep_open: bool = True,
        system_name: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Open SpaceClaim GUI interactively and build a parameterized cantilever beam."""
        params: Dict[str, Any] = {
            "length_mm": length_mm,
            "width_mm": width_mm,
            "height_mm": height_mm,
            "keep_open": keep_open,
        }
        if system_name:
            params["system_name"] = system_name
        return self.call_action("build_demo_beam_in_spaceclaim", params, timeout_sec=300.0)

    def close_spaceclaim(self, system_name: Optional[str] = None) -> Dict[str, Any]:
        """Explicitly save & exit SpaceClaim to release Geometry cell lock before Refresh."""
        params: Dict[str, Any] = {}
        if system_name:
            params["system_name"] = system_name
        return self.call_action("close_spaceclaim", params, timeout_sec=120.0)

    def sync_and_open_mechanical(self, system_name: Optional[str] = None) -> Dict[str, Any]:
        """Release upstream SpaceClaim lock, refresh Model cell, and open Mechanical GUI."""
        params: Dict[str, Any] = {}
        if system_name:
            params["system_name"] = system_name
        return self.call_action("sync_and_open_mechanical", params, timeout_sec=360.0)

    def inspect_mechanical(self, system_name: Optional[str] = None) -> Dict[str, Any]:
        """Inspect bodies, assigned materials, and Named Selections inside Mechanical."""
        params: Dict[str, Any] = {}
        if system_name:
            params["system_name"] = system_name
        return self.call_action("inspect_mechanical", params, timeout_sec=60.0)

    def setup_and_solve_beam(
        self,
        material_name: str = "Structural Steel",
        mesh_size_mm: float = 5.0,
        force_z_newton: float = -1000.0,
        fixed_ns_name: str = "NS_FixedFace",
        load_ns_name: str = "NS_LoadFace",
        force_refresh: bool = False,
        solve_timeout_sec: float = 1800.0,
        system_name: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Assign material, generate mesh, apply BCs, solve, and return max deformation & stress.
        Reuses the already-open Mechanical session without restart unless upstream changed.
        """
        params: Dict[str, Any] = {
            "material_name": material_name,
            "mesh_size_mm": mesh_size_mm,
            "force_z_newton": force_z_newton,
            "fixed_ns_name": fixed_ns_name,
            "load_ns_name": load_ns_name,
            "force_refresh": force_refresh,
        }
        if system_name:
            params["system_name"] = system_name
        return self.call_action("setup_and_solve_beam", params, timeout_sec=solve_timeout_sec)

    def save_project(self, file_path: Optional[str] = None) -> Dict[str, Any]:
        """Save the active Workbench project (.wbpj) as a checkpoint."""
        params: Dict[str, Any] = {}
        if file_path:
            params["file_path"] = file_path
        return self.call_action("save_project", params, timeout_sec=120.0)

    def exec_custom_script(
        self,
        target: str,
        code: str,
        system_name: Optional[str] = None,
        timeout_sec: float = 300.0,
    ) -> Dict[str, Any]:
        """Execute custom IronPython code (requires ANSYS_ALLOW_CUSTOM_EXEC=1 on server)."""
        params: Dict[str, Any] = {"target": target, "code": code}
        if system_name:
            params["system_name"] = system_name
        return self.call_action("exec_custom_script", params, timeout_sec=timeout_sec)


def get_llm_tool_schemas() -> List[Dict[str, Any]]:
    """OpenAI / MCP compatible JSON tool definitions for direct LLM Agent integration."""
    return [
        {
            "type": "function",
            "function": {
                "name": "inspect_project",
                "description": "在执行任何写操作前必须优先调用：读取当前 Workbench 所有系统、单元格状态、编辑器打开状态和材料列表，感知用户手动 GUI 修改。",
                "parameters": {"type": "object", "properties": {}},
            },
        },
        {
            "type": "function",
            "function": {
                "name": "create_static_structural",
                "description": "在 Workbench 中创建静力学分析系统并开启 Named Selection 无前缀限制导入。",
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
                        "keep_open": {"type": "boolean", "default": True},
                    },
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "sync_and_open_mechanical",
                "description": "安全释放上游 SpaceClaim 编辑锁，执行 Model.Refresh() 合并人工改过的材料/几何，并打开前台 Mechanical。",
                "parameters": {
                    "type": "object",
                    "properties": {"system_name": {"type": "string"}},
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "setup_and_solve_beam",
                "description": "在当前打开的 Mechanical 中零重启幂等赋予指定材料、划分网格、施加载荷求解并返回最大变形与等效应力。",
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
