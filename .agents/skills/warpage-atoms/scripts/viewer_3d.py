#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Offline WebGL Interactive 3D Warpage Contour HTML & VTK (.vtu) Exporter (viewer_3d.py).
Zero external dependencies and ZERO external CDN/network fetches:
- Single self-contained HTML file with native WebGL 3D orbit/pan/zoom, real-time GPU deformation
  magnification slider, 1/4-to-full 4-quadrant symmetry mirror toggle, per-body visibility & EMC
  translucent X-ray mode, mesh wireframe overlay, Ansys 9-band contour legend, and node hover probe.
- Standard VTK XML UnstructuredGrid (.vtu) for ParaView / CAE post-processors.
- Pure-stdlib PNG fallback generator for zero-license '--mock' offline testing.
"""

from __future__ import annotations

import json
import math
import os
import struct
import sys
import zlib
from typing import Any, Dict, List, Optional, Sequence


def export_warpage_vtu(mesh_3d: Dict[str, Any], out_vtu_path: str) -> str:
    """Write standard ASCII VTK XML UnstructuredGrid (.vtu) with 3D displacements and UZ_um."""
    nodes: Sequence[Sequence[float]] = mesh_3d.get("nodes") or []
    faces: Sequence[Dict[str, Any]] = mesh_3d.get("faces") or []

    n_pts = len(nodes)
    n_cells = len(faces)

    pts_tokens: List[str] = []
    disp_um_tokens: List[str] = []
    disp_mm_tokens: List[str] = []
    uz_tokens: List[str] = []

    for nd in nodes:
        x, y, z = float(nd[0]), float(nd[1]), float(nd[2])
        ux, uy, uz = float(nd[3]), float(nd[4]), float(nd[5])
        pts_tokens.append(f"{x:.6f} {y:.6f} {z:.6f}")
        disp_um_tokens.append(f"{ux:.6f} {uy:.6f} {uz:.6f}")
        disp_mm_tokens.append(f"{ux * 1e-3:.8f} {uy * 1e-3:.8f} {uz * 1e-3:.8f}")
        uz_tokens.append(f"{uz:.6f}")

    conn_tokens: List[str] = []
    offset_tokens: List[str] = []
    type_tokens: List[str] = []
    body_tokens: List[str] = []
    meas_tokens: List[str] = []

    running_offset = 0
    for fc in faces:
        idxs = [int(i) for i in fc["nodes"]]
        conn_tokens.append(" ".join(str(i) for i in idxs))
        running_offset += len(idxs)
        offset_tokens.append(str(running_offset))
        if len(idxs) == 3:
            vtk_type = 5  # VTK_TRIANGLE
        elif len(idxs) == 4:
            vtk_type = 9  # VTK_QUAD
        else:
            vtk_type = 7  # VTK_POLYGON
        type_tokens.append(str(vtk_type))
        body_tokens.append(str(int(fc.get("body_idx", 0))))
        meas_tokens.append(str(int(fc.get("on_measure", 0))))

    xml_lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<VTKFile type="UnstructuredGrid" version="0.1" byte_order="LittleEndian">',
        "  <UnstructuredGrid>",
        f'    <Piece NumberOfPoints="{n_pts}" NumberOfCells="{n_cells}">',
        '      <PointData Scalars="UZ_um" Vectors="Displacement_mm">',
        '        <DataArray type="Float32" Name="UZ_um" format="ascii">',
        "          " + " ".join(uz_tokens),
        "        </DataArray>",
        '        <DataArray type="Float32" Name="Displacement_um" NumberOfComponents="3" format="ascii">',
        "          " + " ".join(disp_um_tokens),
        "        </DataArray>",
        '        <DataArray type="Float32" Name="Displacement_mm" NumberOfComponents="3" format="ascii">',
        "          " + " ".join(disp_mm_tokens),
        "        </DataArray>",
        "      </PointData>",
        "      <CellData>",
        '        <DataArray type="Int32" Name="BodyIndex" format="ascii">',
        "          " + " ".join(body_tokens),
        "        </DataArray>",
        '        <DataArray type="Int32" Name="OnMeasureSurface" format="ascii">',
        "          " + " ".join(meas_tokens),
        "        </DataArray>",
        "      </CellData>",
        "      <Points>",
        '        <DataArray type="Float32" NumberOfComponents="3" format="ascii">',
        "          " + " ".join(pts_tokens),
        "        </DataArray>",
        "      </Points>",
        "      <Cells>",
        '        <DataArray type="Int32" Name="connectivity" format="ascii">',
        "          " + " ".join(conn_tokens),
        "        </DataArray>",
        '        <DataArray type="Int32" Name="offsets" format="ascii">',
        "          " + " ".join(offset_tokens),
        "        </DataArray>",
        '        <DataArray type="UInt8" Name="types" format="ascii">',
        "          " + " ".join(type_tokens),
        "        </DataArray>",
        "      </Cells>",
        "    </Piece>",
        "  </UnstructuredGrid>",
        "</VTKFile>",
    ]

    parent = os.path.dirname(out_vtu_path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    with open(out_vtu_path, "w", encoding="utf-8") as f:
        f.write("\n".join(xml_lines) + "\n")
    return out_vtu_path


def write_mock_contour_png(out_png_path: str, width: int = 320, height: int = 220, seed_shift: float = 0.0) -> str:
    """Write a valid zero-dependency RGB contour PNG for offline --mock workflow verification."""
    parent = os.path.dirname(out_png_path)
    if parent:
        os.makedirs(parent, exist_ok=True)

    raw_rows = bytearray()
    cx, cy = width * 0.5, height * 0.5
    rmax = math.hypot(cx, cy)
    for y in range(height):
        raw_rows.append(0)  # Filter type 0
        for x in range(width):
            if 28 <= x <= width - 28 and 22 <= y <= height - 22:
                t = min(1.0, max(0.0, math.hypot(x - cx, y - cy) / (0.72 * rmax) + seed_shift))
                # 9-band Ansys rainbow approximation
                b_idx = min(8, int(t * 9.0))
                tn = b_idx / 8.0
                r = int(255 * min(1.0, max(0.0, 1.5 - abs(4.0 * tn - 3.0))))
                g = int(255 * min(1.0, max(0.0, 1.5 - abs(4.0 * tn - 2.0))))
                b = int(255 * min(1.0, max(0.0, 1.5 - abs(4.0 * tn - 1.0))))
                raw_rows.extend((r, g, b))
            else:
                raw_rows.extend((246, 248, 252))

    def _chunk(tag: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(tag + data) & 0xFFFFFFFF
        return struct.pack("!I", len(data)) + tag + data + struct.pack("!I", crc)

    ihdr = struct.pack("!IIBBBBB", width, height, 8, 2, 0, 0, 0)
    compressed = zlib.compress(bytes(raw_rows), level=6)
    png_bytes = b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", compressed) + _chunk(b"IEND", b"")
    with open(out_png_path, "wb") as f:
        f.write(png_bytes)
    return out_png_path


def build_mock_mesh_3d(plan: Dict[str, Any], surface_nodes: Sequence[Sequence[float]]) -> Dict[str, Any]:
    """Build a multi-body 3D hexahedral boundary mesh from mock surface grid for offline testing."""
    geom = plan.get("geometry") or {}
    quarter_sym = bool(geom.get("quarter_symmetry", True))
    p_params = geom.get("parametric_params") or {}
    sub_thk = float(p_params.get("substrate_thk_mm", 0.14))
    tot_thk = float(p_params.get("total_thk_mm", 0.68))

    # Build top & bottom grid from surface_nodes (assumed (nx+1) x (ny+1) grid)
    n_surf = len(surface_nodes)
    side = max(2, int(round(math.sqrt(n_surf))))
    nodes_3d: List[List[float]] = []
    faces_3d: List[Dict[str, Any]] = []

    if side * side == n_surf:
        # Layer 0: z = 0 (bottom), Layer 1: z = sub_thk, Layer 2: z = tot_thk
        z_levels = [0.0, sub_thk, tot_thk]
        for zl in z_levels:
            for pt in surface_nodes:
                x, y, uz = float(pt[0]), float(pt[1]), float(pt[3])
                nodes_3d.append([round(x, 5), round(y, 5), round(zl, 5), 0.0, 0.0, round(uz, 5)])

        def _idx(layer: int, ix: int, iy: int) -> int:
            return layer * n_surf + ix * side + iy

        msurf = str((plan.get("metrology") or {}).get("measure_surface", "bottom")).lower()
        for ix in range(side - 1):
            for iy in range(side - 1):
                # Bottom face (Substrate, body_idx=0)
                faces_3d.append({
                    "body_idx": 0,
                    "nodes": [_idx(0, ix, iy), _idx(0, ix, iy + 1), _idx(0, ix + 1, iy + 1), _idx(0, ix + 1, iy)],
                    "on_measure": 1 if msurf == "bottom" else 0,
                })
                # Top face (EMC, body_idx=2)
                faces_3d.append({
                    "body_idx": 2,
                    "nodes": [_idx(2, ix, iy), _idx(2, ix + 1, iy), _idx(2, ix + 1, iy + 1), _idx(2, ix, iy + 1)],
                    "on_measure": 1 if msurf == "top" else 0,
                })
    else:
        for pt in surface_nodes:
            nodes_3d.append([float(pt[0]), float(pt[1]), float(pt[2]), 0.0, 0.0, float(pt[3])])
        if len(nodes_3d) >= 3:
            faces_3d.append({"body_idx": 0, "nodes": [0, 1, 2], "on_measure": 1})

    return {
        "quarter_symmetry": quarter_sym,
        "measure_surface": str((plan.get("metrology") or {}).get("measure_surface", "bottom")).lower(),
        "bodies": ["Substrate", "Die", "EMC"],
        "nodes": nodes_3d,
        "faces": faces_3d,
    }


_HTML_TEMPLATE = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>Ansys Warpage 3D Interactive Viewer — __TITLE__</title>
<style>
  :root {
    --bg-top: #dce6f2;
    --bg-bot: #f7f9fc;
    --panel-bg: rgba(255, 255, 255, 0.92);
    --border: #cbd5e1;
    --text: #0f172a;
    --muted: #475569;
    --accent: #0284c7;
  }
  * { box-sizing: border-box; margin: 0; padding: 0; }
  body {
    width: 100vw; height: 100vh; overflow: hidden;
    font-family: "Segoe UI", "Microsoft YaHei UI", system-ui, sans-serif;
    color: var(--text);
    background: linear-gradient(180deg, var(--bg-top) 0%, var(--bg-bot) 100%);
    user-select: none;
  }
  #glCanvas { width: 100%; height: 100%; display: block; cursor: grab; }
  #glCanvas:active { cursor: grabbing; }

  .hud-card {
    position: fixed;
    background: var(--panel-bg);
    border: 1px solid var(--border);
    border-radius: 10px;
    box-shadow: 0 6px 20px rgba(15, 23, 42, 0.08);
    backdrop-filter: blur(8px);
    padding: 12px 14px;
    font-size: 12.5px;
  }
  #legendCard { top: 16px; left: 16px; width: 255px; }
  #controlsCard { top: 16px; right: 16px; width: 290px; max-height: calc(100vh - 32px); overflow-y: auto; }
  #helpBar {
    bottom: 14px; left: 50%; transform: translateX(-50%);
    padding: 7px 16px; border-radius: 999px; font-size: 12px; color: var(--muted);
  }
  #probeTooltip {
    position: fixed; display: none; pointer-events: none;
    background: rgba(15, 23, 42, 0.9); color: #f8fafc;
    padding: 6px 10px; border-radius: 6px; font-size: 11.5px; line-height: 1.45;
    box-shadow: 0 4px 12px rgba(0,0,0,0.22); z-index: 20;
  }
  #triadCanvas {
    position: fixed; right: 20px; bottom: 52px;
    width: 116px; height: 116px;
    pointer-events: none;
    z-index: 10;
  }
  #markersLayer {
    position: fixed; inset: 0;
    pointer-events: none;
    z-index: 12;
    overflow: hidden;
  }
  .ext-marker {
    position: absolute; left: 0; top: 0;
    display: none;
    transform: translate(-50%, -50%);
  }
  .ext-dot {
    width: 7px; height: 7px;
    background: #ffffff;
    border: 1.5px solid #0f172a;
    box-shadow: 0 0 3px rgba(0, 0, 0, 0.45);
  }
  .ext-flag {
    position: absolute;
    top: 50%;
    transform: translateY(-50%);
    height: 22px;
    line-height: 20px;
    padding: 0 8px;
    color: #ffffff;
    font-size: 11.5px;
    font-weight: 700;
    font-family: "Segoe UI", Consolas, monospace;
    white-space: nowrap;
    border: 1px solid rgba(0, 0, 0, 0.45);
    border-radius: 3px;
    box-shadow: 0 2px 6px rgba(15, 23, 42, 0.28);
  }
  .ext-flag.max-bg { background: #dc2626; }
  .ext-flag.min-bg { background: #1d4ed8; }
  /* Flag placed to the LEFT of node dot, arrow pointing right into dot */
  .ext-flag.place-left {
    right: 12px;
  }
  .ext-flag.place-left::after {
    content: "";
    position: absolute;
    right: -7px; top: 50%; transform: translateY(-50%);
    border-width: 6px 0 6px 7px;
    border-style: solid;
  }
  .ext-flag.max-bg.place-left::after { border-color: transparent transparent transparent #dc2626; }
  .ext-flag.min-bg.place-left::after { border-color: transparent transparent transparent #1d4ed8; }
  /* Flag placed to the RIGHT of node dot, arrow pointing left into dot */
  .ext-flag.place-right {
    left: 12px;
  }
  .ext-flag.place-right::after {
    content: "";
    position: absolute;
    left: -7px; top: 50%; transform: translateY(-50%);
    border-width: 6px 7px 6px 0;
    border-style: solid;
  }
  .ext-flag.max-bg.place-right::after { border-color: transparent #dc2626 transparent transparent; }
  .ext-flag.min-bg.place-right::after { border-color: transparent #1d4ed8 transparent transparent; }
  h1 { font-size: 13.5px; font-weight: 700; margin-bottom: 4px; color: #0369a1; }
  .meta-line { font-size: 11.5px; color: var(--muted); margin-bottom: 2px; }
  .kpi-grid {
    display: grid; grid-template-columns: 1fr 1fr; gap: 6px;
    margin: 8px 0 10px; padding: 7px; background: #f1f5f9; border-radius: 6px;
  }
  .kpi-item b { display: block; font-size: 13px; color: #0f172a; }
  .kpi-item span { font-size: 10.5px; color: var(--muted); }

  .colorbar-wrap { display: flex; align-items: stretch; gap: 8px; margin-top: 6px; }
  .colorbar-bands {
    width: 22px; height: 198px; border: 1px solid #64748b; border-radius: 3px;
    display: flex; flex-direction: column; overflow: hidden;
  }
  .colorbar-bands div { flex: 1; }
  .colorbar-ticks {
    height: 198px; display: flex; flex-direction: column; justify-content: space-between;
    font-family: Consolas, monospace; font-size: 11px; color: #1e293b;
  }

  .ctrl-group { margin-bottom: 11px; }
  .ctrl-group:last-child { margin-bottom: 0; }
  .ctrl-title { font-weight: 600; font-size: 12px; margin-bottom: 5px; color: #1e293b; display: flex; justify-content: space-between; }
  .btn-row { display: flex; flex-wrap: wrap; gap: 5px; }
  button {
    border: 1px solid #cbd5e1; background: #ffffff; color: #1e293b;
    padding: 4px 9px; border-radius: 6px; font-size: 11.5px; cursor: pointer;
    transition: all 0.12s;
  }
  button:hover { border-color: var(--accent); color: var(--accent); background: #f0f9ff; }
  select, input[type="range"] { width: 100%; }
  select {
    padding: 4px 6px; border-radius: 6px; border: 1px solid #cbd5e1;
    background: #fff; font-size: 12px;
  }
  .chk-row { display: flex; align-items: center; gap: 6px; margin: 4px 0; font-size: 12px; cursor: pointer; }
  .body-pills { display: flex; flex-wrap: wrap; gap: 8px; }
</style>
</head>
<body>
<canvas id="glCanvas"></canvas>

<div id="legendCard" class="hud-card">
  <h1 id="caseTitle">Directional Deformation (Z)</h1>
  <div class="meta-line" id="tempLine"></div>
  <div class="meta-line" id="meshLine"></div>
  <div class="kpi-grid">
    <div class="kpi-item"><span>UZ 极差 (主口径)</span><b id="kpiRange">--</b></div>
    <div class="kpi-item"><span>Signed Bow</span><b id="kpiBow">--</b></div>
  </div>
  <div id="cbTitle" style="font-weight:600;font-size:11.5px;margin-bottom:2px;">UZ Contour (μm) · 全模型诊断参考</div>
  <div id="cbScopeNote" style="font-size:10px;color:#64748b;margin-bottom:4px;">图例为全模型极值；主口径以上方单测量面 KPI 为准</div>
  <div class="colorbar-wrap">
    <div class="colorbar-bands" id="colorBands"></div>
    <div class="colorbar-ticks" id="colorTicks"></div>
  </div>
</div>

<div id="controlsCard" class="hud-card">
  <div class="ctrl-group">
    <div class="ctrl-title"><span>标准视角 (Camera Views)</span></div>
    <div class="btn-row">
      <button onclick="setPresetView('iso')">Iso 等轴</button>
      <button onclick="setPresetView('top')">Top 俯视</button>
      <button onclick="setPresetView('bottom')">Bottom 仰视</button>
      <button onclick="setPresetView('front')">Front 正视</button>
      <button onclick="setPresetView('side')">Side 侧视</button>
      <button onclick="fitCamera()">Fit 重置</button>
    </div>
  </div>

  <div class="ctrl-group">
    <div class="ctrl-title">
      <span>变形放大倍率 (Result Scale)</span>
      <span id="scaleLabel" style="color:#0284c7;font-family:Consolas,monospace;">Auto</span>
    </div>
    <input type="range" id="scaleSlider" min="0" max="200" step="1" value="35" />
    <div class="btn-row" style="margin-top:5px;">
      <button onclick="setScale(0)">0× 未变形</button>
      <button onclick="setScale(1)">1× 真实</button>
      <button onclick="setAutoScale()">Auto 推荐</button>
      <button onclick="setScale(100)">100×</button>
    </div>
  </div>

  <div class="ctrl-group" id="explodeGroup">
    <div class="ctrl-title">
      <span>爆炸图展开 (Exploded View)</span>
      <span id="explodeLabel" style="color:#0284c7;font-family:Consolas,monospace;">0%</span>
    </div>
    <input type="range" id="explodeSlider" min="0" max="200" step="1" value="0" />
    <div class="btn-row" style="margin-top:5px;">
      <button onclick="setExplode(0)">合体 0%</button>
      <button onclick="setExplode(60)">爆炸 60%</button>
      <button onclick="setExplode(120)">展开 120%</button>
    </div>
  </div>

  <div class="ctrl-group">
    <div class="ctrl-title"><span>显示范围与对称 (Scope & Symmetry)</span></div>
    <select id="scopeSelect" onchange="rebuildBuffers()">
      <option value="all">整包 3D 实体 (All Package Bodies)</option>
      <option value="measure">仅测量面 (Measure Surface Only)</option>
    </select>
    <label class="chk-row" id="mirrorWrap">
      <input type="checkbox" id="mirrorFull" onchange="rebuildBuffers()" checked />
      <span>1/4 对称镜像还原整颗封装 (4 象限)</span>
    </label>
    <label class="chk-row">
      <input type="checkbox" id="wireframeToggle" onchange="requestRender()" checked />
      <span>显示有限元网格边线 (Mesh Edges)</span>
    </label>
    <label class="chk-row">
      <input type="checkbox" id="discreteBands" onchange="updateLegend();requestRender()" checked />
      <span>Ansys 9 段离散等值色带</span>
    </label>
    <label class="chk-row">
      <input type="checkbox" id="axesToggle" onchange="requestRender()" checked />
      <span>显示 X/Y/Z 坐标轴参考 (Origin Axes)</span>
    </label>
    <label class="chk-row">
      <input type="checkbox" id="extremaToggle" onchange="requestRender()" checked />
      <span>标注 Max / Min 极值点位 (Mechanical 标签)</span>
    </label>
  </div>

  <div class="ctrl-group">
    <div class="ctrl-title"><span>结构层可见性 (Bodies)</span></div>
    <div id="bodyToggles" class="body-pills"></div>
    <label class="chk-row" style="margin-top:5px;">
      <input type="checkbox" id="emcXray" onchange="requestRender()" />
      <span>塑封体半透明剖视 (EMC X-Ray 透视内部芯片)</span>
    </label>
  </div>
</div>

<div id="markersLayer">
  <div id="maxMarker" class="ext-marker">
    <div class="ext-dot"></div>
    <div id="maxFlag" class="ext-flag max-bg place-right">Max</div>
  </div>
  <div id="minMarker" class="ext-marker">
    <div class="ext-dot"></div>
    <div id="minFlag" class="ext-flag min-bg place-left">Min</div>
  </div>
</div>
<canvas id="triadCanvas" width="232" height="232"></canvas>
<div id="helpBar" class="hud-card">
  鼠标左键拖拽：3D 旋转 (Orbit) &nbsp;|&nbsp; 滚轮：缩放 (Zoom) &nbsp;|&nbsp; 右键 / Shift+左键：平移 (Pan) &nbsp;|&nbsp; 悬停模型：探针读数
</div>
<div id="probeTooltip"></div>

<script>
const MESH_DATA = __MESH_JSON__;
const META_DATA = __META_JSON__;

// 9-band Ansys classic contour palette (low blue -> high red)
const ANSYS_9_COLORS = [
  [0.00, 0.18, 0.85],
  [0.00, 0.48, 0.98],
  [0.00, 0.78, 0.92],
  [0.05, 0.85, 0.52],
  [0.25, 0.90, 0.15],
  [0.72, 0.93, 0.05],
  [0.98, 0.78, 0.02],
  [0.98, 0.44, 0.02],
  [0.88, 0.06, 0.06]
];

const canvas = document.getElementById("glCanvas");
const gl = canvas.getContext("webgl", { antialias: true, alpha: false });

const VS_SRC = `
  attribute vec3 aPos;
  attribute vec3 aDispMm;
  attribute vec3 aNormal;
  attribute float aUzUm;
  uniform mat4 uMVP;
  uniform mat4 uModel;
  uniform float uScale;
  uniform float uExplodeZ;
  varying float vUz;
  varying vec3 vNormal;
  void main() {
    vec3 p = aPos + aDispMm * uScale + vec3(0.0, 0.0, uExplodeZ);
    gl_Position = uMVP * vec4(p, 1.0);
    vUz = aUzUm;
    vNormal = mat3(uModel[0].xyz, uModel[1].xyz, uModel[2].xyz) * aNormal;
  }
`;

const FS_SRC = `
  precision mediump float;
  varying float vUz;
  varying vec3 vNormal;
  uniform float uMinUz;
  uniform float uMaxUz;
  uniform float uAlpha;
  uniform int uDiscrete;
  uniform int uIsWire;

  vec3 bandColor(int idx) {
    if (idx <= 0) return vec3(0.00, 0.18, 0.85);
    if (idx == 1) return vec3(0.00, 0.48, 0.98);
    if (idx == 2) return vec3(0.00, 0.78, 0.92);
    if (idx == 3) return vec3(0.05, 0.85, 0.52);
    if (idx == 4) return vec3(0.25, 0.90, 0.15);
    if (idx == 5) return vec3(0.72, 0.93, 0.05);
    if (idx == 6) return vec3(0.98, 0.78, 0.02);
    if (idx == 7) return vec3(0.98, 0.44, 0.02);
    return vec3(0.88, 0.06, 0.06);
  }

  vec3 mapContour(float t) {
    float tc = clamp(t, 0.0, 1.0);
    if (uDiscrete == 1) {
      int b = int(floor(tc * 8.999));
      return bandColor(b);
    }
    float pos = tc * 8.0;
    int i0 = int(floor(pos));
    float f = pos - float(i0);
    return mix(bandColor(i0), bandColor(i0 + 1), f);
  }

  void main() {
    if (uIsWire == 1) {
      gl_FragColor = vec4(0.12, 0.16, 0.22, 0.55);
      return;
    }
    if (uIsWire == 2) {
      gl_FragColor = vec4(0.88, 0.15, 0.15, 0.95);
      return;
    }
    if (uIsWire == 3) {
      gl_FragColor = vec4(0.10, 0.65, 0.25, 0.95);
      return;
    }
    if (uIsWire == 4) {
      gl_FragColor = vec4(0.10, 0.40, 0.92, 0.95);
      return;
    }
    float span = max(uMaxUz - uMinUz, 1e-6);
    float t = (vUz - uMinUz) / span;
    vec3 baseCol = mapContour(t);
    vec3 n = normalize(vNormal);
    vec3 lightDir = normalize(vec3(0.45, -0.55, 0.70));
    float diff = abs(dot(n, lightDir));
    float shade = 0.46 + 0.54 * diff;
    gl_FragColor = vec4(baseCol * shade, uAlpha);
  }
`;

function compileShader(type, src) {
  const s = gl.createShader(type);
  gl.shaderSource(s, src);
  gl.compileShader(s);
  return s;
}
const prog = gl.createProgram();
gl.attachShader(prog, compileShader(gl.VERTEX_SHADER, VS_SRC));
gl.attachShader(prog, compileShader(gl.FRAGMENT_SHADER, FS_SRC));
gl.linkProgram(prog);
gl.useProgram(prog);

const loc = {
  aPos: gl.getAttribLocation(prog, "aPos"),
  aDispMm: gl.getAttribLocation(prog, "aDispMm"),
  aNormal: gl.getAttribLocation(prog, "aNormal"),
  aUzUm: gl.getAttribLocation(prog, "aUzUm"),
  uMVP: gl.getUniformLocation(prog, "uMVP"),
  uModel: gl.getUniformLocation(prog, "uModel"),
  uScale: gl.getUniformLocation(prog, "uScale"),
  uExplodeZ: gl.getUniformLocation(prog, "uExplodeZ"),
  uMinUz: gl.getUniformLocation(prog, "uMinUz"),
  uMaxUz: gl.getUniformLocation(prog, "uMaxUz"),
  uAlpha: gl.getUniformLocation(prog, "uAlpha"),
  uDiscrete: gl.getUniformLocation(prog, "uDiscrete"),
  uIsWire: gl.getUniformLocation(prog, "uIsWire")
};

let bodyVisible = (MESH_DATA.bodies || ["Substrate", "Die", "EMC"]).map(() => true);
let bodyExplodeOffsetZ = (MESH_DATA.bodies || ["Substrate", "Die", "EMC"]).map(() => 0.0);
let bodyCenteredRank = (MESH_DATA.bodies || ["Substrate", "Die", "EMC"]).map(() => 0.0);
let drawGroups = []; // {isEmc, triBuf, wireBuf, triCount, wireCount}
let originAxesBuf = null;
let activeProbeNodes = []; // [{x, y, z, dx, dy, dz, uz, id, body}]
let curMinUz = META_DATA.uz_min_um || 0;
let curMaxUz = META_DATA.uz_max_um || 1;
let bboxCenter = [0, 0, 0];
let bboxRadius = 8.0;

let cam = {
  azimuth: -0.78,
  elevation: 0.62,
  distance: 18.0,
  panX: 0.0,
  panY: 0.0
};
let deformScale = 35.0;
let explodePct = 0.0;

function initUI() {
  document.getElementById("caseTitle").textContent = `${META_DATA.case_id || "Warpage"} — DDZ`;
  document.getElementById("tempLine").textContent =
    `Tref ${META_DATA.tref_c ?? 175} ℃ → 工况 ${META_DATA.temp_c ?? "--"} ℃ | 测量面: ${META_DATA.measure_surface || "bottom"}`;
  document.getElementById("meshLine").textContent =
    `网格: ${META_DATA.mesh_nodes ?? "--"} 节点 / ${META_DATA.mesh_elements ?? "--"} 单元`;
  document.getElementById("kpiRange").textContent = `${Number(META_DATA.uz_range_um || 0).toFixed(3)} μm`;
  document.getElementById("kpiBow").textContent = `${Number(META_DATA.signed_bow_um || 0).toFixed(3)} μm`;

  if (!MESH_DATA.quarter_symmetry) {
    document.getElementById("mirrorFull").checked = false;
    document.getElementById("mirrorWrap").style.display = "none";
  }

  const bt = document.getElementById("bodyToggles");
  (MESH_DATA.bodies || []).forEach((bName, idx) => {
    const lbl = document.createElement("label");
    lbl.className = "chk-row";
    const cb = document.createElement("input");
    cb.type = "checkbox";
    cb.checked = true;
    cb.onchange = () => { bodyVisible[idx] = cb.checked; requestRender(); };
    const sp = document.createElement("span");
    sp.textContent = bName;
    lbl.appendChild(cb);
    lbl.appendChild(sp);
    bt.appendChild(lbl);
  });

  const slider = document.getElementById("scaleSlider");
  slider.oninput = () => { setScale(Number(slider.value)); };

  const exSlider = document.getElementById("explodeSlider");
  if (exSlider) {
    exSlider.oninput = () => { setExplode(Number(exSlider.value)); };
  }
}

function computeBodyExplodeRanks() {
  const bodies = MESH_DATA.bodies || [];
  const zSum = bodies.map(() => 0.0);
  const zCnt = bodies.map(() => 0);
  for (let i = 0; i < activeProbeNodes.length; i++) {
    const n = activeProbeNodes[i];
    if (n.bIdx >= 0 && n.bIdx < bodies.length) {
      zSum[n.bIdx] += n.z;
      zCnt[n.bIdx] += 1;
    }
  }
  const order = bodies.map((nm, idx) => ({
    idx,
    name: String(nm || "").toUpperCase(),
    meanZ: zCnt[idx] > 0 ? (zSum[idx] / zCnt[idx]) : idx
  })).sort((a, b) => a.meanZ - b.meanZ);

  bodyCenteredRank = bodies.map(() => 0.0);
  const nActive = order.length;
  for (let r = 0; r < nActive; r++) {
    bodyCenteredRank[order[r].idx] = r - 0.5 * (nActive - 1);
  }
  updateExplodeOffsets();
}

function updateExplodeOffsets() {
  const scope = document.getElementById("scopeSelect").value;
  const effPct = (scope === "measure") ? 0.0 : explodePct;
  const stepMm = Math.max(bboxRadius * 0.36, 1.2) * (effPct / 100.0);
  bodyExplodeOffsetZ = bodyCenteredRank.map(rk => rk * stepMm);
}

function setExplode(pct) {
  explodePct = Math.max(0, Math.min(200, Number(pct)));
  const sl = document.getElementById("explodeSlider");
  if (sl) sl.value = explodePct;
  const lbl = document.getElementById("explodeLabel");
  if (lbl) lbl.textContent = `${Math.round(explodePct)}%`;
  updateExplodeOffsets();
  requestRender();
}

function updateLegend() {
  const bandsEl = document.getElementById("colorBands");
  const ticksEl = document.getElementById("colorTicks");
  bandsEl.innerHTML = "";
  ticksEl.innerHTML = "";
  const discrete = document.getElementById("discreteBands").checked;
  if (discrete) {
    for (let i = 8; i >= 0; i--) {
      const d = document.createElement("div");
      const c = ANSYS_9_COLORS[i].map(v => Math.round(v * 255));
      d.style.background = `rgb(${c[0]},${c[1]},${c[2]})`;
      bandsEl.appendChild(d);
    }
  } else {
    const stops = [...ANSYS_9_COLORS].reverse().map((c, idx) => {
      const rgb = c.map(v => Math.round(v * 255));
      return `rgb(${rgb[0]},${rgb[1]},${rgb[2]}) ${(idx / 8 * 100).toFixed(1)}%`;
    }).join(", ");
    bandsEl.style.background = `linear-gradient(180deg, ${stops})`;
  }
  if (discrete) bandsEl.style.background = "none";

  for (let i = 9; i >= 0; i--) {
    const val = curMinUz + (curMaxUz - curMinUz) * (i / 9.0);
    const s = document.createElement("div");
    s.textContent = val.toFixed(3);
    ticksEl.appendChild(s);
  }
}

function rebuildBuffers() {
  drawGroups.forEach(g => {
    if (g.triBuf) gl.deleteBuffer(g.triBuf);
    if (g.wireBuf) gl.deleteBuffer(g.wireBuf);
  });
  drawGroups = [];
  activeProbeNodes = [];

  const scope = document.getElementById("scopeSelect").value;
  const doMirror = MESH_DATA.quarter_symmetry && document.getElementById("mirrorFull").checked;
  const quadrants = doMirror ? [[1, 1], [-1, 1], [-1, -1], [1, -1]] : [[1, 1]];

  const nodes = MESH_DATA.nodes || [];
  const bodies = MESH_DATA.bodies || ["Body"];
  let minX = 1e9, minY = 1e9, minZ = 1e9, maxX = -1e9, maxY = -1e9, maxZ = -1e9;
  let minUz = 1e9, maxUz = -1e9;

  // Group triangles & edges per body index
  const perBodyTris = bodies.map(() => []);
  const perBodyWires = bodies.map(() => []);
  const seenProbe = new Set();

  for (const fc of (MESH_DATA.faces || [])) {
    if (scope === "measure" && !fc.on_measure) continue;
    const bIdx = fc.body_idx || 0;
    const idxs = fc.nodes;
    if (!idxs || idxs.length < 3) continue;

    for (let qIdx = 0; qIdx < quadrants.length; qIdx++) {
      const [sx, sy] = quadrants[qIdx];
      const flip = (sx * sy) < 0;
      const ordered = flip ? [...idxs].reverse() : idxs;
      const pts = ordered.map(i => {
        const nd = nodes[i];
        const px = nd[0] * sx, py = nd[1] * sy, pz = nd[2];
        const dx = nd[3] * 1e-3 * sx, dy = nd[4] * 1e-3 * sy, dz = nd[5] * 1e-3;
        const uz = nd[5];
        minX = Math.min(minX, px); maxX = Math.max(maxX, px);
        minY = Math.min(minY, py); maxY = Math.max(maxY, py);
        minZ = Math.min(minZ, pz); maxZ = Math.max(maxZ, pz);
        minUz = Math.min(minUz, uz); maxUz = Math.max(maxUz, uz);
        const pk = `${bIdx}_${i}_${sx}_${sy}`;
        if (!seenProbe.has(pk)) {
          seenProbe.add(pk);
          activeProbeNodes.push({
            id: i, bIdx: bIdx, qIdx: qIdx,
            body: bodies[bIdx] || "Body",
            x: px, y: py, z: pz, dx, dy, dz, uz
          });
        }
        return { px, py, pz, dx, dy, dz, uz };
      });

      // Compute face normal
      const u = [pts[1].px - pts[0].px, pts[1].py - pts[0].py, pts[1].pz - pts[0].pz];
      const v = [pts[2].px - pts[0].px, pts[2].py - pts[0].py, pts[2].pz - pts[0].pz];
      let nx = u[1] * v[2] - u[2] * v[1];
      let ny = u[2] * v[0] - u[0] * v[2];
      let nz = u[0] * v[1] - u[1] * v[0];
      const nl = Math.hypot(nx, ny, nz) || 1.0;
      nx /= nl; ny /= nl; nz /= nl;

      const tArr = perBodyTris[bIdx];
      for (let k = 1; k < pts.length - 1; k++) {
        for (const p of [pts[0], pts[k], pts[k + 1]]) {
          tArr.push(p.px, p.py, p.pz, p.dx, p.dy, p.dz, nx, ny, nz, p.uz);
        }
      }

      const wArr = perBodyWires[bIdx];
      for (let k = 0; k < pts.length; k++) {
        const p1 = pts[k], p2 = pts[(k + 1) % pts.length];
        wArr.push(p1.px, p1.py, p1.pz, p1.dx, p1.dy, p1.dz, nx, ny, nz, p1.uz);
        wArr.push(p2.px, p2.py, p2.pz, p2.dx, p2.dy, p2.dz, nx, ny, nz, p2.uz);
      }
    }
  }

  if (minX <= maxX) {
    bboxCenter = [0.5 * (minX + maxX), 0.5 * (minY + maxY), 0.5 * (minZ + maxZ)];
    bboxRadius = Math.max(0.5 * Math.hypot(maxX - minX, maxY - minY, maxZ - minZ), 1.0);
    const hasClimMin = (typeof META_DATA.clim_min_um === "number" && isFinite(META_DATA.clim_min_um));
    const hasClimMax = (typeof META_DATA.clim_max_um === "number" && isFinite(META_DATA.clim_max_um));
    curMinUz = hasClimMin ? META_DATA.clim_min_um : minUz;
    curMaxUz = hasClimMax ? META_DATA.clim_max_um : maxUz;
  }
  const cbTitleEl = document.getElementById("cbTitle");
  const cbNoteEl = document.getElementById("cbScopeNote");
  const unitTag = (META_DATA.display_unit === "mm") ? "mm (internal μm)" : "μm";
  const climTag = (typeof META_DATA.clim_min_um === "number" || typeof META_DATA.clim_max_um === "number") ? " [固定色阶]" : "";
  if (cbTitleEl && cbNoteEl) {
    if (scope === "measure") {
      cbTitleEl.textContent = `UZ Contour (${unitTag})${climTag} · 单测量面主口径`;
      cbNoteEl.textContent = "当前色标与上方单测量面主口径 KPI 一致";
    } else {
      cbTitleEl.textContent = `UZ Contour (${unitTag})${climTag} · 全模型诊断参考`;
      cbNoteEl.textContent = "图例为全模型极值；主口径以上方单测量面 KPI 为准";
    }
  }

  // Build 3D origin reference axes (X, Y, Z) scaled to package size
  if (originAxesBuf) gl.deleteBuffer(originAxesBuf);
  const axLen = Math.max(bboxRadius * 0.95, 2.0);
  const axZLen = Math.max(bboxRadius * 0.55, 1.5);
  const axVerts = new Float32Array([
    0, 0, 0, 0, 0, 0, 0, 0, 1, 0,  axLen, 0, 0, 0, 0, 0, 0, 0, 1, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 1, 0,  0, axLen, 0, 0, 0, 0, 0, 0, 1, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 1, 0,  0, 0, axZLen, 0, 0, 0, 0, 0, 1, 0
  ]);
  originAxesBuf = gl.createBuffer();
  gl.bindBuffer(gl.ARRAY_BUFFER, originAxesBuf);
  gl.bufferData(gl.ARRAY_BUFFER, axVerts, gl.STATIC_DRAW);

  function isEmcBody(bName, bIdx) {
    if (Array.isArray(MESH_DATA.emc_bodies)) {
      if (MESH_DATA.emc_bodies.includes(bName) || MESH_DATA.emc_bodies.includes(bIdx)) return true;
    }
    if (MESH_DATA.body_roles && typeof MESH_DATA.body_roles === "object") {
      const role = String(MESH_DATA.body_roles[bName] || MESH_DATA.body_roles[String(bIdx)] || "").toLowerCase();
      if (role === "emc" || role === "encapsulant" || role === "mold" || role === "enclosure") return true;
      if (role) return false;
    }
    const u = String(bName || "").toUpperCase();
    if (/(SUBSTRATE|DIE|DAF|CORE|PREPREG|SOLDER|BALL)/.test(u)) return false;
    return /(EMC|ENCAP|ENCLOSURE|MOLD)/.test(u);
  }

  bodies.forEach((bName, idx) => {
    const tData = new Float32Array(perBodyTris[idx]);
    const wData = new Float32Array(perBodyWires[idx]);
    if (tData.length === 0) return;
    const tb = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, tb);
    gl.bufferData(gl.ARRAY_BUFFER, tData, gl.STATIC_DRAW);

    const wb = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, wb);
    gl.bufferData(gl.ARRAY_BUFFER, wData, gl.STATIC_DRAW);

    drawGroups.push({
      bodyIdx: idx,
      isEmc: isEmcBody(bName, idx),
      triBuf: tb,
      triCount: tData.length / 10,
      wireBuf: wb,
      wireCount: wData.length / 10
    });
  });

  updateLegend();
  computeBodyExplodeRanks();
  requestRender();
}

function setAutoScale() {
  const uzSpanMm = Math.max(Math.abs(curMaxUz - curMinUz) * 1e-3, 1e-5);
  const autoS = Math.min(200, Math.max(1, Math.round((0.18 * bboxRadius) / uzSpanMm)));
  setScale(autoS);
}

function setScale(s) {
  deformScale = Number(s);
  const sl = document.getElementById("scaleSlider");
  sl.value = Math.min(200, Math.max(0, deformScale));
  document.getElementById("scaleLabel").textContent = `${deformScale.toFixed(0)}×`;
  requestRender();
}

function fitCamera() {
  cam.distance = bboxRadius * 2.78;
  cam.panX = 0.0;
  cam.panY = 0.0;
  requestRender();
}

function setPresetView(v) {
  if (v === "iso") { cam.azimuth = -0.78; cam.elevation = 0.62; }
  else if (v === "top") { cam.azimuth = 0.0; cam.elevation = 1.565; }
  else if (v === "bottom") { cam.azimuth = 0.0; cam.elevation = -1.565; }
  else if (v === "front") { cam.azimuth = 0.0; cam.elevation = 0.0; }
  else if (v === "side") { cam.azimuth = 1.5708; cam.elevation = 0.0; }
  fitCamera();
}

// Matrix utilities (column-major Float32Array)
function mat4Perspective(fovRad, aspect, near, far) {
  const f = 1.0 / Math.tan(fovRad / 2);
  const nf = 1.0 / (near - far);
  return new Float32Array([
    f / aspect, 0, 0, 0,
    0, f, 0, 0,
    0, 0, (far + near) * nf, -1,
    0, 0, (2 * far * near) * nf, 0
  ]);
}

function mat4LookAt(eye, target, up) {
  let zx = eye[0] - target[0], zy = eye[1] - target[1], zz = eye[2] - target[2];
  let zl = Math.hypot(zx, zy, zz) || 1; zx /= zl; zy /= zl; zz /= zl;
  let xx = up[1] * zz - up[2] * zy, xy = up[2] * zx - up[0] * zz, xz = up[0] * zy - up[1] * zx;
  let xl = Math.hypot(xx, xy, xz) || 1; xx /= xl; xy /= xl; xz /= xl;
  let yx = zy * xz - zz * xy, yy = zz * xx - zx * xz, yz = zx * xy - zy * xx;
  return new Float32Array([
    xx, yx, zx, 0,
    xy, yy, zy, 0,
    xz, yz, zz, 0,
    -(xx * eye[0] + xy * eye[1] + xz * eye[2]),
    -(yx * eye[0] + yy * eye[1] + yz * eye[2]),
    -(zx * eye[0] + zy * eye[1] + zz * eye[2]),
    1
  ]);
}

function mat4Mul(a, b) {
  const out = new Float32Array(16);
  for (let c = 0; c < 4; c++) {
    for (let r = 0; r < 4; r++) {
      out[c * 4 + r] =
        a[0 * 4 + r] * b[c * 4 + 0] +
        a[1 * 4 + r] * b[c * 4 + 1] +
        a[2 * 4 + r] * b[c * 4 + 2] +
        a[3 * 4 + r] * b[c * 4 + 3];
    }
  }
  return out;
}

let currentMVP = new Float32Array(16);
let rafPending = false;
function requestRender() {
  if (!rafPending) {
    rafPending = true;
    requestAnimationFrame(render);
  }
}

function bindAttribs(buf) {
  gl.bindBuffer(gl.ARRAY_BUFFER, buf);
  const stride = 40; // 10 floats * 4 bytes
  gl.enableVertexAttribArray(loc.aPos);
  gl.vertexAttribPointer(loc.aPos, 3, gl.FLOAT, false, stride, 0);
  gl.enableVertexAttribArray(loc.aDispMm);
  gl.vertexAttribPointer(loc.aDispMm, 3, gl.FLOAT, false, stride, 12);
  gl.enableVertexAttribArray(loc.aNormal);
  gl.vertexAttribPointer(loc.aNormal, 3, gl.FLOAT, false, stride, 24);
  gl.enableVertexAttribArray(loc.aUzUm);
  gl.vertexAttribPointer(loc.aUzUm, 1, gl.FLOAT, false, stride, 36);
}

function render() {
  rafPending = false;
  const dpr = window.devicePixelRatio || 1;
  const w = Math.floor(window.innerWidth * dpr);
  const h = Math.floor(window.innerHeight * dpr);
  if (canvas.width !== w || canvas.height !== h) {
    canvas.width = w;
    canvas.height = h;
  }
  gl.viewport(0, 0, w, h);
  gl.clearColor(0.92, 0.95, 0.98, 1.0);
  gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
  gl.enable(gl.DEPTH_TEST);
  gl.enable(gl.POLYGON_OFFSET_FILL);
  gl.polygonOffset(1.0, 1.0);

  const ce = Math.cos(cam.elevation), se = Math.sin(cam.elevation);
  const ca = Math.cos(cam.azimuth), sa = Math.sin(cam.azimuth);
  const dir = [ce * sa, -ce * ca, se];
  const right = [ca, sa, 0];
  const up = [-se * sa, se * ca, ce];

  const target = [
    bboxCenter[0] - right[0] * cam.panX - up[0] * cam.panY,
    bboxCenter[1] - right[1] * cam.panX - up[1] * cam.panY,
    bboxCenter[2] - right[2] * cam.panX - up[2] * cam.panY
  ];
  const eye = [
    target[0] + dir[0] * cam.distance,
    target[1] + dir[1] * cam.distance,
    target[2] + dir[2] * cam.distance
  ];

  const proj = mat4Perspective(38 * Math.PI / 180, w / Math.max(h, 1), bboxRadius * 0.02, bboxRadius * 50.0);
  const view = mat4LookAt(eye, target, up);
  currentMVP = mat4Mul(proj, view);
  const ident = new Float32Array([1,0,0,0, 0,1,0,0, 0,0,1,0, 0,0,0,1]);

  gl.uniformMatrix4fv(loc.uMVP, false, currentMVP);
  gl.uniformMatrix4fv(loc.uModel, false, ident);
  gl.uniform1f(loc.uScale, deformScale);
  gl.uniform1f(loc.uMinUz, curMinUz);
  gl.uniform1f(loc.uMaxUz, curMaxUz);
  gl.uniform1i(loc.uDiscrete, document.getElementById("discreteBands").checked ? 1 : 0);

  const xray = document.getElementById("emcXray").checked;
  const showWire = document.getElementById("wireframeToggle").checked;

  // Pass 1: Opaque bodies
  gl.disable(gl.BLEND);
  gl.depthMask(true);
  for (const g of drawGroups) {
    if (!bodyVisible[g.bodyIdx]) continue;
    if (xray && g.isEmc) continue;
    gl.uniform1f(loc.uExplodeZ, bodyExplodeOffsetZ[g.bodyIdx] || 0.0);
    bindAttribs(g.triBuf);
    gl.uniform1i(loc.uIsWire, 0);
    gl.uniform1f(loc.uAlpha, 1.0);
    gl.drawArrays(gl.TRIANGLES, 0, g.triCount);
    if (showWire) {
      bindAttribs(g.wireBuf);
      gl.uniform1i(loc.uIsWire, 1);
      gl.drawArrays(gl.LINES, 0, g.wireCount);
    }
  }

  // Pass 2: Translucent EMC X-ray overlay if enabled
  if (xray) {
    gl.enable(gl.BLEND);
    gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA);
    gl.depthMask(false);
    for (const g of drawGroups) {
      if (!bodyVisible[g.bodyIdx] || !g.isEmc) continue;
      gl.uniform1f(loc.uExplodeZ, bodyExplodeOffsetZ[g.bodyIdx] || 0.0);
      bindAttribs(g.triBuf);
      gl.uniform1i(loc.uIsWire, 0);
      gl.uniform1f(loc.uAlpha, 0.26);
      gl.drawArrays(gl.TRIANGLES, 0, g.triCount);
    }
    gl.depthMask(true);
  }

  // Pass 3: Optional 3D model-space origin reference axes (X=red, Y=green, Z=blue)
  const showAxes = document.getElementById("axesToggle").checked;
  if (showAxes && originAxesBuf) {
    bindAttribs(originAxesBuf);
    gl.uniform1f(loc.uScale, 0.0);
    gl.uniform1f(loc.uExplodeZ, 0.0);
    gl.uniform1i(loc.uIsWire, 2); gl.drawArrays(gl.LINES, 0, 2);
    gl.uniform1i(loc.uIsWire, 3); gl.drawArrays(gl.LINES, 2, 2);
    gl.uniform1i(loc.uIsWire, 4); gl.drawArrays(gl.LINES, 4, 2);
    gl.uniform1f(loc.uScale, deformScale);
  }

  // Pass 4: Synchronized corner XYZ orientation triad (like Ansys Mechanical)
  drawCornerTriad(right, up, dir);

  // Pass 5: Mechanical-style Max / Min 3D node callout markers
  updateExtremaMarkers();
}

function projectNodeToScreen(n, w, h) {
  const ez = bodyExplodeOffsetZ[n.bIdx] || 0.0;
  const px = n.x + n.dx * deformScale;
  const py = n.y + n.dy * deformScale;
  const pz = n.z + n.dz * deformScale + ez;
  const cx = currentMVP[0]*px + currentMVP[4]*py + currentMVP[8]*pz + currentMVP[12];
  const cy = currentMVP[1]*px + currentMVP[5]*py + currentMVP[9]*pz + currentMVP[13];
  const cw = currentMVP[3]*px + currentMVP[7]*py + currentMVP[11]*pz + currentMVP[15];
  if (cw <= 0.0) return null;
  return {
    sx: (cx / cw * 0.5 + 0.5) * w,
    sy: (-cy / cw * 0.5 + 0.5) * h,
    cw: cw
  };
}

function updateExtremaMarkers() {
  const maxEl = document.getElementById("maxMarker");
  const minEl = document.getElementById("minMarker");
  const maxFlag = document.getElementById("maxFlag");
  const minFlag = document.getElementById("minFlag");
  if (!maxEl || !minEl) return;

  if (!document.getElementById("extremaToggle").checked || !activeProbeNodes.length) {
    maxEl.style.display = "none";
    minEl.style.display = "none";
    return;
  }

  const w = window.innerWidth, h = window.innerHeight;
  let maxVal = -1e18, minVal = 1e18;
  for (let i = 0; i < activeProbeNodes.length; i++) {
    const n = activeProbeNodes[i];
    if (!bodyVisible[n.bIdx]) continue;
    if (n.uz > maxVal) maxVal = n.uz;
    if (n.uz < minVal) minVal = n.uz;
  }

  // Among symmetric tied extrema (within 1e-4 um), pick the front-most in-viewport node closest to camera
  const inFrame = pt => (pt && pt.sx >= 36 && pt.sx <= w - 36 && pt.sy >= 28 && pt.sy <= h - 56);
  let maxBest = null, maxPt = null;
  let minBest = null, minPt = null;
  for (let i = 0; i < activeProbeNodes.length; i++) {
    const n = activeProbeNodes[i];
    if (!bodyVisible[n.bIdx]) continue;
    if (Math.abs(n.uz - maxVal) <= 1e-4) {
      const pt = projectNodeToScreen(n, w, h);
      if (pt && (!maxPt || (inFrame(pt) && !inFrame(maxPt)) || (inFrame(pt) === inFrame(maxPt) && pt.cw < maxPt.cw))) {
        maxBest = n; maxPt = pt;
      }
    }
    if (Math.abs(n.uz - minVal) <= 1e-4) {
      const pt = projectNodeToScreen(n, w, h);
      if (pt && (!minPt || (inFrame(pt) && !inFrame(minPt)) || (inFrame(pt) === inFrame(minPt) && pt.cw < minPt.cw))) {
        minBest = n; minPt = pt;
      }
    }
  }

  const placeMarker = (el, flagEl, label, node, pt, preferRight) => {
    if (!node || !pt || pt.sx < -40 || pt.sx > w + 40 || pt.sy < -40 || pt.sy > h + 40) {
      el.style.display = "none";
      return;
    }
    el.style.display = "block";
    el.style.left = `${pt.sx.toFixed(1)}px`;
    el.style.top = `${pt.sy.toFixed(1)}px`;
    const signStr = node.uz >= 0 ? `+${node.uz.toFixed(3)}` : node.uz.toFixed(3);
    flagEl.textContent = `${label}  ${signStr} μm`;

    let useRight = preferRight;
    if (pt.sx < 290) useRight = true;
    else if (pt.sx > w - 330) useRight = false;

    flagEl.classList.toggle("place-right", useRight);
    flagEl.classList.toggle("place-left", !useRight);
  };

  placeMarker(maxEl, maxFlag, "Max", maxBest, maxPt, true);
  placeMarker(minEl, minFlag, "Min", minBest, minPt, false);
}

function drawCornerTriad(right, up, viewDir) {
  const tc = document.getElementById("triadCanvas");
  if (!tc) return;
  const ctx = tc.getContext("2d");
  const W = tc.width, H = tc.height;
  ctx.clearRect(0, 0, W, H);
  const cx = W * 0.5, cy = H * 0.5, len = 76;

  const axes = [
    { name: "X", v: [1, 0, 0], col: "#dc2626" },
    { name: "Y", v: [0, 1, 0], col: "#16a34a" },
    { name: "Z", v: [0, 0, 1], col: "#2563eb" }
  ];
  // Project onto camera basis and depth-sort back-to-front
  const projected = axes.map(a => {
    const px = a.v[0]*right[0] + a.v[1]*right[1] + a.v[2]*right[2];
    const py = a.v[0]*up[0] + a.v[1]*up[1] + a.v[2]*up[2];
    const pz = a.v[0]*viewDir[0] + a.v[1]*viewDir[1] + a.v[2]*viewDir[2];
    return { name: a.name, col: a.col, ex: cx + px * len, ey: cy - py * len, depth: pz };
  }).sort((a, b) => a.depth - b.depth);

  // Subtle translucent backing disc
  ctx.beginPath();
  ctx.arc(cx, cy, 98, 0, Math.PI * 2);
  ctx.fillStyle = "rgba(255,255,255,0.62)";
  ctx.fill();
  ctx.strokeStyle = "rgba(148,163,184,0.45)";
  ctx.lineWidth = 2;
  ctx.stroke();

  ctx.lineCap = "round";
  ctx.font = "bold 24px Consolas, monospace";
  ctx.textAlign = "center";
  ctx.textBaseline = "middle";

  for (const a of projected) {
    ctx.beginPath();
    ctx.moveTo(cx, cy);
    ctx.lineTo(a.ex, a.ey);
    ctx.strokeStyle = a.col;
    ctx.lineWidth = 5;
    ctx.stroke();

    // Arrow head
    const ang = Math.atan2(a.ey - cy, a.ex - cx);
    ctx.beginPath();
    ctx.moveTo(a.ex, a.ey);
    ctx.lineTo(a.ex - 13 * Math.cos(ang - 0.45), a.ey - 13 * Math.sin(ang - 0.45));
    ctx.lineTo(a.ex - 13 * Math.cos(ang + 0.45), a.ey - 13 * Math.sin(ang + 0.45));
    ctx.closePath();
    ctx.fillStyle = a.col;
    ctx.fill();

    // Axis label offset beyond arrow tip
    const lx = cx + (a.ex - cx) * 1.24;
    const ly = cy + (a.ey - cy) * 1.24;
    ctx.fillStyle = a.col;
    ctx.fillText(a.name, lx, ly);
  }

  // Origin dot
  ctx.beginPath();
  ctx.arc(cx, cy, 6, 0, Math.PI * 2);
  ctx.fillStyle = "#334155";
  ctx.fill();
}

// Mouse interaction: Orbit / Pan / Zoom + Hover Node Probe
let dragMode = null;
let lastX = 0, lastY = 0;

canvas.addEventListener("contextmenu", e => e.preventDefault());
canvas.addEventListener("mousedown", e => {
  lastX = e.clientX; lastY = e.clientY;
  if (e.button === 2 || e.button === 1 || e.shiftKey) dragMode = "pan";
  else dragMode = "orbit";
});
window.addEventListener("mouseup", () => { dragMode = null; });
window.addEventListener("mousemove", e => {
  if (dragMode) {
    const dx = e.clientX - lastX;
    const dy = e.clientY - lastY;
    lastX = e.clientX; lastY = e.clientY;
    if (dragMode === "orbit") {
      cam.azimuth -= dx * 0.008;
      cam.elevation = Math.max(-1.565, Math.min(1.565, cam.elevation + dy * 0.008));
    } else {
      const panFactor = cam.distance * 0.0014;
      cam.panX += dx * panFactor;
      cam.panY -= dy * panFactor;
    }
    document.getElementById("probeTooltip").style.display = "none";
    requestRender();
    return;
  }
  updateHoverProbe(e.clientX, e.clientY);
});

canvas.addEventListener("wheel", e => {
  e.preventDefault();
  const factor = Math.exp(e.deltaY * 0.0011);
  cam.distance = Math.max(bboxRadius * 0.35, Math.min(bboxRadius * 20.0, cam.distance * factor));
  requestRender();
}, { passive: false });

window.addEventListener("resize", requestRender);

function updateHoverProbe(mx, my) {
  const tip = document.getElementById("probeTooltip");
  if (!activeProbeNodes.length) { tip.style.display = "none"; return; }
  const w = window.innerWidth, h = window.innerHeight;
  let best = null, bestD2 = 196; // 14px pick radius

  for (let i = 0; i < activeProbeNodes.length; i++) {
    const n = activeProbeNodes[i];
    if (!bodyVisible[n.bIdx]) continue;
    const ez = bodyExplodeOffsetZ[n.bIdx] || 0.0;
    const px = n.x + n.dx * deformScale;
    const py = n.y + n.dy * deformScale;
    const pz = n.z + n.dz * deformScale + ez;
    const cx = currentMVP[0]*px + currentMVP[4]*py + currentMVP[8]*pz + currentMVP[12];
    const cy = currentMVP[1]*px + currentMVP[5]*py + currentMVP[9]*pz + currentMVP[13];
    const cw = currentMVP[3]*px + currentMVP[7]*py + currentMVP[11]*pz + currentMVP[15];
    if (cw <= 0.0) continue;
    const sx = (cx / cw * 0.5 + 0.5) * w;
    const sy = (-cy / cw * 0.5 + 0.5) * h;
    const d2 = (sx - mx) * (sx - mx) + (sy - my) * (sy - my);
    if (d2 < bestD2) { bestD2 = d2; best = n; }
  }
  if (best) {
    tip.style.display = "block";
    tip.style.left = (mx + 14) + "px";
    tip.style.top = (my + 14) + "px";
    tip.innerHTML =
      `<b>${best.body}</b> (Node #${best.id})<br/>` +
      `X=${best.x.toFixed(3)}, Y=${best.y.toFixed(3)}, Z=${best.z.toFixed(3)} mm<br/>` +
      `<span style="color:#38bdf8;font-weight:700;">UZ = ${best.uz.toFixed(4)} μm</span>`;
  } else {
    tip.style.display = "none";
  }
}

initUI();
rebuildBuffers();
setAutoScale();
fitCamera();
</script>
</body>
</html>
"""


def downsample_mesh_3d_for_html(
    mesh_3d: Dict[str, Any],
    max_faces: int = 25000,
) -> tuple[Dict[str, Any], Dict[str, Any]]:
    """
    Protect browser WebGL from freezing on large 40um meshes (50k-200k+ nodes):
    - If face count <= max_faces: return mesh_3d unmodified.
    - Otherwise stride-sample faces (preserving measure-surface faces preferentially),
      compact referenced nodes, and return downsampling metadata for HUD display.
    """
    nodes = mesh_3d.get("nodes") or []
    faces = mesh_3d.get("faces") or []
    orig_n = len(nodes)
    orig_f = len(faces)
    if orig_f <= int(max_faces):
        return mesh_3d, {
            "downsampled": False,
            "original_node_count": orig_n,
            "original_face_count": orig_f,
            "embedded_node_count": orig_n,
            "embedded_face_count": orig_f,
        }

    meas_faces = [fc for fc in faces if fc.get("on_measure")]
    other_faces = [fc for fc in faces if not fc.get("on_measure")]
    meas_budget = min(len(meas_faces), max(int(max_faces * 0.45), 1))
    other_budget = max(int(max_faces) - meas_budget, 1)

    def _stride(items: List[Any], cap: int) -> List[Any]:
        if len(items) <= cap:
            return items
        step = max(1, len(items) // cap)
        return items[::step][:cap]

    kept_faces = _stride(meas_faces, meas_budget) + _stride(other_faces, other_budget)
    old_to_new: Dict[int, int] = {}
    new_nodes: List[Any] = []
    new_faces: List[Dict[str, Any]] = []
    for fc in kept_faces:
        new_idxs: List[int] = []
        for idx in fc["nodes"]:
            ii = int(idx)
            ni = old_to_new.get(ii)
            if ni is None:
                ni = len(new_nodes)
                old_to_new[ii] = ni
                new_nodes.append(nodes[ii])
            new_idxs.append(ni)
        new_faces.append({
            "body_idx": fc.get("body_idx", 0),
            "nodes": new_idxs,
            "on_measure": fc.get("on_measure", 0),
        })

    slim = dict(mesh_3d)
    slim["nodes"] = new_nodes
    slim["faces"] = new_faces
    return slim, {
        "downsampled": True,
        "original_node_count": orig_n,
        "original_face_count": orig_f,
        "embedded_node_count": len(new_nodes),
        "embedded_face_count": len(new_faces),
    }


def is_emc_body_name(body_name: str, emc_bodies: Sequence[Any] = (), body_roles: Optional[Dict[str, str]] = None) -> bool:
    """Classify encapsulant/mold bodies: explicit metadata first, then name regex (EMC/ENCAP/ENCLOSURE/MOLD)."""
    if emc_bodies and body_name in emc_bodies:
        return True
    if isinstance(body_roles, dict) and body_name in body_roles:
        return str(body_roles[body_name]).strip().lower() in ("emc", "encapsulant", "mold", "enclosure")
    u = str(body_name or "").upper()
    for excl in ("SUBSTRATE", "DIE", "DAF", "CORE", "PREPREG", "SOLDER", "BALL"):
        if excl in u:
            return False
    return any(tok in u for tok in ("EMC", "ENCAP", "ENCLOSURE", "MOLD"))


def export_warpage_html(
    mesh_3d: Dict[str, Any],
    meta: Dict[str, Any],
    out_html_path: str,
    max_faces: int = 25000,
) -> str:
    """Generate a single-file offline WebGL 3D interactive contour viewer (.html) with large-mesh protection."""
    title = str(meta.get("case_id") or "Warpage_3D")
    slim_mesh, ds_info = downsample_mesh_3d_for_html(mesh_3d, max_faces=max_faces)
    # Populate explicit emc_bodies metadata if not already provided
    if "emc_bodies" not in slim_mesh:
        bodies_list = list(slim_mesh.get("bodies") or [])
        roles_map = slim_mesh.get("body_roles") if isinstance(slim_mesh.get("body_roles"), dict) else None
        slim_mesh = dict(slim_mesh)
        slim_mesh["emc_bodies"] = [b for b in bodies_list if is_emc_body_name(str(b), body_roles=roles_map)]
    meta_out = dict(meta)
    meta_out["viewer_mesh_stats"] = ds_info
    if ds_info["downsampled"]:
        meta_out["downsampled_notice"] = (
            f"大网格保护已启用：HTML 抽样渲染 {ds_info['embedded_face_count']}/{ds_info['original_face_count']} 面"
            "（完整精度请用 .vtu）"
        )
    mesh_json = json.dumps(slim_mesh, ensure_ascii=False, separators=(",", ":"))
    meta_json = json.dumps(meta_out, ensure_ascii=False, separators=(",", ":"))

    html = (
        _HTML_TEMPLATE
        .replace("__TITLE__", title)
        .replace("__MESH_JSON__", mesh_json)
        .replace("__META_JSON__", meta_json)
    )
    parent = os.path.dirname(out_html_path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    with open(out_html_path, "w", encoding="utf-8") as f:
        f.write(html)
    return out_html_path


def _self_test() -> int:
    import shutil
    import tempfile

    td = tempfile.mkdtemp(prefix="v3d_st_")
    try:
        mesh = {
            "quarter_symmetry": True,
            "measure_surface": "bottom",
            "bodies": ["Substrate", "Die1", "Enclosure11"],
            "nodes": [
                [0.0, 0.0, 0.0, 0.0, 0.0, -20.0],
                [5.0, 0.0, 0.0, -1.0, 0.0, -5.0],
                [5.0, 5.0, 0.0, -1.0, -1.0, 0.0],
                [0.0, 5.0, 0.0, 0.0, -1.0, -5.0],
            ],
            "faces": [
                {"body_idx": 0, "nodes": [0, 3, 2, 1], "on_measure": 1},
                {"body_idx": 2, "nodes": [0, 1, 2, 3], "on_measure": 0},
            ],
        }
        assert is_emc_body_name("Enclosure11") is True
        assert is_emc_body_name("Mold_Cap") is True
        assert is_emc_body_name("Encap_Top") is True
        assert is_emc_body_name("EMC_A01") is True
        assert is_emc_body_name("Substrate") is False
        assert is_emc_body_name("Die1") is False
        hp = export_warpage_html(mesh, {"case_id": "st", "uz_min_um": -20.0, "uz_max_um": 0.0, "uz_range_um": 20.0}, os.path.join(td, "w.html"))
        vp = export_warpage_vtu(mesh, os.path.join(td, "w.vtu"))
        pp = write_mock_contour_png(os.path.join(td, "w.png"))
        assert os.path.isfile(hp) and os.path.isfile(vp) and os.path.isfile(pp)
        with open(hp, "r", encoding="utf-8") as hf:
            html_out = hf.read()
        assert "META." not in html_out, "Undefined JS variable META. found in viewer_3d HTML (must use META_DATA.)"
        assert '"emc_bodies":["Enclosure11"]' in html_out, "Enclosure11 must be classified as emc_bodies for X-Ray"
        assert "isEmcBody(" in html_out
    finally:
        shutil.rmtree(td, ignore_errors=True)
    print("[PASS] viewer_3d self-test")
    return 0


if __name__ == "__main__":
    if "--self-test" in sys.argv or "self-test" in sys.argv:
        sys.exit(_self_test())
