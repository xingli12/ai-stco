#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Single-Run & Croppable-Slot Warpage Pipeline (warpage-atoms).
Supports:
- Real Ansys 2020 R2 execution over the non-blocking Workbench TCP Bridge (:18080)
- Zero-license '--mock' execution for deterministic offline workflow & contract verification
- Immutable per-run output directory protection (exit code 2 if result.json already exists)
- License-blocked classification without retry (exit code 5, BLOCKED_LICENSE)
- Fail-closed material & physical health checks (exit code 3)
- Solver failure diagnostics fail_diag.json (exit code 4), with opt-in 4-core fallback (--allow-safe-core-fallback)
"""

from __future__ import annotations

import argparse
import copy
import datetime as dt
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple

SCRIPTS_DIR = os.path.dirname(os.path.abspath(__file__))
SKILL_DIR = os.path.abspath(os.path.join(SCRIPTS_DIR, ".."))


def _resolve_repo_root(start_dir: str) -> str:
    env_root = os.environ.get("AI_STCO_REPO_ROOT", "").strip()
    if env_root and os.path.isdir(os.path.join(env_root, "ai_controller")):
        return os.path.abspath(env_root)
    marker = os.path.join(start_dir, ".repo_root")
    if os.path.isfile(marker):
        with open(marker, "r", encoding="utf-8") as mf:
            cand = mf.read().strip()
        if cand and os.path.isdir(os.path.join(cand, "ai_controller")):
            return os.path.abspath(cand)
    cur = os.path.abspath(start_dir)
    for _ in range(6):
        if os.path.isdir(os.path.join(cur, "ai_controller")):
            return cur
        parent = os.path.dirname(cur)
        if parent == cur:
            break
        cur = parent
    return os.path.abspath(os.path.join(start_dir, "..", ".."))


REPO_ROOT = _resolve_repo_root(SKILL_DIR)

for _p in (SCRIPTS_DIR, REPO_ROOT):
    if _p not in sys.path:
        sys.path.insert(0, _p)

try:
    from ai_controller.ansys_client import Ansys2020BridgeClient, AnsysBridgeError
except ImportError:
    class AnsysBridgeError(RuntimeError):  # type: ignore[no-redef]
        pass

    class Ansys2020BridgeClient:  # type: ignore[no-redef]
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            raise AnsysBridgeError(
                "ai_controller.ansys_client not found; set AI_STCO_REPO_ROOT or run with --mock."
            )
import metrics_atoms as M
import slot_bundler as SB
import viewer_3d as V3D

EXIT_OK = 0
EXIT_CONTRACT_ERROR = 2
EXIT_MODEL_AUDIT_FAIL = 3
EXIT_SOLVER_FAIL = 4
EXIT_BLOCKED_LICENSE = 5
EXIT_BRIDGE_UNREACHABLE = 6

ALL_ORDERED_SLOTS = ("ed_materials", "import_trace", "mesh", "settings", "solve", "results")

_LICENSE_KEYWORDS = (
    "license manager",
    "no license available",
    "license error",
    "flexlm",
    "checkout failed",
    "ansysli",
    "feature not available",
)

_HPC_CORE_KEYWORDS = (
    "hpc",
    "parallel licenses",
    "mp_host_list",
    "not enough licenses for",
)


def _utc_now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat()


def _write_json(path: str, payload: Any) -> None:
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)


def load_default_plan() -> Dict[str, Any]:
    tpl_path = os.path.join(SKILL_DIR, "templates", "default_plan.json")
    with open(tpl_path, "r", encoding="utf-8") as f:
        return json.load(f)


def _is_license_blocked_error(msg: str) -> bool:
    low = msg.lower()
    if any(k in low for k in _HPC_CORE_KEYWORDS):
        # HPC parallel addon exhaustion when cores > 4 is classified separately from base solver license block
        return False
    return any(k in low for k in _LICENSE_KEYWORDS)


def _is_hpc_core_limit_error(msg: str, requested_cores: int) -> bool:
    if requested_cores <= 4:
        return False
    low = msg.lower()
    return any(k in low for k in _HPC_CORE_KEYWORDS)


def resolve_solve_out_path(wbpj_path: Optional[str], system_name: str) -> Optional[str]:
    """Map <project>.wbpj + system_name (e.g. 'SYS 6') -> <project>_files/dp0/SYS-6/MECH/solve.out."""
    if not wbpj_path or not system_name:
        return None
    stem, _ = os.path.splitext(os.path.abspath(str(wbpj_path)))
    sys_dir = str(system_name).strip().replace(" ", "-")
    return os.path.join(f"{stem}_files", "dp0", sys_dir, "MECH", "solve.out")


def compute_hpc_fallback_cores(requested_cores: int, available_licenses: Optional[int] = None) -> int:
    """1 core = 1 anshpc license. Dynamic fallback: max(4, min(requested_cores, available))."""
    cur = int(requested_cores)
    if available_licenses is None:
        return 4
    return max(4, min(cur, int(available_licenses)))


def parse_hpc_license_from_solve_out(solve_out_path: Optional[str], min_mtime: float = 0.0) -> Dict[str, Any]:
    """
    Parse fresh MECH/solve.out for 'Not enough ... HPC licenses N/M' and 'whybad'.
    Ignores stale solve.out files whose mtime < min_mtime (when min_mtime > 0).
    """
    import re

    if not solve_out_path or not os.path.isfile(solve_out_path):
        return {"matched": False, "path": solve_out_path, "reason": "MISSING"}
    if min_mtime > 0.0:
        try:
            mt = os.path.getmtime(solve_out_path)
            if mt + 1e-3 < float(min_mtime):
                return {"matched": False, "stale": True, "path": solve_out_path, "mtime": mt, "min_mtime": min_mtime}
        except OSError:
            return {"matched": False, "path": solve_out_path, "reason": "STAT_ERROR"}

    try:
        with open(solve_out_path, "r", encoding="utf-8", errors="replace") as f:
            text = f.read()
    except OSError:
        return {"matched": False, "path": solve_out_path, "reason": "READ_ERROR"}

    m = re.search(r"Not enough[^\r\n]*?licenses?\s+(\d+)\s*/\s*(\d+)", text, re.IGNORECASE)
    if not m:
        return {"matched": False, "path": solve_out_path}

    req_n = int(m.group(1))
    avail_n = int(m.group(2))
    mw = re.search(r"whybad[^\r\n]*", text, re.IGNORECASE)
    whybad = mw.group(0).strip() if mw else ""
    start = max(0, m.start() - 120)
    end = min(len(text), m.end() + 200)
    excerpt = text[start:end].strip()
    return {
        "matched": True,
        "path": solve_out_path,
        "requested": req_n,
        "available": avail_n,
        "whybad": whybad,
        "excerpt": excerpt,
    }


def resolve_lmutil_exe() -> Optional[str]:
    """Resolve lmutil executable: PATH -> %AWP_ROOT202%/../Shared Files/Licensing -> common paths."""
    found = shutil.which("lmutil")
    if found and os.path.isfile(found):
        return os.path.abspath(found)
    awp = os.environ.get("AWP_ROOT202", "").strip()
    cands: List[str] = []
    if awp:
        cands.append(os.path.normpath(os.path.join(awp, "..", "Shared Files", "Licensing", "winx64", "lmutil.exe")))
        cands.append(os.path.normpath(os.path.join(awp, "licensingclient", "winx64", "lmutil.exe")))
    cands.extend([
        r"D:\ProgramData\ANSYS Inc\Shared Files\Licensing\winx64\lmutil.exe",
        r"C:\Program Files\ANSYS Inc\Shared Files\Licensing\winx64\lmutil.exe",
        r"C:\Program Files\Ansys Inc\Shared Files\Licensing\winx64\lmutil.exe",
    ])
    for c in cands:
        if os.path.isfile(c):
            return os.path.abspath(c)
    return None


def _parse_license_servers(env_value: Optional[str] = None) -> List[Optional[str]]:
    """Split ANSYSLMD_LICENSE_FILE into ordered deduplicated server entries."""
    raw = env_value if env_value is not None else os.environ.get("ANSYSLMD_LICENSE_FILE", "")
    raw = str(raw or "").strip()
    if not raw:
        return [None]
    parts = [p.strip() for p in raw.split(";") if p.strip()]
    seen = set()
    out: List[Optional[str]] = []
    for p in parts:
        if p not in seen:
            seen.add(p)
            out.append(p)
    return out or [None]


def probe_hpc_licenses(
    requested_cores: int,
    lmstat_fn: Optional[Any] = None,
    feature: str = "anshpc",
    servers: Optional[Sequence[Optional[str]]] = None,
    per_server_timeout_s: float = 10.0,
    deadline_s: float = 30.0,
) -> Dict[str, Any]:
    """
    Fail-closed HPC license precheck when requested_cores > 4 (1 core = 1 anshpc license).
    Probes license servers ONE BY ONE using `lmutil lmstat -c <server> -f <feature>`
    (faster than `-a` full dump), stopping at the first responding server with valid feature counts
    (policy='first_responding'). Falls back to 4 cores on insufficient licenses or all timeouts.
    """
    import inspect
    import re

    req = int(requested_cores)
    if req <= 4:
        return {"checked": False, "requested_cores": req, "approved_cores": req, "downgraded": False}

    lmutil_exe: Optional[str] = None
    if lmstat_fn is None:
        lmutil_exe = resolve_lmutil_exe()
        if not lmutil_exe:
            return {
                "checked": True,
                "requested_cores": req,
                "approved_cores": 4,
                "downgraded": True,
                "policy": "first_responding",
                "servers_tried": [],
                "reason": "LMUTIL_NOT_FOUND",
            }

    srv_list = list(servers) if servers is not None else _parse_license_servers()
    # Support legacy 1-arg lmstat_fn(feature) as well as 2-arg lmstat_fn(feature, server)
    takes_server = False
    if lmstat_fn is not None:
        try:
            sig = inspect.signature(lmstat_fn)
            pos_params = [
                p for p in sig.parameters.values()
                if p.kind in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)
            ]
            has_varargs = any(p.kind == inspect.Parameter.VAR_POSITIONAL for p in sig.parameters.values())
            takes_server = has_varargs or len(pos_params) >= 2
        except Exception:
            takes_server = False

    pat = re.compile(
        rf"Users of\s+{re.escape(feature)}\s*:\s*\(\s*Total of\s+(\d+)\s+licenses?\s+issued;\s*Total of\s+(\d+)\s+licenses?\s+in use\s*\)",
        re.IGNORECASE,
    )
    deadline = time.time() + max(0.5, float(deadline_s))
    servers_tried: List[Dict[str, Any]] = []
    selected: Optional[Dict[str, Any]] = None

    for srv in srv_list:
        rem = deadline - time.time()
        if rem <= 0.0:
            servers_tried.append({"server": srv or "<default>", "status": "deadline_exceeded"})
            break
        eff_timeout = min(float(per_server_timeout_s), rem)
        srv_label = srv or "<default>"
        try:
            if lmstat_fn is not None:
                raw_out = str(lmstat_fn(feature, srv) if takes_server else lmstat_fn(feature))
            else:
                cmd = [str(lmutil_exe), "lmstat"]
                if srv:
                    cmd.extend(["-c", str(srv)])
                cmd.extend(["-f", feature])
                res = subprocess.run(cmd, capture_output=True, text=True, timeout=eff_timeout)
                raw_out = (res.stdout or "") + "\n" + (res.stderr or "")
        except subprocess.TimeoutExpired:
            servers_tried.append({"server": srv_label, "status": "timeout", "timeout_s": round(eff_timeout, 2)})
            continue
        except Exception as ex:
            servers_tried.append({"server": srv_label, "status": "error", "detail": str(ex)})
            continue

        m = pat.search(raw_out)
        if not m:
            servers_tried.append({"server": srv_label, "status": "no_anshpc"})
            continue

        issued = int(m.group(1))
        in_use = int(m.group(2))
        avail = max(0, issued - in_use)
        rec = {
            "server": srv_label,
            "status": "parse_ok",
            "issued": issued,
            "in_use": in_use,
            "available": avail,
        }
        servers_tried.append(rec)
        selected = rec
        break

    if selected is None:
        summary = ", ".join(f"{s['server']}:{s['status']}" for s in servers_tried) or "none"
        return {
            "checked": True,
            "requested_cores": req,
            "approved_cores": 4,
            "downgraded": True,
            "policy": "first_responding",
            "lmutil_exe": lmutil_exe,
            "selected_server": None,
            "servers_tried": servers_tried,
            "reason": f"PRECHECK_FAILED_FAIL_CLOSED ({summary})",
        }

    issued = selected["issued"]
    in_use = selected["in_use"]
    avail = selected["available"]
    if avail >= req:
        return {
            "checked": True,
            "requested_cores": req,
            "approved_cores": req,
            "issued": issued,
            "in_use": in_use,
            "available": avail,
            "downgraded": False,
            "policy": "first_responding",
            "lmutil_exe": lmutil_exe,
            "selected_server": selected["server"],
            "servers_tried": servers_tried,
        }
    return {
        "checked": True,
        "requested_cores": req,
        "approved_cores": 4,
        "issued": issued,
        "in_use": in_use,
        "available": avail,
        "downgraded": True,
        "policy": "first_responding",
        "lmutil_exe": lmutil_exe,
        "selected_server": selected["server"],
        "servers_tried": servers_tried,
        "reason": f"INSUFFICIENT_ANSHPC_PRECHECK ({selected['server']}): need={req}, avail={avail}",
    }


def validate_and_normalize_plan(
    raw_plan: Dict[str, Any],
    override_slots: Optional[Sequence[str]] = None,
) -> Tuple[Dict[str, Any], List[str], List[str]]:
    """
    Validate atoms_plan, convert external MPa / ppm/C into boundary Pa / 1/C copies,
    and return (normalized_plan, errors, warnings).
    """
    errors: List[str] = []
    warnings: List[str] = []
    plan = copy.deepcopy(raw_plan)

    slots = list(override_slots) if override_slots is not None else list(plan.get("slots") or ALL_ORDERED_SLOTS)
    seen_slots: set[str] = set()
    last_slot_rank = -1
    for s in slots:
        if s not in ALL_ORDERED_SLOTS:
            errors.append(f"Unknown slot '{s}'. Valid slots: {ALL_ORDERED_SLOTS}")
            continue
        if s in seen_slots:
            errors.append(f"DUPLICATE_SLOT: slot '{s}' appears more than once in {slots}.")
        seen_slots.add(s)
        rk = ALL_ORDERED_SLOTS.index(s)
        if rk < last_slot_rank:
            errors.append(f"SLOT_OUT_OF_ORDER: slot '{s}' appears after a later slot in {slots}.")
        last_slot_rank = rk
    plan["slots"] = slots

    bnd = plan.get("boundary_and_load") or {}
    mats = plan.get("materials") or {}
    tref_c = float(bnd.get("tref_c", mats.get("tref_c", 175.0)))
    temp_c = float(bnd.get("temp_c", 30.0))
    if abs(temp_c - tref_c) <= 1e-6:
        errors.append(f"Zero delta-T prohibited: temp_c={temp_c} equals tref_c={tref_c}.")

    metro = plan.get("metrology") or {}
    msurf = str(metro.get("measure_surface", "bottom")).strip().lower()
    if msurf not in ("bottom", "top"):
        errors.append(f"metrology.measure_surface must be 'bottom' or 'top', got '{msurf}'.")

    body_map: Dict[str, str] = {}
    for mk in ("layer_materials", "body_materials", "body_map"):
        sub_m = mats.get(mk)
        if isinstance(sub_m, dict):
            for bk, mv in sub_m.items():
                body_map[str(bk)] = str(mv)
    if body_map:
        mats["body_map"] = body_map
    if "import_trace" in slots and not body_map:
        errors.append("materials.body_map cannot be empty when running 'import_trace' slot.")

    converted_defs: List[Dict[str, Any]] = []
    for m_def in mats.get("definitions") or []:
        m_name = str(m_def.get("name") or "").strip()
        temps = [float(x) for x in (m_def.get("temps_c") or [])]
        e_mpa = [float(x) for x in (m_def.get("youngs_mpa") or [])]
        nus = [float(x) for x in (m_def.get("poissons_ratio") or [])]
        ctes_ppm = [float(x) for x in (m_def.get("secant_cte_ppm") or [])]
        if not m_name or not temps or not (len(temps) == len(e_mpa) == len(nus) == len(ctes_ppm)):
            errors.append(f"Invalid material definition table for '{m_name or '<unnamed>'}'.")
            continue

        ctes_per_c: List[float] = []
        for t_pt, c_ppm in zip(temps, ctes_ppm):
            try:
                c_si, warn = M.ppm_to_per_c(c_ppm)
                ctes_per_c.append(c_si)
                if warn:
                    warnings.append(f"{m_name}@{t_pt}C: {warn} ({c_ppm} ppm/C)")
            except ValueError as ve:
                errors.append(f"Material '{m_name}'@{t_pt}C: {ve}")

        converted_defs.append({
            "material_name": m_name,
            "density_kg_m3": float(m_def.get("density_kg_m3", 1900.0)),
            "tref_c": tref_c,
            "temps_c": temps,
            "youngs_modulus_pa": [e * 1.0e6 for e in e_mpa],
            "poissons_ratio": nus,
            "secant_cte_per_c": ctes_per_c,
        })

    plan["_boundary_converted_materials"] = converted_defs
    return plan, errors, warnings


def _generate_mock_point_cloud(plan: Dict[str, Any]) -> List[List[float]]:
    """
    Deterministic thermo-elastic bi-material curvature approximation for --mock zero-license runs.
    Produces realistic parabolic warpage proportional to (CTE_emc - CTE_die) * (temp_c - tref_c).
    """
    geom = plan.get("geometry") or {}
    quarter_sym = bool(geom.get("quarter_symmetry", True))
    hx, hy = (geom.get("nominal_half_xy_mm") or [5.5, 5.75])[:2]
    hx, hy = float(hx), float(hy)

    bnd = plan["boundary_and_load"]
    dt_c = float(bnd["temp_c"]) - float(bnd["tref_c"])

    # Effective thermal mismatch curvature (cooling below Tref -> EMC shrinks more than Die/Substrate -> Crying +bow)
    eff_d_cte_ppm = 18.0
    for m_def in (plan.get("materials") or {}).get("definitions") or []:
        if "EMC" in str(m_def.get("name", "")).upper():
            ctes = m_def.get("secant_cte_ppm") or [18.0]
            eff_d_cte_ppm = float(ctes[0] if dt_c < 0 else ctes[-1]) - 6.0
            break

    # Center-to-corner deflection scale in um (~15-35 um for A-01 dimensions)
    r2_max = hx * hx + hy * hy
    peak_bow_um = -0.18 * eff_d_cte_ppm * (dt_c / 100.0) * (r2_max / 10.0)
    if abs(peak_bow_um) < 2.0:
        peak_bow_um = 12.0 if dt_c < 0 else -12.0

    nodes: List[List[float]] = []
    nx, ny = 20, 20
    x_start = 0.0 if quarter_sym else -hx
    y_start = 0.0 if quarter_sym else -hy
    x_span = hx if quarter_sym else 2.0 * hx
    y_span = hy if quarter_sym else 2.0 * hy

    msurf = str((plan.get("metrology") or {}).get("measure_surface", "bottom")).lower()
    z_coord = 0.68 if msurf == "top" else 0.0

    for ix in range(nx + 1):
        x = x_start + x_span * (ix / float(nx))
        for iy in range(ny + 1):
            y = y_start + y_span * (iy / float(ny))
            uz_um = peak_bow_um * (1.0 - (x * x + y * y) / max(r2_max, 1e-6))
            nodes.append([round(x, 6), round(y, 6), z_coord, round(uz_um, 6)])
    return nodes


def execute_warpage_plan(
    raw_plan: Dict[str, Any],
    out_dir: str,
    mock: bool = False,
    override_slots: Optional[Sequence[str]] = None,
    allow_safe_core_fallback: Optional[bool] = None,
    host: str = "127.0.0.1",
    port: int = 18080,
    client: Optional[Any] = None,
    auto: bool = True,
    pause_wait_fn: Optional[Any] = None,
    manage_wb: bool = False,
    bridge_wbjn: Optional[str] = None,
    resume: bool = False,
    ws_inject_fn: Optional[Any] = None,
) -> int:
    out_dir_abs = os.path.abspath(out_dir)
    result_json_path = os.path.join(out_dir_abs, "result.json")
    checkpoint_path = os.path.join(out_dir_abs, "checkpoint_manifest.json")

    if os.path.exists(result_json_path):
        # Completed PASS directories stay strictly immutable even with --resume!
        try:
            with open(result_json_path, "r", encoding="utf-8") as ef:
                prev_res = json.load(ef)
            if not resume or str(prev_res.get("status")) == "PASS":
                print(
                    f"[FAIL] Immutable output directory violation: {result_json_path} already exists.",
                    file=sys.stderr,
                )
                return EXIT_CONTRACT_ERROR
        except Exception:
            if not resume:
                print(
                    f"[FAIL] Immutable output directory violation: {result_json_path} already exists.",
                    file=sys.stderr,
                )
                return EXIT_CONTRACT_ERROR

    completed_slots: Dict[str, str] = {}
    ckpt_wbpj_path: str = ""
    if resume and os.path.isfile(checkpoint_path):
        try:
            with open(checkpoint_path, "r", encoding="utf-8") as cf:
                ckpt = json.load(cf)
            completed_slots = dict(ckpt.get("completed_slots") or {})
            ckpt_wbpj_path = str(ckpt.get("wbpj_path") or "").strip()
        except Exception:
            completed_slots = {}
    if resume and not ckpt_wbpj_path:
        req_prev_path = os.path.join(out_dir_abs, "request_plan.json")
        if os.path.isfile(req_prev_path):
            try:
                with open(req_prev_path, "r", encoding="utf-8") as rf_p:
                    ckpt_wbpj_path = str(json.load(rf_p).get("wbpj_path") or "").strip()
            except Exception:
                ckpt_wbpj_path = ""

    def _record_checkpoint(slot_key: str, receipt_file: str, wbpj_val: str = "") -> None:
        completed_slots[slot_key] = receipt_file
        payload_ckpt: Dict[str, Any] = {
            "updated_at_utc": _utc_now_iso(),
            "completed_slots": completed_slots,
        }
        eff_wbpj = str(wbpj_val or plan.get("wbpj_path") or ckpt_wbpj_path or "").strip()
        if eff_wbpj:
            payload_ckpt["wbpj_path"] = eff_wbpj
        _write_json(checkpoint_path, payload_ckpt)

    plan, errors, unit_warnings = validate_and_normalize_plan(raw_plan, override_slots=override_slots)
    if allow_safe_core_fallback is not None:
        plan.setdefault("solver", {})["allow_safe_core_fallback"] = bool(allow_safe_core_fallback)

    if errors:
        for e in errors:
            print(f"[FAIL] {e}", file=sys.stderr)
        return EXIT_CONTRACT_ERROR

    channel = str((plan.get("solve") or {}).get("channel") or "ws").strip().lower()
    if channel == "bridge":
        # P0-1: On Ansys 2020 R2 large models, solve via WB UI SendCommand deadlocks & freezes HUD.
        # Force solve slot onto WS injection channel unless explicitly overridden via allow_unsafe_bridge_solve.
        if not bool((plan.get("solver") or {}).get("allow_unsafe_bridge_solve", False)):
            channel = "ws"
            plan.setdefault("solve", {})["channel"] = "ws"

    lifecycle_mode = str((plan.get("lifecycle") or {}).get("mode") or "bridge").strip().lower()
    interact_cfg: Dict[str, str] = dict(plan.get("interact") or {})
    buddy_pause_slots = {"ed_materials", "solve", "results"} if lifecycle_mode == "buddy" else set()
    geom_cfg_pre = plan.get("geometry") or {}
    manual_geometry = bool(geom_cfg_pre.get("manual_geometry", False))
    mandatory_geom_pause = bool(geom_cfg_pre.get("pause_geometry", False) or manual_geometry or lifecycle_mode == "buddy")

    os.makedirs(out_dir_abs, exist_ok=True)
    receipts_dir = os.path.join(out_dir_abs, "slot_receipts")
    os.makedirs(receipts_dir, exist_ok=True)
    run_log_path = os.path.join(out_dir_abs, "run_log.txt")
    _bridge_ref: List[Any] = [None]

    def _log_run(tag: str, msg: str) -> None:
        line = f"{_utc_now_iso()} [{tag}] {msg}"
        try:
            with open(run_log_path, "a", encoding="utf-8") as lf:
                lf.write(line + "\n")
                lf.flush()
        except Exception:
            pass
        print(f"[{tag}] {msg}", flush=True)

    def _notify_hud(text: str, bg_rgb: Optional[List[int]] = None, log_evt: bool = False) -> None:
        br = _bridge_ref[0]
        if br is None:
            return
        if hasattr(br, "hud_status"):
            try:
                br.hud_status(text=text, bg_rgb=bg_rgb, run_dir=out_dir_abs)
            except Exception:
                pass
        if log_evt and hasattr(br, "log_event"):
            try:
                br.log_event(message=text, level="INFO")
            except Exception:
                pass

    def _maybe_pause(slot_label: str, mandatory: bool = False) -> None:
        want_pause = mandatory or (not auto) or (slot_label in buddy_pause_slots) or (interact_cfg.get(slot_label) == "pause")
        if want_pause:
            _log_run("PAUSE", f"waiting_{slot_label}.flag (mandatory={mandatory})")
            _notify_hud(f"暂停等待确认: {slot_label}", [219, 234, 254], log_evt=True)
            wait_for_slot_continue(
                out_dir_abs,
                slot_label,
                auto=False if want_pause else auto,
                mandatory=mandatory,
                wait_fn=pause_wait_fn,
            )
            _log_run("IRQ", f"continue_{slot_label}.flag received, resuming")
            _notify_hud(f"已恢复执行 (离开 {slot_label})", [255, 244, 206], log_evt=True)

    _log_run("STAGE", f"start case={plan.get('case_id', 'warpage_case')} mode={'mock' if mock else 'real_bridge'} resume={resume}")

    request_record = copy.deepcopy(plan)
    request_record["unit_warnings"] = unit_warnings
    request_record["requested_at_utc"] = _utc_now_iso()
    request_record["execution_mode"] = "mock" if mock else "real_bridge"
    _write_json(os.path.join(out_dir_abs, "request_plan.json"), request_record)

    slots = plan["slots"]
    case_id = str(plan.get("case_id", "warpage_case"))
    sys_name = str(plan.get("system_name", "SYS"))
    tref_c = float(plan["boundary_and_load"]["tref_c"])
    temp_c = float(plan["boundary_and_load"]["temp_c"])
    msurf = str(plan["metrology"]["measure_surface"]).lower()
    quarter_sym = bool((plan.get("geometry") or {}).get("quarter_symmetry", True))
    half_xy = tuple((plan.get("geometry") or {}).get("nominal_half_xy_mm") or [5.5, 5.75])
    nominal_span = (float(half_xy[0]), float(half_xy[1])) if quarter_sym else (2.0 * float(half_xy[0]), 2.0 * float(half_xy[1]))

    surface_nodes_path = os.path.join(out_dir_abs, "surface_nodes.json")
    fit_json_path = os.path.join(out_dir_abs, "fit.json")
    mesh_3d_path = os.path.join(out_dir_abs, "warpage_mesh_3d.json")
    views_dir = os.path.join(out_dir_abs, "views")
    html_3d_path = os.path.join(out_dir_abs, "warpage_3d.html")
    vtu_3d_path = os.path.join(out_dir_abs, "warpage_3d.vtu")
    metro_cfg = plan.get("metrology") or {}
    clim_min_um = metro_cfg.get("clim_min_um")
    clim_max_um = metro_cfg.get("clim_max_um")
    display_unit = str(metro_cfg.get("display_unit") or (plan.get("solver") or {}).get("result_unit") or "um").strip().lower()
    if display_unit not in ("um", "mm"):
        display_unit = "um"

    if mock:
        nodes = _generate_mock_point_cloud(plan)
        if mandatory_geom_pause:
            _maybe_pause("geometry", mandatory=True)
        for s in slots:
            rec_path = os.path.join(receipts_dir, f"{s}.json")
            if resume and s in completed_slots and os.path.isfile(rec_path):
                continue
            rec: Dict[str, Any] = {"slot_ok": True, "slot": s, "mock": True}
            if s == "import_trace" and geom_cfg_pre.get("anf_path"):
                rec["anf_staged"] = str(geom_cfg_pre["anf_path"])
            if s == "import_trace" and geom_cfg_pre.get("scdoc_path"):
                rec["scdoc_source"] = str(geom_cfg_pre["scdoc_path"])
            _write_json(rec_path, rec)
            _record_checkpoint(s, rec_path)
            _maybe_pause(s)
        _write_json(
            surface_nodes_path,
            {
                "measure_surface": msurf,
                "surface_scope_source": f"mock:{msurf}",
                "quarter_symmetry": quarter_sym,
                "node_count": len(nodes),
                "nodes": nodes,
            },
        )
        surf_metrics = M.compute_surface_metrics(nodes, quarter_symmetry=quarter_sym, nominal_xy_mm=nominal_span)
        fit_info: Optional[Dict[str, Any]] = None
        if len(nodes) >= 6:
            try:
                fit_info = M.fit_warpage_surface(nodes)
                _write_json(fit_json_path, fit_info)
            except Exception:
                fit_info = None
        mock_mesh_3d = V3D.build_mock_mesh_3d(plan, nodes)
        _write_json(mesh_3d_path, mock_mesh_3d)
        v_meta: Dict[str, Any] = {
            "case_id": case_id,
            "temp_c": temp_c,
            "tref_c": tref_c,
            "measure_surface": msurf,
            "display_unit": display_unit,
            "uz_max_um": surf_metrics["uz_max_um"],
            "uz_min_um": surf_metrics["uz_min_um"],
            "uz_range_um": surf_metrics["uz_range_um"],
            "signed_bow_um": surf_metrics["signed_bow_um"],
            "mesh_nodes": len(nodes) * 4,
            "mesh_elements": len(nodes),
        }
        if clim_min_um is not None:
            v_meta["clim_min_um"] = float(clim_min_um)
        if clim_max_um is not None:
            v_meta["clim_max_um"] = float(clim_max_um)
        V3D.export_warpage_html(mock_mesh_3d, v_meta, html_3d_path)
        V3D.export_warpage_vtu(mock_mesh_3d, vtu_3d_path)
        png_views = {
            "iso": V3D.write_mock_contour_png(os.path.join(views_dir, "contour_iso.png"), seed_shift=0.0),
            "top": V3D.write_mock_contour_png(os.path.join(views_dir, "contour_top.png"), seed_shift=0.08),
            "bottom": V3D.write_mock_contour_png(os.path.join(views_dir, "contour_bottom.png"), seed_shift=-0.08),
            "side": V3D.write_mock_contour_png(os.path.join(views_dir, "contour_side.png"), seed_shift=0.04),
        }
        mat_verdict = "VERIFIED"
        mat_status = M.audit_material_status(mat_verdict)
        health = M.evaluate_solve_health(
            temp_c=temp_c,
            tref_c=tref_c,
            uz_range_um=surf_metrics["uz_range_um"],
            thermal_condition_count=1,
            surface_node_count=len(nodes),
            reaction_force_z_n=0.0,
            uz_max_um=surf_metrics["uz_max_um"],
            uz_min_um=surf_metrics["uz_min_um"],
        )
        overall_status = "PASS" if (mat_status == "PASS" and health["status"].startswith("PASS")) else "AUDIT_FAILED"
        _write_json(
            os.path.join(out_dir_abs, "actual_model_state.json"),
            {
                "mode": "mock",
                "tref_c": tref_c,
                "temp_c": temp_c,
                "material_audit_verdict": mat_verdict,
                "material_audit_status": mat_status,
                "thermal_condition_count": 1,
                "mesh_nodes": len(nodes) * 4,
                "mesh_elements": len(nodes),
            },
        )
        result_payload = {
            "schema_version": "1.0",
            "case_id": case_id,
            "status": overall_status,
            "source": "mock",
            "tref_c": tref_c,
            "temp_c": temp_c,
            "measure_surface": msurf,
            "display_unit": display_unit,
            "clim_min_um": float(clim_min_um) if clim_min_um is not None else None,
            "clim_max_um": float(clim_max_um) if clim_max_um is not None else None,
            "uz_max_um": surf_metrics["uz_max_um"],
            "uz_min_um": surf_metrics["uz_min_um"],
            "uz_range_um": surf_metrics["uz_range_um"],
            "signed_bow_um": surf_metrics["signed_bow_um"],
            "best_fit_plane_range_um": surf_metrics["best_fit_plane_range_um"],
            "best_fit_plane_rms_um": surf_metrics["best_fit_plane_rms_um"],
            "fit": fit_info,
            "diagnostic_all_bodies": {
                "dd_all_uz_max_um": round(surf_metrics["uz_max_um"] + 0.15, 4),
                "dd_all_uz_min_um": round(surf_metrics["uz_min_um"] - 0.15, 4),
                "dd_all_uz_range_um": round(surf_metrics["uz_range_um"] + 0.30, 4),
            },
            "mesh_fingerprint": {"nodes": len(nodes) * 4, "elements": len(nodes)},
            "material_audit": {"verdict": mat_verdict, "status": mat_status},
            "health_check": health,
            "visual_artifacts": {
                "html_3d": html_3d_path,
                "vtu_3d": vtu_3d_path,
                "mesh_3d_json": mesh_3d_path,
                "png_views": png_views,
            },
            "unit_warnings": unit_warnings,
        }
        _write_json(result_json_path, result_payload)
        return EXIT_OK if overall_status == "PASS" else EXIT_MODEL_AUDIT_FAIL

    # Real Ansys 2020 R2 Bridge Execution (optionally self-managed WB lifecycle)
    solve_timeout_sec = float((plan.get("solver") or {}).get("solve_timeout_sec", 1200.0))
    wb_proc_record: Optional[Dict[str, Any]] = None
    owns_wb = False
    bridge = client

    # P0-4: Recover prior wbpj_path on --resume so managed WB / bridge reopens the saved project
    resume_wbpj = str(
        (plan.get("lifecycle") or {}).get("reuse_wbpj")
        or plan.get("wbpj_path")
        or ckpt_wbpj_path
        or ""
    ).strip()
    if resume:
        if resume_wbpj:
            plan.setdefault("lifecycle", {})["reuse_wbpj"] = resume_wbpj
            plan["wbpj_path"] = resume_wbpj
        elif manage_wb:
            _write_json(
                os.path.join(out_dir_abs, "fail_diag.json"),
                {
                    "failure_category": "RESUME_WBPJ_NOT_FOUND",
                    "error": "--resume with --manage-wb requires a prior wbpj_path in checkpoint_manifest.json, request_plan.json, or --reuse-wbpj.",
                    "timestamp_utc": _utc_now_iso(),
                },
            )
            _log_run("FAIL", "RESUME_WBPJ_NOT_FOUND: cannot resume managed WB without prior wbpj_path")
            return EXIT_CONTRACT_ERROR

    if bridge is None and (manage_wb or lifecycle_mode in ("scratch", "buddy")):
        import wb_lifecycle as WBL
        default_wbjn = os.path.join(REPO_ROOT, "ansys_bridge", "bridge_server.wbjn")
        wbjn_path = bridge_wbjn or default_wbjn
        wb_info = WBL.launch_managed_wb(
            run_dir=out_dir_abs,
            bridge_wbjn=wbjn_path,
            wbpj_path=(resume_wbpj if (resume and resume_wbpj) else None),
            port=port,
            mock=False,
        )
        port = int(wb_info["port"])
        wb_proc_record = wb_info.get("process_record")
        owns_wb = True
        bridge = Ansys2020BridgeClient(host=host, port=port, timeout=solve_timeout_sec)
        for _ in range(120):
            try:
                bridge.ping()
                break
            except Exception:
                time.sleep(1.0)
    elif bridge is None:
        bridge = Ansys2020BridgeClient(host=host, port=port, timeout=solve_timeout_sec)
    _bridge_ref[0] = bridge

    try:
        bridge.ping()
    except Exception as conn_err:
        if owns_wb and wb_proc_record is not None:
            import wb_lifecycle as WBL
            WBL.graceful_close_wb(bridge, proc_record=wb_proc_record, save_before_close=False, kill_own_tree=True)
        _write_json(
            os.path.join(out_dir_abs, "fail_diag.json"),
            {"failure_category": "BRIDGE_UNREACHABLE", "error": str(conn_err), "host": host, "port": port},
        )
        print(f"[FAIL] Cannot connect to Ansys Bridge at {host}:{port}: {conn_err}", file=sys.stderr)
        return EXIT_BRIDGE_UNREACHABLE

    current_slot = "bootstrap"
    slot_receipts: Dict[str, Any] = {}
    _notify_hud(f"正在初始化任务: {case_id}", [255, 244, 206], log_evt=True)
    try:
        reuse_wbpj = str((plan.get("lifecycle") or {}).get("reuse_wbpj") or "").strip()
        if reuse_wbpj and hasattr(bridge, "open_project"):
            _log_run("BRIDGE", f"open_project {reuse_wbpj}")
            bridge.open_project(reuse_wbpj)
        proj_info = bridge.inspect_project()
        existing_sys = {s["name"] for s in (proj_info.get("systems") or [])}
        geom_cfg = plan.get("geometry") or {}
        anf_raw = str(geom_cfg.get("anf_path") or "").strip()
        has_scdoc = geom_cfg.get("source") == "geometry_file" and bool(geom_cfg.get("scdoc_path"))

        if sys_name not in existing_sys:
            created = bridge.create_static_structural(display_name=case_id)
            sys_name = str(created["system_name"])
            plan["system_name"] = sys_name

            if anf_raw:
                if not os.path.isfile(anf_raw):
                    raise FileNotFoundError(f"ANF file not found: {anf_raw}")
                staged_dir = os.path.join(out_dir_abs, "staged_inputs")
                os.makedirs(staged_dir, exist_ok=True)
                staged_anf = os.path.join(staged_dir, os.path.basename(anf_raw))
                shutil.copy2(anf_raw, staged_anf)
                ed_disp = f"ED_{os.path.splitext(os.path.basename(anf_raw))[0]}"
                ed_res = bridge.create_external_data(ed_disp, staged_anf)
                tr_target = str(geom_cfg.get("external_data_target_component") or "Model")
                tr_res = bridge.transfer_external_data_to_setup(
                    str(ed_res["system_name"]), sys_name, target_component=tr_target
                )
                slot_receipts["external_data"] = {
                    "source_system": ed_res["system_name"],
                    "staged_anf": staged_anf,
                    "target_component": tr_target,
                    "transfer_receipt": tr_res,
                }

            if manual_geometry:
                # Skip automatic geometry creation; human supplies geometry during mandatory geometry pause
                pass
            elif has_scdoc:
                staged_dir = os.path.join(out_dir_abs, "staged_inputs")
                os.makedirs(staged_dir, exist_ok=True)
                src_geom = str(geom_cfg["scdoc_path"])
                if not os.path.isfile(src_geom):
                    raise FileNotFoundError(f"SCDOC file not found: {src_geom}")
                staged_geom = os.path.join(staged_dir, os.path.basename(src_geom))
                shutil.copy2(src_geom, staged_geom)
                bridge.import_geometry_file(staged_geom, system_name=sys_name)
            else:
                p_args = dict(geom_cfg.get("parametric_params") or {})
                bridge.build_parametric_sip_1q(system_name=sys_name, **p_args)
        else:
            if anf_raw or has_scdoc:
                raise ValueError(
                    f"REUSE_SYSTEM_INPUT_CONFLICT: system '{sys_name}' already exists; "
                    "refusing to silently ignore --anf/--scdoc (create a new system or omit --anf/--scdoc)."
                )

        if mandatory_geom_pause:
            _maybe_pause("geometry", mandatory=True)

        wbpj_hint = str(
            plan.get("wbpj_path")
            or proj_info.get("wbpj_path")
            or proj_info.get("project_path")
            or ""
        ).strip()
        # Ensure managed blank projects have a concrete .wbpj path so MECH/solve.out is discoverable
        if owns_wb and not wbpj_hint and hasattr(bridge, "save_project"):
            managed_wbpj = os.path.join(out_dir_abs, f"{case_id}.wbpj")
            try:
                sv = bridge.save_project(wbpj_path=managed_wbpj, overwrite=True)
                wbpj_hint = str((sv or {}).get("wbpj_path") or managed_wbpj)
            except Exception:
                pass
        # #15: Always sync resolved wbpj_path back to request_plan.json (both managed & reused projects)
        if wbpj_hint:
            plan["wbpj_path"] = wbpj_hint
            request_record["wbpj_path"] = wbpj_hint
            _write_json(os.path.join(out_dir_abs, "request_plan.json"), request_record)

        bootstrap_receipt = {
            "slot_ok": True,
            "slot": "bootstrap",
            "system_name": sys_name,
            "reused_existing_system": sys_name in existing_sys,
            "wbpj_path": wbpj_hint or None,
            "anf_path": anf_raw or None,
            "scdoc_path": str(geom_cfg.get("scdoc_path")) if has_scdoc else None,
            "external_data": slot_receipts.get("external_data"),
        }
        slot_receipts["bootstrap"] = bootstrap_receipt
        _write_json(os.path.join(receipts_dir, "bootstrap.json"), bootstrap_receipt)
        _log_run("PROG", f"bootstrap done: system={sys_name}, wbpj={wbpj_hint or '<unknown>'}, anf={bool(anf_raw)}, scdoc={has_scdoc}")

        if "ed_materials" in slots:
            current_slot = "ed_materials"
            ed_rec_path = os.path.join(receipts_dir, "ed_materials.json")
            if resume and "ed_materials" in completed_slots and os.path.isfile(ed_rec_path):
                with open(ed_rec_path, "r", encoding="utf-8") as edf_prev:
                    slot_receipts["ed_materials"] = json.load(edf_prev)
                _log_run("PROG", "resume skipping completed slot: ed_materials")
            else:
                _log_run("PROG", f"running slot: ed_materials (system={sys_name})")
                _notify_hud(f"正在同步 Engineering Data ({sys_name})", [255, 244, 206])
                mats_blk = plan.get("materials") or {}
                if mats_blk.get("import_xml_path") and hasattr(bridge, "ed_import_xml"):
                    bridge.ed_import_xml(xml_path=str(mats_blk["import_xml_path"]), system_name=sys_name)
                for del_m in (mats_blk.get("delete_materials") or []):
                    if hasattr(bridge, "ed_delete_material"):
                        bridge.ed_delete_material(material_name=str(del_m), system_name=sys_name)
                ed_snaps = []
                for conv_mat in plan.get("_boundary_converted_materials") or []:
                    snap = bridge.ed_upsert_material(system_name=sys_name, **conv_mat)
                    ed_snaps.append(snap)
                if mats_blk.get("export_xml_path") and hasattr(bridge, "ed_export_xml"):
                    bridge.ed_export_xml(xml_path=str(mats_blk["export_xml_path"]), system_name=sys_name)
                sync_res = bridge.sync_and_open_mechanical(system_name=sys_name)
                ed_receipt = {"slot_ok": True, "slot": "ed_materials", "materials_synced": len(ed_snaps), "sync": sync_res}
                slot_receipts["ed_materials"] = ed_receipt
                _write_json(ed_rec_path, ed_receipt)
                _record_checkpoint("ed_materials", ed_rec_path, wbpj_val=wbpj_hint)
                _maybe_pause("ed_materials")

        mech_slots = [s for s in slots if s in SB.VALID_MECH_SLOTS]
        wbpj_hint = str(
            plan.get("wbpj_path")
            or proj_info.get("wbpj_path")
            or proj_info.get("project_path")
            or ""
        ).strip()
        for s_name in mech_slots:
            current_slot = s_name
            slot_out_path = os.path.join(receipts_dir, f"{s_name}.json")
            if resume and s_name in completed_slots and os.path.isfile(slot_out_path):
                with open(slot_out_path, "r", encoding="utf-8") as rf_prev:
                    slot_receipts[s_name] = json.load(rf_prev)
                _log_run("PROG", f"resume skipping completed slot: {s_name}")
                continue
            _log_run("SOLVE" if s_name == "solve" else "PROG", f"running slot: {s_name} (system={sys_name}, channel={'ws' if s_name == 'solve' else 'bridge'})")
            _notify_hud(f"正在执行槽位: {s_name} ({sys_name})", [255, 244, 206])
            if s_name == "solve":
                req_c_pre = int((plan.get("solver") or {}).get("cores", 4))
                if req_c_pre > 4 and bool((plan.get("solver") or {}).get("hpc_precheck", True)):
                    srv_cfg = plan.get("solver") or {}
                    pre_res = probe_hpc_licenses(
                        req_c_pre,
                        per_server_timeout_s=float(srv_cfg.get("hpc_lmstat_timeout_s", 10.0)),
                        deadline_s=float(srv_cfg.get("hpc_precheck_deadline_s", 30.0)),
                    )
                    slot_receipts["hpc_precheck"] = pre_res
                    _write_json(os.path.join(receipts_dir, "hpc_precheck.json"), pre_res)
                    if pre_res.get("downgraded"):
                        plan.setdefault("solver", {}).update({"cores": int(pre_res["approved_cores"])})
                        if pre_res.get("available") is not None:
                            plan["solver"].update({"hpc_capacity": int(pre_res["available"])})
                        pre_set_out = os.path.join(receipts_dir, "settings_precheck.json")
                        pre_set_code = SB.bundle_mech_slot("settings", plan, pre_set_out)
                        bridge.run_mech_slot(
                            slot_name="settings",
                            script_code=pre_set_code,
                            result_file=pre_set_out,
                            system_name=sys_name,
                            refresh_model=False,
                        )
            slot_out_path = os.path.join(receipts_dir, f"{s_name}.json")
            script_code = SB.bundle_mech_slot(
                slot_name=s_name,
                plan=plan,
                result_json_path=slot_out_path,
                extra_paths={
                    "surface_nodes_path": surface_nodes_path,
                    "mesh_3d_path": mesh_3d_path,
                    "views_dir": views_dir,
                },
            )
            solve_start_ts = time.time() if s_name == "solve" else 0.0
            wd_stop = threading.Event()
            wd_thread: Optional[threading.Thread] = None
            if s_name == "solve":
                wd_interval = float((plan.get("solver") or {}).get("watchdog_interval_s", 30.0))
                wd_stall_s = float((plan.get("solver") or {}).get("watchdog_stall_s", 600.0))
                wd_solve_out = (plan.get("solver") or {}).get("solve_out_path") or resolve_solve_out_path(wbpj_hint, sys_name)

                def _watchdog_loop() -> None:
                    last_seen = time.time()
                    last_sz = os.path.getsize(wd_solve_out) if (wd_solve_out and os.path.isfile(wd_solve_out)) else -1
                    while not wd_stop.wait(max(0.05, min(60.0, wd_interval))):
                        elapsed_s = int(time.time() - solve_start_ts)
                        cur_sz = os.path.getsize(wd_solve_out) if (wd_solve_out and os.path.isfile(wd_solve_out)) else -1
                        last_ln = ""
                        if wd_solve_out and os.path.isfile(wd_solve_out) and cur_sz > 0:
                            try:
                                with open(wd_solve_out, "rb") as sof:
                                    sof.seek(max(0, cur_sz - 512))
                                    tail_lines = [ln.strip() for ln in sof.read().decode("utf-8", errors="replace").splitlines() if ln.strip()]
                                    if tail_lines:
                                        last_ln = tail_lines[-1][:80]
                            except Exception:
                                pass
                        _log_run("SOLVE", f"heartbeat elapsed={elapsed_s}s solve_out_bytes={cur_sz} {('last=' + last_ln) if last_ln else ''}".strip())
                        if cur_sz != last_sz and cur_sz >= 0:
                            last_sz = cur_sz
                            last_seen = time.time()
                        elif (time.time() - last_seen) >= wd_stall_s:
                            _log_run(
                                "WARN",
                                f"PROGRESS_STALL: solve has had no solve.out growth for {int(time.time() - last_seen)}s (path={wd_solve_out or 'unknown'})",
                            )

                if wd_interval > 0:
                    wd_thread = threading.Thread(target=_watchdog_loop, name="solve_progress_watchdog", daemon=True)
                    wd_thread.start()

            def _exec_slot_script(code_to_run: str) -> Dict[str, Any]:
                if s_name == "solve":
                    # P0-1: solve slot MUST run off the WB UI thread (never via bridge SendCommand).
                    if ws_inject_fn is not None:
                        return ws_inject_fn(
                            slot_name="solve",
                            script_code=code_to_run,
                            result_json_path=slot_out_path,
                            host=host,
                            timeout_sec=solve_timeout_sec,
                        )
                    import ws_inject as WSI
                    explicit_ws = (plan.get("solve") or {}).get("ws_port")
                    env_ws = os.environ.get("ANSYS_MECH_WS_PORT", "").strip()
                    if explicit_ws or env_ws.isdigit():
                        return WSI.inject_mech_slot_ws(
                            slot_name="solve",
                            script_code=code_to_run,
                            result_json_path=slot_out_path,
                            host=host,
                            ws_port=explicit_ws,
                            timeout_sec=solve_timeout_sec,
                        )
                    if hasattr(bridge, "ensure_mech_listener"):
                        _log_run("BRIDGE", f"ensure_mech_listener (system={sys_name})")
                        ln_info = bridge.ensure_mech_listener(system_name=sys_name)
                        m_port = int(ln_info["mech_port"])
                        _log_run("SOLVE", f"dispatching solve off WB UI thread -> mech_direct_tcp:{m_port}")
                        return WSI.inject_mech_slot_direct_tcp(
                            slot_name="solve",
                            script_code=code_to_run,
                            result_json_path=slot_out_path,
                            mech_port=m_port,
                            host=host,
                            timeout_sec=solve_timeout_sec,
                        )
                    return WSI.inject_mech_slot_ws(
                        slot_name="solve",
                        script_code=code_to_run,
                        result_json_path=slot_out_path,
                        host=host,
                        ws_port=None,
                        timeout_sec=solve_timeout_sec,
                    )
                return bridge.run_mech_slot(
                    slot_name=s_name,
                    script_code=code_to_run,
                    result_file=slot_out_path,
                    system_name=sys_name,
                    refresh_model=False,
                )

            try:
                resp = _exec_slot_script(script_code)
            except Exception as slot_err:
                req_cores = int((plan.get("solver") or {}).get("cores", 4))
                allow_fb = bool((plan.get("solver") or {}).get("allow_safe_core_fallback", False))
                solve_out_path = (
                    (plan.get("solver") or {}).get("solve_out_path")
                    or resolve_solve_out_path(wbpj_hint, sys_name)
                )
                if s_name == "solve":
                    if not solve_out_path:
                        hpc_info = {"matched": False, "path": None, "reason": "SOLVE_OUT_PATH_UNKNOWN"}
                    else:
                        hpc_info = parse_hpc_license_from_solve_out(solve_out_path, min_mtime=solve_start_ts)
                else:
                    hpc_info = {"matched": False}
                hpc_hit = _is_hpc_core_limit_error(str(slot_err), req_cores) or (
                    req_cores > 4 and bool(hpc_info.get("matched"))
                )
                if s_name == "solve" and allow_fb and hpc_hit:
                    avail_lic = hpc_info.get("available")
                    safe_cores = compute_hpc_fallback_cores(req_cores, avail_lic)
                    plan.setdefault("solver", {}).update({"cores": safe_cores})
                    if avail_lic is not None:
                        plan["solver"].update({"hpc_capacity": int(avail_lic)})
                    _write_json(
                        os.path.join(out_dir_abs, "autofix_note.json"),
                        {
                            "reason": "HPC_PARALLEL_CORE_LIMIT",
                            "original_cores": req_cores,
                            "fallback_cores": safe_cores,
                            "avail": avail_lic,
                            "whybad": hpc_info.get("whybad", ""),
                            "solve_out_path": solve_out_path,
                            "solve_out_excerpt": hpc_info.get("excerpt", ""),
                            "original_error": str(slot_err),
                            "timestamp_utc": _utc_now_iso(),
                        },
                    )
                    set_out = os.path.join(receipts_dir, "settings_autofix.json")
                    set_code = SB.bundle_mech_slot("settings", plan, set_out)
                    bridge.run_mech_slot(
                        slot_name="settings",
                        script_code=set_code,
                        result_file=set_out,
                        system_name=sys_name,
                        refresh_model=False,
                    )
                    retry_code = SB.bundle_mech_slot(
                        slot_name="solve",
                        plan=plan,
                        result_json_path=slot_out_path,
                        extra_paths={"surface_nodes_path": surface_nodes_path},
                    )
                    resp = _exec_slot_script(retry_code)
                else:
                    if s_name == "solve":
                        setattr(slot_err, "_hpc_info", hpc_info)
                    raise
            finally:
                wd_stop.set()
                if wd_thread is not None:
                    wd_thread.join(timeout=1.0)
            _log_run("PROG", f"completed slot: {s_name}")
            slot_receipts[s_name] = resp.get("slot_data") or resp
            _record_checkpoint(s_name, slot_out_path, wbpj_val=wbpj_hint)
            # #14: Early fail-closed right after import_trace when --anf was requested (do NOT waste mesh/solve/results)
            if s_name == "import_trace" and anf_raw:
                tr_st = str((slot_receipts.get("import_trace") or {}).get("trace_status") or "")
                if tr_st != "IMPORTED":
                    _write_json(
                        os.path.join(out_dir_abs, "fail_diag.json"),
                        {
                            "failure_category": "TRACE_NOT_IMPORTED",
                            "failed_slot": "import_trace",
                            "error": f"ANF '{anf_raw}' was requested, but import_trace returned trace_status='{tr_st}' (early abort before mesh/solve).",
                            "external_data": slot_receipts.get("external_data"),
                            "trace_candidates": (slot_receipts.get("import_trace") or {}).get("trace_candidates") or [],
                            "tree_dump": (slot_receipts.get("import_trace") or {}).get("tree_dump") or [],
                            "timestamp_utc": _utc_now_iso(),
                        },
                    )
                    _log_run("FAIL", f"TRACE_NOT_IMPORTED (early abort at import_trace): trace_status={tr_st}")
                    return EXIT_MODEL_AUDIT_FAIL
            _maybe_pause(s_name)

    except Exception as exec_err:
        err_msg = str(exec_err)
        hpc_meta = getattr(exec_err, "_hpc_info", None)
        if hpc_meta and hpc_meta.get("matched"):
            _write_json(
                os.path.join(out_dir_abs, "fail_diag.json"),
                {
                    "failure_category": "HPC_CORES",
                    "failed_slot": current_slot,
                    "error": err_msg,
                    "hpc_info": hpc_meta,
                    "solve_out_excerpt": hpc_meta.get("excerpt", ""),
                    "timestamp_utc": _utc_now_iso(),
                },
            )
            write_ai_context(out_dir_abs, current_slot, err_msg)
            print(f"[FAIL:HPC_CORES] {err_msg}", file=sys.stderr)
            return EXIT_SOLVER_FAIL
        if _is_license_blocked_error(err_msg):
            _write_json(
                os.path.join(out_dir_abs, "fail_diag.json"),
                {
                    "failure_category": "BLOCKED_LICENSE",
                    "failed_slot": current_slot,
                    "error": err_msg,
                    "retry_attempted": False,
                    "timestamp_utc": _utc_now_iso(),
                },
            )
            print(f"[BLOCKED_LICENSE] {err_msg}", file=sys.stderr)
            return EXIT_BLOCKED_LICENSE

        _write_json(
            os.path.join(out_dir_abs, "fail_diag.json"),
            {
                "failure_category": "SOLVER_OR_SLOT_ERROR",
                "failed_slot": current_slot,
                "error": err_msg,
                "solve_out_check": hpc_meta,
                "remote_traceback": getattr(exec_err, "remote_traceback", ""),
                "timestamp_utc": _utc_now_iso(),
            },
        )
        write_ai_context(out_dir_abs, current_slot, err_msg)
        print(f"[FAIL] Slot '{current_slot}' failed: {err_msg}", file=sys.stderr)
        return EXIT_SOLVER_FAIL
    finally:
        if owns_wb and wb_proc_record is not None:
            import wb_lifecycle as WBL
            close_res = WBL.graceful_close_wb(bridge, proc_record=wb_proc_record, save_before_close=True, kill_own_tree=True)
            _write_json(os.path.join(out_dir_abs, "close_report.json"), close_res)
            print(
                f"[CLOSE] shutdown_sent={close_res.get('shutdown_sent')} "
                f"exited_gracefully={close_res.get('exited_gracefully')} "
                f"force_killed={close_res.get('force_killed')} "
                f"terminated_own_pid={close_res.get('terminated_own_pid')}",
                flush=True,
            )

    # Post-solve fail-closed verification & metrics assembly
    it_data = slot_receipts.get("import_trace") or {}
    res_data = slot_receipts.get("results") or {}

    # Fail-closed P0-1: if --anf was requested, trace_status MUST be IMPORTED (never silent PASS)
    if anf_raw and "import_trace" in slots and str(it_data.get("trace_status") or "") != "IMPORTED":
        _write_json(
            os.path.join(out_dir_abs, "fail_diag.json"),
            {
                "failure_category": "TRACE_NOT_IMPORTED",
                "error": f"ANF '{anf_raw}' was requested, but import_trace returned trace_status='{it_data.get('trace_status')}'.",
                "external_data": slot_receipts.get("external_data"),
                "trace_candidates": it_data.get("trace_candidates") or [],
                "timestamp_utc": _utc_now_iso(),
            },
        )
        print(
            f"[FAIL:TRACE_NOT_IMPORTED] --anf requested but trace_status={it_data.get('trace_status')}",
            file=sys.stderr,
        )
        return EXIT_MODEL_AUDIT_FAIL

    mat_verdict = it_data.get("material_audit_verdict", "NOT_READ_BACK") if "import_trace" in slots else "VERIFIED"
    mat_status = M.audit_material_status(mat_verdict)

    if not os.path.isfile(surface_nodes_path):
        _write_json(
            os.path.join(out_dir_abs, "fail_diag.json"),
            {"failure_category": "MISSING_SURFACE_NODES", "error": "results slot did not produce surface_nodes.json"},
        )
        return EXIT_MODEL_AUDIT_FAIL

    with open(surface_nodes_path, "r", encoding="utf-8") as sf:
        sn_payload = json.load(sf)
    nodes = sn_payload.get("nodes") or []
    surf_metrics = M.compute_surface_metrics(nodes, quarter_symmetry=quarter_sym, nominal_xy_mm=nominal_span)
    fit_info_real: Optional[Dict[str, Any]] = None
    if len(nodes) >= 6:
        try:
            fit_info_real = M.fit_warpage_surface(nodes)
            _write_json(fit_json_path, fit_info_real)
        except Exception:
            fit_info_real = None

    # Prefer Mechanical probe exact extrema while verifying consistency with point cloud
    uz_max_um = float(res_data.get("uz_max_um", surf_metrics["uz_max_um"]))
    uz_min_um = float(res_data.get("uz_min_um", surf_metrics["uz_min_um"]))
    uz_range_um = float(res_data.get("uz_range_um", surf_metrics["uz_range_um"]))
    tc_count = int(res_data.get("thermal_condition_count", (it_data.get("thermal_condition") or {}).get("active_count", 0)))
    rxn_fz = float(res_data.get("reaction_force_z_n", 0.0))

    health = M.evaluate_solve_health(
        temp_c=temp_c,
        tref_c=tref_c,
        uz_range_um=uz_range_um,
        thermal_condition_count=tc_count,
        surface_node_count=len(nodes),
        reaction_force_z_n=rxn_fz,
        uz_max_um=uz_max_um,
        uz_min_um=uz_min_um,
    )

    actual_state = {
        "mode": "real_solve",
        "system_name": sys_name,
        "tref_c": tref_c,
        "temp_c": temp_c,
        "material_audit_verdict": mat_verdict,
        "material_audit_status": mat_status,
        "material_records": it_data.get("material_records", []),
        "thermal_condition_count": tc_count,
        "mesh_nodes": int(res_data.get("mesh_nodes", 0)),
        "mesh_elements": int(res_data.get("mesh_elements", 0)),
    }
    _write_json(os.path.join(out_dir_abs, "actual_model_state.json"), actual_state)

    if mat_status != "PASS" or not health["status"].startswith("PASS"):
        flag_path = os.path.join(out_dir_abs, "MODEL_STATE_CHANGED.flag")
        _write_json(flag_path, {"material_status": mat_status, "health": health})
        overall_status = mat_status if mat_status != "PASS" else health["status"]
    else:
        overall_status = "PASS"

    # Build interactive WebGL 3D HTML & VTU strictly from extracted warpage_mesh_3d.json.
    # Never fabricate mock 3D geometry and publish it under source="real_solve".
    real_mesh_3d: Optional[Dict[str, Any]] = None
    mesh_3d_status = "OK"
    if os.path.isfile(mesh_3d_path):
        with open(mesh_3d_path, "r", encoding="utf-8") as m3f:
            real_mesh_3d = json.load(m3f)
    else:
        mesh_3d_status = "MESH_3D_MISSING"

    v_meta_real: Dict[str, Any] = {
        "case_id": case_id,
        "temp_c": temp_c,
        "tref_c": tref_c,
        "measure_surface": msurf,
        "display_unit": display_unit,
        "uz_max_um": round(uz_max_um, 4),
        "uz_min_um": round(uz_min_um, 4),
        "uz_range_um": round(uz_range_um, 4),
        "signed_bow_um": surf_metrics["signed_bow_um"],
        "mesh_nodes": int(res_data.get("mesh_nodes", 0)),
        "mesh_elements": int(res_data.get("mesh_elements", 0)),
    }
    if clim_min_um is not None:
        v_meta_real["clim_min_um"] = float(clim_min_um)
    if clim_max_um is not None:
        v_meta_real["clim_max_um"] = float(clim_max_um)
    if real_mesh_3d is not None:
        V3D.export_warpage_html(real_mesh_3d, v_meta_real, html_3d_path)
        V3D.export_warpage_vtu(real_mesh_3d, vtu_3d_path)
    raw_png_views = res_data.get("png_views") or {}
    clean_png_views = {k: v for k, v in raw_png_views.items() if k in ("iso", "top", "bottom", "side") and isinstance(v, str)}

    result_payload = {
        "schema_version": "1.0",
        "case_id": case_id,
        "system_name": sys_name,
        "status": overall_status,
        "source": "real_solve",
        "mesh_3d_status": mesh_3d_status,
        "tref_c": tref_c,
        "temp_c": temp_c,
        "measure_surface": msurf,
        "display_unit": display_unit,
        "clim_min_um": float(clim_min_um) if clim_min_um is not None else None,
        "clim_max_um": float(clim_max_um) if clim_max_um is not None else None,
        "uz_max_um": round(uz_max_um, 4),
        "uz_min_um": round(uz_min_um, 4),
        "uz_range_um": round(uz_range_um, 4),
        "signed_bow_um": surf_metrics["signed_bow_um"],
        "best_fit_plane_range_um": surf_metrics["best_fit_plane_range_um"],
        "best_fit_plane_rms_um": surf_metrics["best_fit_plane_rms_um"],
        "fit": fit_info_real,
        "diagnostic_all_bodies": res_data.get("diagnostic_all_bodies", {}),
        "mesh_fingerprint": {
            "nodes": int(res_data.get("mesh_nodes", 0)),
            "elements": int(res_data.get("mesh_elements", 0)),
        },
        "material_audit": {"verdict": mat_verdict, "status": mat_status},
        "health_check": health,
        "wbpj_path": plan.get("wbpj_path") or wbpj_hint or None,
        "hpc_precheck": slot_receipts.get("hpc_precheck"),
        "visual_artifacts": {
            "html_3d": html_3d_path,
            "vtu_3d": vtu_3d_path,
            "mesh_3d_json": mesh_3d_path,
            "png_views": clean_png_views,
        },
        "unit_warnings": unit_warnings,
    }
    _write_json(result_json_path, result_payload)
    _log_run("STAGE", f"done case={case_id} status={overall_status} uz_range_um={round(uz_range_um, 4)}")
    _notify_hud(f"任务完成: {case_id} ({overall_status})", [226, 245, 233], log_evt=True)
    return EXIT_OK if overall_status == "PASS" else EXIT_MODEL_AUDIT_FAIL


def diagnose_failure(error_msg: str, slot: str = "") -> Dict[str, Any]:
    """Lightweight failure pattern matcher returning category & suggested fixes (L.2)."""
    low = str(error_msg or "").lower()
    if any(k in low for k in _HPC_CORE_KEYWORDS) or "not enough" in low and "hpc" in low:
        return {
            "category": "HPC_CORES",
            "suggested_fixes": ["Reduce solver.cores to max(4, min(cur, avail)).", "Enable --autofix on for one-shot core fallback."],
        }
    if any(k in low for k in _LICENSE_KEYWORDS):
        return {
            "category": "BLOCKED_LICENSE",
            "suggested_fixes": ["Verify license server availability (lmstat). Do NOT blind-retry or charge budget."],
        }
    if "geofacewrapper" in low or "symmetry" in low or "geometry" in low or "scdoc" in low:
        return {
            "category": "GEOMETRY_OR_NS",
            "suggested_fixes": ["Ensure ShareTopology=Share and NS_SymX/NS_SymY/NS_BottomSurface exist, or check face geometry APIs."],
        }
    if "mesh" in low or "zero nodes" in low or "element" in low:
        return {
            "category": "MESH_ERROR",
            "suggested_fixes": ["Adjust mesh.element_size_mm or element_order (linear/quadratic) and re-run mesh slot."],
        }
    if "material" in low or "body_map" in low or "mismatch" in low:
        return {
            "category": "MATERIAL_AUDIT",
            "suggested_fixes": ["Verify materials.body_map / layer_materials match Mechanical body names exactly."],
        }
    if "zero" in low and "warpage" in low:
        return {
            "category": "ZERO_WARPAGE",
            "suggested_fixes": ["Check temp_c != tref_c, non-zero CTE difference, and WB-side Model.Refresh() after ED edits."],
        }
    return {
        "category": "SOLVER_OR_SLOT_ERROR",
        "suggested_fixes": ["Inspect fail_diag.json, solve.out, and Mechanical log.", "Adjust parameters and re-run in a new directory."],
    }


def write_ai_context(out_dir: str, slot: str, error: str, suggestions: Optional[List[str]] = None) -> str:
    """Write structured ai_context.json alongside fail_diag.json for user/agent triage."""
    diag = diagnose_failure(error, slot=slot)
    payload = {
        "failed_slot": slot,
        "error": error,
        "failure_category": diag["category"],
        "recommended_actions": suggestions or diag["suggested_fixes"],
        "timestamp_utc": _utc_now_iso(),
    }
    path = os.path.join(out_dir, "ai_context.json")
    _write_json(path, payload)
    return path


def wait_for_slot_continue(
    out_dir: str,
    slot_name: str,
    auto: bool = True,
    mandatory: bool = False,
    wait_fn: Optional[Any] = None,
    poll_sec: float = 0.5,
) -> Dict[str, Any]:
    """
    Human-in-the-loop slot pause gate:
    - When mandatory=True (e.g. geometry), NEVER skipped by --auto.
    - Writes waiting_<slot>.flag and waits until continue_<slot>.flag appears (or wait_fn creates it).
    """
    if auto and not mandatory:
        return {"paused": False, "slot": slot_name}
    wait_flag = os.path.join(out_dir, f"waiting_{slot_name}.flag")
    cont_flag = os.path.join(out_dir, f"continue_{slot_name}.flag")
    # Clear any stale continue flag from a prior pause on this same slot
    if os.path.isfile(cont_flag):
        try:
            os.remove(cont_flag)
        except OSError:
            pass
    with open(wait_flag, "w", encoding="utf-8") as wf:
        json.dump({"slot": slot_name, "mandatory": mandatory, "ts": _utc_now_iso()}, wf)
    if wait_fn is not None:
        wait_fn(wait_flag, cont_flag)
    else:
        while not os.path.isfile(cont_flag):
            time.sleep(poll_sec)
    for _fp in (wait_flag, cont_flag):
        try:
            os.remove(_fp)
        except OSError:
            pass
    return {"paused": True, "slot": slot_name, "continued_via": cont_flag}


def apply_materials_spec(plan: Dict[str, Any], spec_path: str) -> Dict[str, Any]:
    """Merge --materials-spec JSON ({name: {E, nu, cte, density}}) idempotently into plan.materials."""
    with open(spec_path, "r", encoding="utf-8") as f:
        spec = json.load(f)
    if not isinstance(spec, dict):
        raise ValueError("--materials-spec JSON must be a mapping {material_name: {E, nu, cte, density}}.")
    mats = plan.setdefault("materials", {})
    defs: List[Dict[str, Any]] = list(mats.get("definitions") or [])
    by_name = {str(d.get("name") or d.get("material_name") or ""): d for d in defs if (d.get("name") or d.get("material_name"))}
    tref = float(mats.get("tref_c", 175.0))
    for name, props in spec.items():
        if not isinstance(props, dict):
            continue
        e_pa = float(props.get("E", 1.0e10))
        e_mpa = e_pa * 1e-6
        nu = float(props.get("nu", 0.3))
        cte_raw = float(props.get("cte", 1.5e-5))
        cte_ppm = cte_raw * 1e6 if abs(cte_raw) < 1e-2 else cte_raw
        rho = float(props.get("density", 2000.0))
        entry = {
            "name": str(name),
            "density_kg_m3": rho,
            "tref_c": tref,
            "temps_c": [25.0, 250.0],
            "youngs_mpa": [e_mpa, e_mpa],
            "poissons_ratio": [nu, nu],
            "secant_cte_ppm": [cte_ppm, cte_ppm],
        }
        by_name[str(name)] = entry
    mats["definitions"] = list(by_name.values())
    # Force boundary conversion recomputation after override (stored at plan root!)
    plan.pop("_boundary_converted_materials", None)
    mats.pop("_boundary_converted_materials", None)
    return plan


def run_pipeline_cli(argv: Sequence[str]) -> int:
    if "--self-test" in argv or "self-test" in argv:
        return _self_test()

    parser = argparse.ArgumentParser(description="Execute single-run or cropped-slot SIP warpage pipeline.")
    parser.add_argument("--atoms-plan", default=None, help="Path to atoms_plan JSON (defaults to built-in sample if omitted).")
    parser.add_argument("--out-dir", "--run-dir", dest="out_dir", required=True, help="Immutable ASCII output directory for this solve.")
    parser.add_argument("--mode", choices=["template", "scratch", "buddy", "bridge"], default="bridge", help="Execution lifecycle mode.")
    parser.add_argument("--anf", default=None, help="Optional External Data .anf file path.")
    parser.add_argument("--scdoc", default=None, help="Optional SpaceClaim .scdoc geometry file path.")
    parser.add_argument("--materials-spec", default=None, help="Optional JSON file overriding/ensuring materials.")
    parser.add_argument("--slots", default="", help="Optional comma-separated subset of slots (e.g. import_trace,settings,solve,results).")
    parser.add_argument("--mock", action="store_true", help="Run zero-license deterministic mock simulation.")
    parser.add_argument("--auto", dest="auto", action="store_true", default=True, help="Skip optional slot pauses (default).")
    parser.add_argument("--no-auto", dest="auto", action="store_false", help="Pause at interactive slots using waiting_<slot>.flag.")
    parser.add_argument("--autofix", choices=["off", "on"], default="off", help="Allow 1 safe retry (4-core fallback) on HPC license limit.")
    parser.add_argument("--allow-safe-core-fallback", action="store_true", help="Alias for --autofix on.")
    parser.add_argument("--channel", choices=["ws", "bridge"], default="ws", help="Solve command channel (ws default off WB UI thread; bridge auto-routes solve to ws).")
    parser.add_argument("--manage-wb", action="store_true", help="Launch and gracefully close a dedicated Workbench bridge process.")
    parser.add_argument("--reuse-wbpj", default=None, help="Existing .wbpj project path to open and reuse.")
    parser.add_argument("--manual-geometry", action="store_true", help="Skip auto geometry and wait at mandatory geometry pause.")
    parser.add_argument("--resume", action="store_true", help="Resume an incomplete/failed run directory from checkpoint_manifest.json.")
    parser.add_argument("--dd-scope", choices=["bottom", "top", "all"], default=None, help="Override measurement surface / diagnostic scope.")
    parser.add_argument("--trace-mat", default=None, help="Optional trace material name (e.g. Copper).")
    parser.add_argument("--clim-min", type=float, default=None, help="Optional contour legend lower bound (um).")
    parser.add_argument("--clim-max", type=float, default=None, help="Optional contour legend upper bound (um).")
    parser.add_argument("--unit", choices=["um", "mm"], default="um", help="Display unit (internal contract always stores um).")
    parser.add_argument("--mesh-element-size", type=float, default=None, help="Override mesh element size (mm).")
    parser.add_argument("--mesh-element-order", choices=["linear", "quadratic"], default=None, help="Override mesh element order.")
    parser.add_argument("--cores", type=int, default=None, help="Solver CPU cores (1..12).")
    parser.add_argument("--host", default="127.0.0.1", help="Ansys Workbench Bridge host.")
    parser.add_argument("--port", "--bridge-port", dest="port", default="18080", help="Bridge TCP port or 'auto'.")
    args = parser.parse_args(list(argv))

    try:
        str(args.out_dir).encode("ascii")
    except UnicodeEncodeError:
        sys.stderr.write(f"[FAIL] out_dir must be pure ASCII to avoid IronPython encoding corruption: {args.out_dir}\n")
        return EXIT_CONTRACT_ERROR

    if args.atoms_plan:
        with open(args.atoms_plan, "r", encoding="utf-8") as f:
            raw_plan = json.load(f)
    else:
        raw_plan = load_default_plan()

    if args.materials_spec:
        apply_materials_spec(raw_plan, args.materials_spec)
    if args.anf:
        if not os.path.isfile(args.anf):
            sys.stderr.write(f"[FAIL] --anf file not found: {args.anf}\n")
            return EXIT_CONTRACT_ERROR
        raw_plan.setdefault("geometry", {})["anf_path"] = os.path.abspath(args.anf)
    if args.scdoc:
        if not os.path.isfile(args.scdoc):
            sys.stderr.write(f"[FAIL] --scdoc file not found: {args.scdoc}\n")
            return EXIT_CONTRACT_ERROR
        g_cfg = raw_plan.setdefault("geometry", {})
        g_cfg["source"] = "geometry_file"
        g_cfg["scdoc_path"] = os.path.abspath(args.scdoc)
    if args.mesh_element_size is not None:
        raw_plan.setdefault("mesh", {})["element_size_mm"] = float(args.mesh_element_size)
    if args.mesh_element_order is not None:
        raw_plan.setdefault("mesh", {})["element_order"] = args.mesh_element_order
    if args.cores is not None:
        if args.cores < 1 or args.cores > 12:
            sys.stderr.write(f"[FAIL] --cores must be in 1..12, got {args.cores}\n")
            return EXIT_CONTRACT_ERROR
        raw_plan.setdefault("solver", {})["cores"] = int(args.cores)
    if args.dd_scope in ("bottom", "top"):
        raw_plan.setdefault("metrology", {})["measure_surface"] = args.dd_scope
    if args.trace_mat:
        raw_plan.setdefault("materials", {})["trace_material"] = str(args.trace_mat)
    if args.clim_min is not None or args.clim_max is not None:
        metro_blk = raw_plan.setdefault("metrology", {})
        if args.clim_min is not None:
            metro_blk["clim_min_um"] = float(args.clim_min)
        if args.clim_max is not None:
            metro_blk["clim_max_um"] = float(args.clim_max)
    if args.unit:
        raw_plan.setdefault("metrology", {})["display_unit"] = str(args.unit)
        raw_plan.setdefault("solver", {})["result_unit"] = str(args.unit)
    raw_plan.setdefault("solve", {})["channel"] = args.channel
    raw_plan.setdefault("lifecycle", {})["mode"] = args.mode

    override_slots = [s.strip() for s in args.slots.split(",") if s.strip()] if args.slots.strip() else None
    allow_fb = True if (args.allow_safe_core_fallback or args.autofix == "on") else None
    if str(args.port).strip().lower() == "auto":
        import wb_lifecycle as WBL
        resolved_port = WBL.find_free_bridge_port()
    else:
        resolved_port = int(args.port)

    if args.reuse_wbpj:
        if not os.path.isfile(args.reuse_wbpj):
            sys.stderr.write(f"[FAIL] --reuse-wbpj file not found: {args.reuse_wbpj}\n")
            return EXIT_CONTRACT_ERROR
        raw_plan.setdefault("lifecycle", {})["reuse_wbpj"] = os.path.abspath(args.reuse_wbpj)
    if args.manual_geometry:
        raw_plan.setdefault("geometry", {})["manual_geometry"] = True

    return execute_warpage_plan(
        raw_plan=raw_plan,
        out_dir=args.out_dir,
        mock=args.mock,
        override_slots=override_slots,
        allow_safe_core_fallback=allow_fb,
        host=args.host,
        port=resolved_port,
        auto=bool(args.auto),
        manage_wb=bool(args.manage_wb),
        resume=bool(args.resume),
    )


def _self_test() -> int:
    import tempfile

    td = tempfile.mkdtemp(prefix="wp_pipeline_st_")
    try:
        plan = load_default_plan()
        rc = execute_warpage_plan(plan, os.path.join(td, "r1"), mock=True)
        assert rc == 0
        rc_dup = execute_warpage_plan(plan, os.path.join(td, "r1"), mock=True)
        assert rc_dup == EXIT_CONTRACT_ERROR
    finally:
        shutil.rmtree(td, ignore_errors=True)
    print("[PASS] warpage_pipeline self-test")
    return 0


if __name__ == "__main__":
    sys.exit(run_pipeline_cli(sys.argv[1:]))
