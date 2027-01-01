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
      <span id="mirrorLabel">1/4 对称镜像还原整颗封装 (4 象限)</span>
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
  uniform vec2 uMirrorSign;
  varying float vUz;
  varying vec3 vNormal;
  void main() {
    vec3 p = aPos + aDispMm * uScale + vec3(0.0, 0.0, uExplodeZ);
    p.xy *= uMirrorSign;
    gl_Position = uMVP * vec4(p, 1.0);
    vUz = aUzUm;
    vec3 n = aNormal;
    n.xy *= uMirrorSign;
    vNormal = mat3(uModel[0].xyz, uModel[1].xyz, uModel[2].xyz) * n;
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
  uMirrorSign: gl.getUniformLocation(prog, "uMirrorSign"),
  uMinUz: gl.getUniformLocation(prog, "uMinUz"),
  uMaxUz: gl.getUniformLocation(prog, "uMaxUz"),
  uAlpha: gl.getUniformLocation(prog, "uAlpha"),
  uDiscrete: gl.getUniformLocation(prog, "uDiscrete"),
  uIsWire: gl.getUniformLocation(prog, "uIsWire")
};

const uintIndexExt = gl.getExtension("OES_element_index_uint");
let sharedVertexBuf = null;
let sharedNodeFloats = null; // Float32Array stride=10: [x,y,z, dx_mm,dy_mm,dz_mm, nx,ny,nz, uz_um]
let sharedNodeCount = 0;
let useUint32Index = false;
let indexGlType = gl.UNSIGNED_SHORT;
let wireDefaultApplied = false;

let bodyVisible = (MESH_DATA.bodies || ["Substrate", "Die", "EMC"]).map(() => true);
let bodyExplodeOffsetZ = (MESH_DATA.bodies || ["Substrate", "Die", "EMC"]).map(() => 0.0);
let bodyCenteredRank = (MESH_DATA.bodies || ["Substrate", "Die", "EMC"]).map(() => 0.0);
// Each group holds ELEMENT_ARRAY_BUFFER indices referencing the SINGLE sharedVertexBuf
let drawGroups = []; // {bodyIdx, isEmc, triBuf, triCount, wireBuf, wireCount}
let originAxesBuf = null;
// Compact typed-array probe/extrema storage (zero per-node JS object allocation!)
let activeBodyOfNode = null; // Int16Array(nodeCount)
let activeNodeMask = null;   // Uint8Array(nodeCount)
let activeMaxIdx = -1;
let activeMinIdx = -1;
let activeMaxUz = 0;
let activeMinUz = 0;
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

function getSymmetryMode() {
  const m = String(MESH_DATA.symmetry_mode || "").toLowerCase().trim();
  if (m === "quarter" || m === "half_x" || m === "half_y" || m === "full") return m;
  return MESH_DATA.quarter_symmetry ? "quarter" : "full";
}

function getMirrorQuads(doMirror) {
  if (!doMirror) return [[1.0, 1.0]];
  if (Array.isArray(MESH_DATA.symmetry_mirror_quads) && MESH_DATA.symmetry_mirror_quads.length > 0) {
    return MESH_DATA.symmetry_mirror_quads;
  }
  const mode = getSymmetryMode();
  if (mode === "half_x") return [[1.0, 1.0], [-1.0, 1.0]];
  if (mode === "half_y") return [[1.0, 1.0], [1.0, -1.0]];
  if (mode === "quarter") return [[1.0, 1.0], [-1.0, 1.0], [-1.0, -1.0], [1.0, -1.0]];
  return [[1.0, 1.0]];
}

function initUI() {
  document.getElementById("caseTitle").textContent = `${META_DATA.case_id || "Warpage"} — DDZ`;
  document.getElementById("tempLine").textContent =
    `Tref ${META_DATA.tref_c ?? 175} ℃ → 工况 ${META_DATA.temp_c ?? "--"} ℃ | 测量面: ${META_DATA.measure_surface || "bottom"}`;
  document.getElementById("meshLine").textContent =
    `网格: ${META_DATA.mesh_nodes ?? "--"} 节点 / ${META_DATA.mesh_elements ?? "--"} 单元`;
  document.getElementById("kpiRange").textContent = `${Number(META_DATA.uz_range_um || 0).toFixed(3)} μm`;
  document.getElementById("kpiBow").textContent = `${Number(META_DATA.signed_bow_um || 0).toFixed(3)} μm`;

  const symMode = getSymmetryMode();
  if (symMode === "full") {
    document.getElementById("mirrorFull").checked = false;
    document.getElementById("mirrorWrap").style.display = "none";
  } else {
    const lbl = document.getElementById("mirrorLabel");
    if (lbl) {
      if (MESH_DATA.symmetry_label) {
        lbl.textContent = MESH_DATA.symmetry_label;
      } else if (symMode === "half_x") {
        lbl.textContent = "1/2 对称镜像还原整颗封装 (沿 X=0 镜像)";
      } else if (symMode === "half_y") {
        lbl.textContent = "1/2 对称镜像还原整颗封装 (沿 Y=0 镜像)";
      } else {
        lbl.textContent = "1/4 对称镜像还原整颗封装 (4 象限)";
      }
    }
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
  const rawNodes = MESH_DATA.nodes || [];
  const nLen = activeBodyOfNode ? Math.min(rawNodes.length, activeBodyOfNode.length) : 0;
  for (let i = 0; i < nLen; i++) {
    const bIdx = activeBodyOfNode[i];
    if (bIdx >= 0 && bIdx < bodies.length) {
      zSum[bIdx] += rawNodes[i][2];
      zCnt[bIdx] += 1;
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

function _getRawFaces() {
  if (Array.isArray(MESH_DATA.faces_compact) && MESH_DATA.faces_compact.length > 0) {
    return MESH_DATA.faces_compact;
  }
  return MESH_DATA.faces || [];
}

function _isEmcBody(bName, bIdx) {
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

function _ensureSharedVertexBuffer() {
  if (sharedVertexBuf) return;
  const nodes = MESH_DATA.nodes || [];
  const rawFaces = _getRawFaces();
  const nCount = nodes.length;
  sharedNodeCount = nCount;

  // Dense mesh (>60k faces): default wireframe OFF so dark edges do not cover surface
  if (!wireDefaultApplied) {
    wireDefaultApplied = true;
    const wfEl = document.getElementById("wireframeToggle");
    if (wfEl && rawFaces.length > 60000) wfEl.checked = false;
  }

  useUint32Index = (nCount > 65535);
  if (useUint32Index && !uintIndexExt) {
    console.warn("WebGL extension OES_element_index_uint is unavailable; meshes >65535 nodes may clip indices.");
    useUint32Index = false;
  }
  indexGlType = useUint32Index ? gl.UNSIGNED_INT : gl.UNSIGNED_SHORT;

  const vData = new Float32Array(nCount * 10);
  for (let i = 0; i < nCount; i++) {
    const nd = nodes[i];
    const base = i * 10;
    vData[base] = nd[0];
    vData[base + 1] = nd[1];
    vData[base + 2] = nd[2];
    vData[base + 3] = nd[3] * 1e-3;
    vData[base + 4] = nd[4] * 1e-3;
    vData[base + 5] = nd[5] * 1e-3;
    // normal accumulated below (6,7,8)
    vData[base + 9] = nd[5];
  }

  // Accumulate smooth vertex normals once across all faces
  for (let f = 0; f < rawFaces.length; f++) {
    const fc = rawFaces[f];
    let i0, i1, i2;
    if (Array.isArray(fc)) {
      if (fc.length < 5) continue;
      i0 = fc[2]; i1 = fc[3]; i2 = fc[4];
    } else {
      const idxs = fc.nodes;
      if (!idxs || idxs.length < 3) continue;
      i0 = idxs[0]; i1 = idxs[1]; i2 = idxs[2];
    }
    const b0 = i0 * 10, b1 = i1 * 10, b2 = i2 * 10;
    const ux = vData[b1] - vData[b0], uy = vData[b1 + 1] - vData[b0 + 1], uz = vData[b1 + 2] - vData[b0 + 2];
    const vx = vData[b2] - vData[b0], vy = vData[b2 + 1] - vData[b0 + 1], vz = vData[b2 + 2] - vData[b0 + 2];
    const nx = uy * vz - uz * vy;
    const ny = uz * vx - ux * vz;
    const nz = ux * vy - uy * vx;
    vData[b0 + 6] += nx; vData[b0 + 7] += ny; vData[b0 + 8] += nz;
    vData[b1 + 6] += nx; vData[b1 + 7] += ny; vData[b1 + 8] += nz;
    vData[b2 + 6] += nx; vData[b2 + 7] += ny; vData[b2 + 8] += nz;
  }
  for (let i = 0; i < nCount; i++) {
    const base = i * 10;
    const nx = vData[base + 6], ny = vData[base + 7], nz = vData[base + 8];
    const nl = Math.hypot(nx, ny, nz) || 1.0;
    vData[base + 6] = nx / nl;
    vData[base + 7] = ny / nl;
    vData[base + 8] = nz / nl;
  }

  sharedNodeFloats = vData;
  sharedVertexBuf = gl.createBuffer();
  gl.bindBuffer(gl.ARRAY_BUFFER, sharedVertexBuf);
  gl.bufferData(gl.ARRAY_BUFFER, sharedNodeFloats, gl.STATIC_DRAW);
}

function _makeIndexArray(arr) {
  return useUint32Index ? new Uint32Array(arr) : new Uint16Array(arr);
}

function rebuildBuffers() {
  drawGroups.forEach(g => {
    if (g.triBuf) gl.deleteBuffer(g.triBuf);
    if (g.wireBuf) gl.deleteBuffer(g.wireBuf);
  });
  drawGroups = [];

  _ensureSharedVertexBuffer();

  const scope = document.getElementById("scopeSelect").value;
  const symMode = getSymmetryMode();
  const doMirror = (symMode !== "full") && document.getElementById("mirrorFull").checked;
  const rawFaces = _getRawFaces();
  const bodies = MESH_DATA.bodies || ["Body"];
  const nCount = sharedNodeCount;

  activeBodyOfNode = new Int16Array(nCount);
  activeNodeMask = new Uint8Array(nCount);

  const perBodyTriIdx = bodies.map(() => []);
  const perBodyWireIdx = bodies.map(() => []);

  let minX = 1e9, minY = 1e9, minZ = 1e9, maxX = -1e9, maxY = -1e9, maxZ = -1e9;
  let minUz = 1e9, maxUz = -1e9;
  let maxIdx = -1, minIdx = -1;
  const vData = sharedNodeFloats;

  for (let f = 0; f < rawFaces.length; f++) {
    const fc = rawFaces[f];
    let bIdx, onMeas, idxs;
    if (Array.isArray(fc)) {
      bIdx = fc[0] || 0;
      onMeas = fc[1] || 0;
      if (scope === "measure" && !onMeas) continue;
      const len = fc.length - 2;
      if (len < 3) continue;
      const tArr = perBodyTriIdx[bIdx];
      const wArr = perBodyWireIdx[bIdx];
      const i0 = fc[2];
      for (let k = 1; k < len - 1; k++) {
        tArr.push(i0, fc[2 + k], fc[2 + k + 1]);
      }
      for (let k = 0; k < len; k++) {
        const a = fc[2 + k];
        const b = fc[2 + ((k + 1) % len)];
        wArr.push(a, b);
        if (!activeNodeMask[a]) {
          activeNodeMask[a] = 1;
          activeBodyOfNode[a] = bIdx;
        }
      }
    } else {
      onMeas = fc.on_measure ? 1 : 0;
      if (scope === "measure" && !onMeas) continue;
      bIdx = fc.body_idx || 0;
      idxs = fc.nodes;
      if (!idxs || idxs.length < 3) continue;
      const tArr = perBodyTriIdx[bIdx];
      const wArr = perBodyWireIdx[bIdx];
      const i0 = idxs[0];
      for (let k = 1; k < idxs.length - 1; k++) {
        tArr.push(i0, idxs[k], idxs[k + 1]);
      }
      for (let k = 0; k < idxs.length; k++) {
        const a = idxs[k];
        const b = idxs[(k + 1) % idxs.length];
        wArr.push(a, b);
        if (!activeNodeMask[a]) {
          activeNodeMask[a] = 1;
          activeBodyOfNode[a] = bIdx;
        }
      }
    }
  }

  for (let i = 0; i < nCount; i++) {
    if (!activeNodeMask[i]) continue;
    const base = i * 10;
    const px = vData[base], py = vData[base + 1], pz = vData[base + 2], uz = vData[base + 9];
    if (px < minX) minX = px; if (px > maxX) maxX = px;
    if (py < minY) minY = py; if (py > maxY) maxY = py;
    if (pz < minZ) minZ = pz; if (pz > maxZ) maxZ = pz;
    if (uz > maxUz) { maxUz = uz; maxIdx = i; }
    if (uz < minUz) { minUz = uz; minIdx = i; }
  }
  activeMaxIdx = maxIdx;
  activeMinIdx = minIdx;
  activeMaxUz = maxUz;
  activeMinUz = minUz;

  if (doMirror) {
    if (symMode === "quarter" || symMode === "half_x") {
      const mx = Math.max(Math.abs(minX), Math.abs(maxX));
      minX = -mx; maxX = mx;
    }
    if (symMode === "quarter" || symMode === "half_y") {
      const my = Math.max(Math.abs(minY), Math.abs(maxY));
      minY = -my; maxY = my;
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

  bodies.forEach((bName, idx) => {
    const tList = perBodyTriIdx[idx];
    const wList = perBodyWireIdx[idx];
    if (!tList.length) return;
    const tb = gl.createBuffer();
    gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, tb);
    gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, _makeIndexArray(tList), gl.STATIC_DRAW);

    const wb = gl.createBuffer();
    gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, wb);
    gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, _makeIndexArray(wList), gl.STATIC_DRAW);

    drawGroups.push({
      bodyIdx: idx,
      isEmc: _isEmcBody(bName, idx),
      triBuf: tb,
      triCount: tList.length,
      wireBuf: wb,
      wireCount: wList.length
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
  const symMode = getSymmetryMode();
  const doMirror = (symMode !== "full") && document.getElementById("mirrorFull").checked;
  const quads = getMirrorQuads(doMirror);

  // Bind the SINGLE shared VBO once for all bodies & mirror quadrants
  if (sharedVertexBuf) bindAttribs(sharedVertexBuf);

  // Pass 1: Opaque bodies (mirror quadrants reuse the exact same geometry buffers via uMirrorSign)
  gl.disable(gl.BLEND);
  gl.depthMask(true);
  for (const g of drawGroups) {
    if (!bodyVisible[g.bodyIdx]) continue;
    if (xray && g.isEmc) continue;
    gl.uniform1f(loc.uExplodeZ, bodyExplodeOffsetZ[g.bodyIdx] || 0.0);
    gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, g.triBuf);
    gl.uniform1i(loc.uIsWire, 0);
    gl.uniform1f(loc.uAlpha, 1.0);
    for (let q = 0; q < quads.length; q++) {
      gl.uniform2f(loc.uMirrorSign, quads[q][0], quads[q][1]);
      gl.drawElements(gl.TRIANGLES, g.triCount, indexGlType, 0);
    }
    if (showWire) {
      gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, g.wireBuf);
      gl.uniform1i(loc.uIsWire, 1);
      for (let q = 0; q < quads.length; q++) {
        gl.uniform2f(loc.uMirrorSign, quads[q][0], quads[q][1]);
        gl.drawElements(gl.LINES, g.wireCount, indexGlType, 0);
      }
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
      gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, g.triBuf);
      gl.uniform1i(loc.uIsWire, 0);
      gl.uniform1f(loc.uAlpha, 0.26);
      for (let q = 0; q < quads.length; q++) {
        gl.uniform2f(loc.uMirrorSign, quads[q][0], quads[q][1]);
        gl.drawElements(gl.TRIANGLES, g.triCount, indexGlType, 0);
      }
    }
    gl.depthMask(true);
  }

  // Pass 3: Optional 3D model-space origin reference axes (X=red, Y=green, Z=blue)
  const showAxes = document.getElementById("axesToggle").checked;
  if (showAxes && originAxesBuf) {
    gl.uniform2f(loc.uMirrorSign, 1.0, 1.0);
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

function projectIdxToScreen(idx, w, h) {
  const base = idx * 10;
  const bIdx = activeBodyOfNode[idx] || 0;
  const ez = bodyExplodeOffsetZ[bIdx] || 0.0;
  const v = sharedNodeFloats;
  const px = v[base] + v[base + 3] * deformScale;
  const py = v[base + 1] + v[base + 4] * deformScale;
  const pz = v[base + 2] + v[base + 5] * deformScale + ez;
  const cx = currentMVP[0]*px + currentMVP[4]*py + currentMVP[8]*pz + currentMVP[12];
  const cy = currentMVP[1]*px + currentMVP[5]*py + currentMVP[9]*pz + currentMVP[13];
  const cw = currentMVP[3]*px + currentMVP[7]*py + currentMVP[11]*pz + currentMVP[15];
  if (cw <= 0.0) return null;
  return { sx: (cx / cw * 0.5 + 0.5) * w, sy: (-cy / cw * 0.5 + 0.5) * h, cw: cw };
}

function updateExtremaMarkers() {
  const maxEl = document.getElementById("maxMarker");
  const minEl = document.getElementById("minMarker");
  const maxFlag = document.getElementById("maxFlag");
  const minFlag = document.getElementById("minFlag");
  if (!maxEl || !minEl) return;

  if (!document.getElementById("extremaToggle").checked || !sharedNodeFloats || activeMaxIdx < 0) {
    maxEl.style.display = "none";
    minEl.style.display = "none";
    return;
  }

  const w = window.innerWidth, h = window.innerHeight;
  const maxPt = projectIdxToScreen(activeMaxIdx, w, h);
  const minPt = projectIdxToScreen(activeMinIdx, w, h);

  const placeMarker = (el, flagEl, label, uzVal, pt, preferRight) => {
    if (!pt || pt.sx < -40 || pt.sx > w + 40 || pt.sy < -40 || pt.sy > h + 40) {
      el.style.display = "none";
      return;
    }
    el.style.display = "block";
    el.style.left = `${pt.sx.toFixed(1)}px`;
    el.style.top = `${pt.sy.toFixed(1)}px`;
    const signStr = uzVal >= 0 ? `+${uzVal.toFixed(3)}` : uzVal.toFixed(3);
    flagEl.textContent = `${label}  ${signStr} μm`;
    let useRight = preferRight;
    if (pt.sx < 290) useRight = true;
    else if (pt.sx > w - 330) useRight = false;
    flagEl.classList.toggle("place-right", useRight);
    flagEl.classList.toggle("place-left", !useRight);
  };

  placeMarker(maxEl, maxFlag, "Max", activeMaxUz, maxPt, true);
  placeMarker(minEl, minFlag, "Min", activeMinUz, minPt, false);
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

let probeRafPending = false;
let pendingProbeX = 0, pendingProbeY = 0;
function updateHoverProbe(mx, my) {
  pendingProbeX = mx; pendingProbeY = my;
  if (probeRafPending) return;
  probeRafPending = true;
  requestAnimationFrame(() => {
    probeRafPending = false;
    const tip = document.getElementById("probeTooltip");
    if (!sharedNodeFloats || !activeNodeMask) { tip.style.display = "none"; return; }
    const w = window.innerWidth, h = window.innerHeight;
    const v = sharedNodeFloats;
    const bodies = MESH_DATA.bodies || ["Body"];
    const step = Math.max(1, Math.floor(sharedNodeCount / 20000));
    let bestIdx = -1, bestD2 = 196; // 14px pick radius
    for (let i = 0; i < sharedNodeCount; i += step) {
      if (!activeNodeMask[i]) continue;
      const bIdx = activeBodyOfNode[i] || 0;
      if (!bodyVisible[bIdx]) continue;
      const base = i * 10;
      const ez = bodyExplodeOffsetZ[bIdx] || 0.0;
      const px = v[base] + v[base + 3] * deformScale;
      const py = v[base + 1] + v[base + 4] * deformScale;
      const pz = v[base + 2] + v[base + 5] * deformScale + ez;
      const cx = currentMVP[0]*px + currentMVP[4]*py + currentMVP[8]*pz + currentMVP[12];
      const cy = currentMVP[1]*px + currentMVP[5]*py + currentMVP[9]*pz + currentMVP[13];
      const cw = currentMVP[3]*px + currentMVP[7]*py + currentMVP[11]*pz + currentMVP[15];
      if (cw <= 0.0) continue;
      const sx = (cx / cw * 0.5 + 0.5) * w;
      const sy = (-cy / cw * 0.5 + 0.5) * h;
      const d2 = (sx - pendingProbeX) * (sx - pendingProbeX) + (sy - pendingProbeY) * (sy - pendingProbeY);
      if (d2 < bestD2) { bestD2 = d2; bestIdx = i; }
    }
    if (bestIdx >= 0) {
      const base = bestIdx * 10;
      const bName = bodies[activeBodyOfNode[bestIdx] || 0] || "Body";
      tip.style.display = "block";
      tip.style.left = (pendingProbeX + 14) + "px";
      tip.style.top = (pendingProbeY + 14) + "px";
      tip.innerHTML =
        `<b>${bName}</b> (Node #${bestIdx})<br/>` +
        `X=${v[base].toFixed(3)}, Y=${v[base + 1].toFixed(3)}, Z=${v[base + 2].toFixed(3)} mm<br/>` +
        `<span style="color:#38bdf8;font-weight:700;">UZ = ${v[base + 9].toFixed(4)} μm</span>`;
    } else {
      tip.style.display = "none";
    }
  });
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
    max_faces: int = 2000000,
) -> tuple[Dict[str, Any], Dict[str, Any]]:
    """
    Indexed WebGL handles full 40um meshes (466k+ nodes / 905k+ faces) natively without
    stride-sampling scatter artifacts. Default max_faces=2,000,000 acts strictly as an
    extreme safety cap; below max_faces the mesh is embedded intact (downsampled=False).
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


def compact_mesh_for_html(mesh_3d: Dict[str, Any], coord_digits: int = 4, disp_digits: int = 4) -> Dict[str, Any]:
    """
    Compact mesh payload for HTML embedding (KPIs/meta MUST already be computed from full precision):
    - Rounds node coordinates & displacements slightly to shrink HTML size.
    - Converts dict faces ({body_idx, nodes, on_measure}) into compact arrays
      ([body_idx, on_measure, i0, i1, i2, ...]) eliminating repeated JSON keys.
    - Frontend keeps full backward compatibility with legacy dict `faces`.
    """
    raw_nodes = mesh_3d.get("nodes") or []
    raw_faces = mesh_3d.get("faces") or []
    c_nodes = [
        [
            round(float(nd[0]), coord_digits),
            round(float(nd[1]), coord_digits),
            round(float(nd[2]), coord_digits),
            round(float(nd[3]), disp_digits),
            round(float(nd[4]), disp_digits),
            round(float(nd[5]), disp_digits),
        ]
        for nd in raw_nodes
    ]
    c_faces: List[List[int]] = []
    for fc in raw_faces:
        if isinstance(fc, list):
            c_faces.append([int(x) for x in fc])
        else:
            b_idx = int(fc.get("body_idx", 0))
            on_m = 1 if fc.get("on_measure") else 0
            c_faces.append([b_idx, on_m] + [int(i) for i in (fc.get("nodes") or [])])

    out = {k: v for k, v in mesh_3d.items() if k not in ("nodes", "faces")}
    out["nodes"] = c_nodes
    out["faces_compact"] = c_faces
    return out


_SYMMETRY_SPEC = {
    "quarter": {
        "mode": "quarter",
        "quads": [[1.0, 1.0], [-1.0, 1.0], [-1.0, -1.0], [1.0, -1.0]],
        "label": "1/4 对称镜像还原整颗封装 (4 象限)",
    },
    "half_x": {
        "mode": "half_x",
        "quads": [[1.0, 1.0], [-1.0, 1.0]],
        "label": "1/2 对称镜像还原整颗封装 (沿 X=0 镜像)",
    },
    "half_y": {
        "mode": "half_y",
        "quads": [[1.0, 1.0], [1.0, -1.0]],
        "label": "1/2 对称镜像还原整颗封装 (沿 Y=0 镜像)",
    },
    "full": {
        "mode": "full",
        "quads": [[1.0, 1.0]],
        "label": "完整模型 (无对称镜像)",
    },
}


def _normalize_symmetry_token(raw: Any) -> Optional[str]:
    if raw is None:
        return None
    s = str(raw).strip().lower().replace("-", "_").replace(" ", "_")
    if s in ("quarter", "1/4", "q", "xy", "yx", "quarter_symmetry"):
        return "quarter"
    if s in ("half_x", "1/2_x", "x", "x0", "sym_x", "yz"):
        return "half_x"
    if s in ("half_y", "1/2_y", "y", "y0", "sym_y", "xz"):
        return "half_y"
    if s in ("full", "none", "1/1", "off", "no_symmetry", "whole"):
        return "full"
    if s == "auto":
        return "auto"
    return None


def _infer_symmetry_from_nodes(nodes: Sequence[Sequence[float]], tol_ratio: float = 0.02) -> str:
    if not nodes:
        return "full"
    xs = [float(n[0]) for n in nodes]
    ys = [float(n[1]) for n in nodes]
    min_x, max_x = min(xs), max(xs)
    min_y, max_y = min(ys), max(ys)
    span_x = max(abs(max_x - min_x), 1e-6)
    span_y = max(abs(max_y - min_y), 1e-6)
    tol_x = tol_ratio * span_x
    tol_y = tol_ratio * span_y
    x_nonneg = (min_x >= -tol_x and max_x > tol_x)
    x_nonpos = (max_x <= tol_x and min_x < -tol_x)
    y_nonneg = (min_y >= -tol_y and max_y > tol_y)
    y_nonpos = (max_y <= tol_y and min_y < -tol_y)
    x_one_side = x_nonneg or x_nonpos
    y_one_side = y_nonneg or y_nonpos
    x_both = (min_x < -tol_x and max_x > tol_x)
    y_both = (min_y < -tol_y and max_y > tol_y)
    if x_one_side and y_one_side:
        return "quarter"
    if x_one_side and y_both:
        return "half_x"
    if y_one_side and x_both:
        return "half_y"
    return "full"


def resolve_symmetry_config(
    mesh_3d: Dict[str, Any],
    meta: Optional[Dict[str, Any]] = None,
    symmetry_mode: Optional[str] = None,
) -> Dict[str, Any]:
    """Resolve symmetry display mode for HTML mirror rendering.

    Supports: 'quarter' (1/4), 'half_x' (1/2 across X=0), 'half_y' (1/2 across Y=0),
    'full' (1/1 no mirror), and 'auto' (infer from node XY bounding box).
    """
    m_meta = meta or {}
    tok = (
        _normalize_symmetry_token(symmetry_mode)
        or _normalize_symmetry_token(mesh_3d.get("symmetry_mode"))
        or _normalize_symmetry_token(m_meta.get("symmetry_mode"))
    )
    if tok is None:
        axes = mesh_3d.get("mirror_axes") or mesh_3d.get("symmetry_axes") or m_meta.get("mirror_axes") or m_meta.get("symmetry_axes")
        if isinstance(axes, (list, tuple)):
            norm_axes = {str(a).strip().lower().lstrip("+-") for a in axes if str(a).strip()}
            if "x" in norm_axes and "y" in norm_axes:
                tok = "quarter"
            elif "x" in norm_axes:
                tok = "half_x"
            elif "y" in norm_axes:
                tok = "half_y"
            else:
                tok = "full"
    if tok is None:
        half = mesh_3d.get("half_symmetry") if "half_symmetry" in mesh_3d else m_meta.get("half_symmetry")
        if isinstance(half, str):
            tok = _normalize_symmetry_token(half)
        elif half is True:
            tok = "auto"
    if tok is None:
        tok = "quarter" if bool(mesh_3d.get("quarter_symmetry", False)) else "full"
    if tok == "auto":
        tok = _infer_symmetry_from_nodes(mesh_3d.get("nodes") or [])
    return dict(_SYMMETRY_SPEC.get(tok, _SYMMETRY_SPEC["full"]))


def export_warpage_html(
    mesh_3d: Dict[str, Any],
    meta: Dict[str, Any],
    out_html_path: str,
    max_faces: int = 2000000,
    symmetry_mode: Optional[str] = None,
) -> str:
    """Generate a single-file offline indexed WebGL 3D interactive contour viewer (.html)."""
    title = str(meta.get("case_id") or "Warpage_3D")
    sym_cfg = resolve_symmetry_config(mesh_3d, meta=meta, symmetry_mode=symmetry_mode)
    slim_mesh, ds_info = downsample_mesh_3d_for_html(mesh_3d, max_faces=max_faces)
    # Compact payload AFTER full-precision meta/KPIs have been computed by caller
    slim_mesh = compact_mesh_for_html(slim_mesh)
    slim_mesh["symmetry_mode"] = sym_cfg["mode"]
    slim_mesh["symmetry_mirror_quads"] = sym_cfg["quads"]
    slim_mesh["symmetry_label"] = sym_cfg["label"]
    # Populate explicit emc_bodies metadata if not already provided
    if "emc_bodies" not in slim_mesh:
        bodies_list = list(slim_mesh.get("bodies") or [])
        roles_map = slim_mesh.get("body_roles") if isinstance(slim_mesh.get("body_roles"), dict) else None
        slim_mesh["emc_bodies"] = [b for b in bodies_list if is_emc_body_name(str(b), body_roles=roles_map)]
    meta_out = dict(meta)
    meta_out["symmetry_mode"] = sym_cfg["mode"]
    meta_out["viewer_mesh_stats"] = ds_info
    if ds_info["downsampled"]:
        meta_out["downsampled_notice"] = (
            f"大网格保护已启用：HTML 抽样渲染 {ds_info['embedded_face_count']}/{ds_info['original_face_count']} 面"
            "（完整精度请用 .vtu）"
        )
    import html as _html
    import re as _re

    safe_title = _html.escape(title, quote=True)
    mesh_json = json.dumps(slim_mesh, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    meta_json = json.dumps(meta_out, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    _tokens = {
        "__TITLE__": safe_title,
        "__MESH_JSON__": mesh_json,
        "__META_JSON__": meta_json,
    }
    html = _re.sub(
        r"__TITLE__|__MESH_JSON__|__META_JSON__",
        lambda m: _tokens[m.group(0)],
        _HTML_TEMPLATE,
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
        assert "activeProbeNodes" not in html_out, "Stale activeProbeNodes reference found in viewer_3d HTML"
        assert '"emc_bodies":["Enclosure11"]' in html_out, "Enclosure11 must be classified as emc_bodies for X-Ray"
        assert "_isEmcBody(" in html_out
        assert "OES_element_index_uint" in html_out
        assert "uMirrorSign" in html_out
        assert "faces_compact" in html_out
        assert "rawFaces.length > 60000" in html_out
        assert "getMirrorQuads(" in html_out
        assert '"symmetry_mode":"quarter"' in html_out
        # Verify flexible symmetry resolution (1/2 X, 1/2 Y, full, auto)
        assert resolve_symmetry_config({"symmetry_mode": "half_x"})["quads"] == [[1.0, 1.0], [-1.0, 1.0]]
        assert resolve_symmetry_config({"symmetry_mode": "half_y"})["quads"] == [[1.0, 1.0], [1.0, -1.0]]
        assert resolve_symmetry_config({"mirror_axes": ["x"]})["mode"] == "half_x"
        assert resolve_symmetry_config({"mirror_axes": ["y"]})["mode"] == "half_y"
        assert resolve_symmetry_config({"mirror_axes": []})["mode"] == "full"
        half_x_nodes = [[0.0, -5.0, 0.0, 0.0, 0.0, 0.0], [5.0, 5.0, 0.0, 0.0, 0.0, 1.0]]
        half_y_nodes = [[-5.0, 0.0, 0.0, 0.0, 0.0, 0.0], [5.0, 5.0, 0.0, 0.0, 0.0, 1.0]]
        full_nodes = [[-5.0, -5.0, 0.0, 0.0, 0.0, 0.0], [5.0, 5.0, 0.0, 0.0, 0.0, 1.0]]
        assert resolve_symmetry_config({"symmetry_mode": "auto", "nodes": half_x_nodes})["mode"] == "half_x"
        assert resolve_symmetry_config({"symmetry_mode": "auto", "nodes": half_y_nodes})["mode"] == "half_y"
        assert resolve_symmetry_config({"symmetry_mode": "auto", "nodes": full_nodes})["mode"] == "full"
        assert resolve_symmetry_config({"symmetry_mode": "auto", "nodes": mesh["nodes"]})["mode"] == "quarter"
    finally:
        shutil.rmtree(td, ignore_errors=True)
    print("[PASS] viewer_3d self-test")
    return 0


if __name__ == "__main__":
    if "--self-test" in sys.argv or "self-test" in sys.argv:
        sys.exit(_self_test())
