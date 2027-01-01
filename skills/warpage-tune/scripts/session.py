#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
warpage-tune Session Manager & Attach 3-Tier Command Gate (session.py).
Implements:
- Standalone session anchored to study project's 01_specs/direct_profile.json (ASCII tune_<ts> dir)
- Attach mode (attach / exec / detach) with 3-tier gate:
    * always      : session_status, list_materials, get_cte_table, set_cte, save_wbpj, save_mech, get_env_temp, get_mesh_info
    * paused_only : set_env_temp, set_cores, set_dd_scope, set_body_material, set_mesh_size, regen_mesh (only when pause_request exists)
    * forbidden   : solve, switch_leg, open_wbpj, close_wbpj, read_result
- PID-tree anchoring against <direct>/_bridge/started_pids.txt (refuses blind attach)
- Mech command active-leg guard (refuses if active leg cannot be confirmed -> fail-closed)
- Close protocol: replays ONLY source='user' before-values using source='restore', saves once, then closes own tree.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import re
import sys
from typing import Any, Dict, List, Optional, Tuple

SCRIPTS_DIR = os.path.dirname(os.path.abspath(__file__))
SKILL_DIR = os.path.abspath(os.path.join(SCRIPTS_DIR, ".."))
if SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, SCRIPTS_DIR)

import interrupt_ledger as IL
import mock_bridge as MB

COMMANDS_JSON_PATH = os.path.join(SKILL_DIR, "commands.json")


def load_commands_catalog() -> Dict[str, Any]:
    with open(COMMANDS_JSON_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


def is_ascii(s: str) -> bool:
    try:
        s.encode("ascii")
        return True
    except UnicodeEncodeError:
        return False


def parse_cte_input_to_ppm(raw_value: Any) -> float:
    """
    Unit anti-fool rule:
    - Plain number like 39 or '39' -> 39.0 ppm/C
    - Scientific small number like 3.9e-5 -> 39.0 ppm/C (auto converted!)
    """
    val = float(raw_value)
    if abs(val) > 0.0 and abs(val) < 1e-2:
        return val * 1e6
    return val


def parse_length_input_to_mm(raw_value: Any) -> float:
    """Default unit mm; accepts '40um' / '40 um' -> 0.04 mm."""
    if isinstance(raw_value, (int, float)):
        return float(raw_value)
    s = str(raw_value).strip().lower()
    if s.endswith("um") or s.endswith("μm"):
        num = float(re.sub(r"(um|μm)$", "", s).strip())
        return num / 1000.0
    if s.endswith("mm"):
        return float(s[:-2].strip())
    return float(s)


def check_attach_gate(
    cmd_id: str,
    direct_dir: str,
    active_leg: Optional[str] = None,
    requested_leg: Optional[str] = None,
    catalog: Optional[Dict[str, Any]] = None,
) -> Tuple[bool, str]:
    """Enforce the 3-tier attach command gate + active-leg fail-closed guard."""
    cat = catalog if catalog is not None else load_commands_catalog()
    cmds = cat.get("commands") or {}
    if cmd_id not in cmds:
        return False, f"UNKNOWN_COMMAND: '{cmd_id}' is not in commands.json."

    spec = cmds[cmd_id]
    tier = spec.get("attach_tier", "forbidden")
    if tier == "forbidden":
        return False, f"ATTACH_FORBIDDEN: '{cmd_id}' is strictly forbidden in attach mode."

    if tier == "paused_only":
        pause_file = os.path.join(os.path.abspath(direct_dir), "pause_request")
        if not os.path.isfile(pause_file):
            return (
                False,
                f"ATTACH_REQUIRES_PAUSE: '{cmd_id}' is only allowed while pause_request is active in {direct_dir}.",
            )

    # Mechanical commands in attach mode must target the currently open leg (fail-closed)
    if spec.get("channel") == "mech":
        if not active_leg:
            return False, f"ATTACH_ACTIVE_LEG_UNKNOWN: cannot confirm open Mechanical leg for '{cmd_id}' (fail-closed)."
        if requested_leg and requested_leg != active_leg:
            return (
                False,
                f"ATTACH_LEG_MISMATCH: '{cmd_id}' requested leg '{requested_leg}', but open leg is '{active_leg}'.",
            )

    return True, "OK"


def verify_bridge_pid_anchored(direct_dir: str, bridge_pid: int) -> Tuple[bool, str]:
    """Verify bridge_pid is listed in <direct>/_bridge/started_pids.txt (refuses blind attach)."""
    pid_file = os.path.join(os.path.abspath(direct_dir), "_bridge", "started_pids.txt")
    if not os.path.isfile(pid_file):
        return False, f"PID_ANCHOR_MISSING: {pid_file} not found; refusing blind attach."
    with open(pid_file, "r", encoding="utf-8") as f:
        pids = {int(ln.strip()) for ln in f if ln.strip().isdigit()}
    if int(bridge_pid) not in pids:
        return False, f"PID_ANCHOR_MISMATCH: bridge PID {bridge_pid} not in owned PID set {sorted(pids)}."
    return True, "OK"


class TuneSession:
    """Manages standalone or attach tune session with append-only ledger & safe close protocol."""

    def __init__(
        self,
        session_dir: str,
        mode: str,
        bridge: Any,
        direct_dir: Optional[str] = None,
        active_leg: Optional[str] = None,
        profile: Optional[Dict[str, Any]] = None,
    ) -> None:
        if not is_ascii(session_dir):
            raise ValueError(f"session_dir must be pure ASCII, got '{session_dir}'.")
        self.session_dir = os.path.abspath(session_dir)
        os.makedirs(self.session_dir, exist_ok=True)
        self.mode = mode  # "standalone" | "attach"
        self.bridge = bridge
        self.direct_dir = os.path.abspath(direct_dir) if direct_dir else self.session_dir
        self.active_leg = active_leg
        self.profile = dict(profile or {})
        self.catalog = load_commands_catalog()
        self.ledger_file = os.path.join(self.session_dir, "tune_ledger.jsonl")

    @classmethod
    def open_standalone(cls, project_dir: str, bridge: Any, run_root: Optional[str] = None) -> "TuneSession":
        profile_path = os.path.join(os.path.abspath(project_dir), "01_specs", "direct_profile.json")
        if not os.path.isfile(profile_path):
            raise FileNotFoundError(f"Refusing to open tune session: missing {profile_path}")
        with open(profile_path, "r", encoding="utf-8") as f:
            profile = json.load(f)
        ts = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
        base = run_root or os.path.join(os.path.abspath(project_dir), "03_runs")
        sdir = os.path.join(base, f"tune_{ts}")
        return cls(
            session_dir=sdir,
            mode="standalone",
            bridge=bridge,
            direct_dir=sdir,
            active_leg=next(iter((profile.get("system_map") or {}).keys()), "leg20"),
            profile=profile,
        )

    @classmethod
    def attach(
        cls,
        direct_dir: str,
        bridge: Any,
        active_leg: Optional[str] = None,
        bridge_pid: Optional[int] = None,
        skip_pid_check: bool = False,
    ) -> "TuneSession":
        if not skip_pid_check and bridge_pid is not None:
            ok, msg = verify_bridge_pid_anchored(direct_dir, bridge_pid)
            if not ok:
                raise PermissionError(msg)
        ts = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
        sdir = os.path.join(os.path.abspath(direct_dir), f"tune_attach_{ts}")
        return cls(
            session_dir=sdir,
            mode="attach",
            bridge=bridge,
            direct_dir=direct_dir,
            active_leg=active_leg,
        )

    def _append_tune_row(self, row: Dict[str, Any]) -> None:
        with open(self.ledger_file, "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")

    def read_tune_ledger(self) -> List[Dict[str, Any]]:
        if not os.path.isfile(self.ledger_file):
            return []
        rows = []
        with open(self.ledger_file, "r", encoding="utf-8") as f:
            for ln in f:
                if ln.strip():
                    rows.append(json.loads(ln))
        return rows

    def exec_command(
        self,
        cmd_id: str,
        args: Optional[Dict[str, Any]] = None,
        leg: Optional[str] = None,
        source: str = "user",
    ) -> Dict[str, Any]:
        params = dict(args or {})
        # Hard guard: NEVER allow modifying Tref via warpage-tune
        if "tref_c" in params or cmd_id in ("set_tref", "set_tref_c"):
            row = {
                "timestamp_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
                "cmd_id": cmd_id,
                "status": "REJECTED",
                "reason": "TREF_FORBIDDEN: warpage-tune never modifies Tref; update project spec and re-calibrate.",
                "source": source,
            }
            self._append_tune_row(row)
            return row

        if self.mode == "attach":
            ok, reason = check_attach_gate(
                cmd_id, self.direct_dir, active_leg=self.active_leg, requested_leg=leg, catalog=self.catalog
            )
            if not ok:
                row = {
                    "timestamp_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
                    "cmd_id": cmd_id,
                    "status": "REJECTED",
                    "reason": reason,
                    "source": "attach",
                }
                self._append_tune_row(row)
                IL.append_interrupt(
                    self.direct_dir,
                    op=cmd_id,
                    target={"leg": leg},
                    value={"rejected": True, "reason": reason},
                    applied_to_bridge=False,
                    source="attach",
                )
                return row

        before: Any = None
        after: Any = None
        effective_source = "attach" if (self.mode == "attach" and source == "user") else source
        try:
            if cmd_id == "session_status":
                after = self.bridge.inspect_project()
            elif cmd_id == "list_materials":
                after = self.bridge.list_materials()
            elif cmd_id == "get_cte_table":
                after = self.bridge.ed_get_material_snapshot(str(params["material_name"]))
            elif cmd_id == "set_cte":
                mat = str(params["material_name"])
                temp_c = float(params["temp_c"])
                cte_ppm = parse_cte_input_to_ppm(params.get("cte_ppm", params.get("cte")))
                snap_b = self.bridge.ed_get_material_snapshot(mat)
                before_rows = [r["cte_per_c"] * 1e6 for r in snap_b.get("secant_cte_table", []) if abs(float(r["temp_c"]) - temp_c) < 1e-4]
                before = {"material_name": mat, "temp_c": temp_c, "cte_ppm": before_rows[0] if before_rows else None}
                self.bridge.ed_set_cte_point(mat, temp_c, cte_ppm * 1e-6)
                after = {"material_name": mat, "temp_c": temp_c, "cte_ppm": cte_ppm, "cte_per_c": cte_ppm * 1e-6}
            elif cmd_id == "set_env_temp":
                temp_c = float(params["temp_c"])
                if not hasattr(self.bridge, "env_temp_c"):
                    raise NotImplementedError("LIVE_BRIDGE_UNSUPPORTED: set_env_temp requires Mechanical RPC or interrupt ledger (not direct bridge attr).")
                before = {"temp_c": getattr(self.bridge, "env_temp_c", None)}
                self.bridge.env_temp_c = temp_c
                after = {"temp_c": temp_c}
            elif cmd_id == "set_cores":
                cores = int(params["cores"])
                if cores < 1 or cores > 12:
                    raise ValueError(f"cores must be in 1..12, got {cores}")
                if not hasattr(self.bridge, "cores"):
                    raise NotImplementedError("LIVE_BRIDGE_UNSUPPORTED: set_cores requires Mechanical RPC or interrupt ledger (not direct bridge attr).")
                before = {"cores": getattr(self.bridge, "cores", None)}
                self.bridge.cores = cores
                after = {"cores": cores}
            elif cmd_id == "set_dd_scope":
                sc = str(params["scope"])
                if sc not in ("bottom", "top", "all"):
                    raise ValueError(f"Invalid scope: {sc}")
                if not hasattr(self.bridge, "dd_scope"):
                    raise NotImplementedError("LIVE_BRIDGE_UNSUPPORTED: set_dd_scope requires Mechanical RPC or interrupt ledger (not direct bridge attr).")
                before = {"scope": getattr(self.bridge, "dd_scope", None)}
                self.bridge.dd_scope = sc
                after = {"scope": sc}
            elif cmd_id == "set_body_material":
                bname = str(params["body_name"])
                mname = str(params["material_name"])
                bm = getattr(self.bridge, "body_materials", None)
                if not isinstance(bm, dict):
                    raise NotImplementedError("LIVE_BRIDGE_UNSUPPORTED: set_body_material requires Mechanical RPC (not direct bridge attr).")
                before = {"body_name": bname, "material_name": bm.get(bname)}
                bm[bname] = mname
                after = {"body_name": bname, "material_name": mname}
            elif cmd_id == "set_mesh_size":
                sz = parse_length_input_to_mm(params["element_size_mm"])
                if sz <= 0.0:
                    raise ValueError(f"element_size_mm must be > 0, got {sz}")
                if not hasattr(self.bridge, "mesh_size_mm"):
                    raise NotImplementedError("LIVE_BRIDGE_UNSUPPORTED: set_mesh_size requires Mechanical RPC or interrupt ledger (not direct bridge attr).")
                before = {"element_size_mm": getattr(self.bridge, "mesh_size_mm", None)}
                self.bridge.mesh_size_mm = sz
                after = {"element_size_mm": sz}
            elif cmd_id == "regen_mesh":
                if not hasattr(self.bridge, "mesh_nodes"):
                    raise NotImplementedError("LIVE_BRIDGE_UNSUPPORTED: regen_mesh requires Mechanical RPC.")
                before = {"mesh_nodes": getattr(self.bridge, "mesh_nodes", None)}
                after = {"regenerated": True, "mesh_nodes": getattr(self.bridge, "mesh_nodes", None)}
            elif cmd_id == "switch_leg":
                before = {"active_leg": self.active_leg}
                self.active_leg = str(params["leg"])
                after = {"active_leg": self.active_leg}
            elif cmd_id == "get_env_temp":
                after = {"temp_c": getattr(self.bridge, "env_temp_c", None)}
            elif cmd_id == "get_mesh_info":
                after = {
                    "element_size_mm": getattr(self.bridge, "mesh_size_mm", None),
                    "nodes": getattr(self.bridge, "mesh_nodes", None),
                    "elements": getattr(self.bridge, "mesh_elements", None),
                }
            elif cmd_id in ("save_wbpj", "save_mech"):
                after = self.bridge.save_project(wbpj_path=params.get("wbpj_path"))
            elif cmd_id == "open_wbpj":
                after = self.bridge.open_project(str(params["wbpj_path"]))
            elif cmd_id == "close_wbpj":
                after = self.bridge.close_project(save_before_close=True)
            elif cmd_id in ("solve", "read_result"):
                if not hasattr(self.bridge, "is_mock") and not hasattr(self.bridge, "mesh_nodes"):
                    raise NotImplementedError(f"LIVE_BRIDGE_UNSUPPORTED: {cmd_id} must run via warpage-atoms pipeline/WS channel.")
                after = {"ok": True, "cmd_id": cmd_id, "leg": leg or self.active_leg}
            else:
                raise ValueError(f"Unsupported command: {cmd_id}")

            cmd_spec = (self.catalog.get("commands") or {}).get(cmd_id) or {}
            rb_meta = cmd_spec.get("readback")
            rb_reliable = True
            if isinstance(rb_meta, dict) and rb_meta.get("reliable") is False:
                rb_reliable = False

            row = {
                "timestamp_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
                "cmd_id": cmd_id,
                "leg": leg or self.active_leg,
                "status": "OK",
                "source": effective_source,
                "before": before,
                "after": after,
                "readback_reliable": rb_reliable,
            }
            if not rb_reliable:
                row["readback_warning"] = "[readback: unreliable - for reference only]"
            self._append_tune_row(row)
            if self.mode == "attach" or IL.is_math_write(cmd_id) or cmd_id == "set_cores":
                IL.append_interrupt(
                    self.direct_dir,
                    op=cmd_id,
                    target={"leg": leg or self.active_leg},
                    value=after if isinstance(after, dict) else {"value": after},
                    applied_to_bridge=True,
                    source=effective_source,
                )
            return row
        except Exception as ex:
            row = {
                "timestamp_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
                "cmd_id": cmd_id,
                "leg": leg or self.active_leg,
                "status": "FAIL",
                "source": effective_source,
                "error": str(ex),
            }
            self._append_tune_row(row)
            return row

    def detach(self) -> Dict[str, Any]:
        """Attach mode exit: close ledger ONLY; never touch/save/restore main-run project."""
        row = {
            "timestamp_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
            "cmd_id": "detach",
            "status": "OK",
            "source": "attach",
        }
        self._append_tune_row(row)
        return {"detached": True, "touched_project": False}

    def close_session(self) -> Dict[str, Any]:
        """
        Standalone close protocol:
        1. Replay ONLY source=='user' writes in reverse using source='restore'
        2. Save once so baseline memory == disk (never close dirty project!)
        3. Gracefully close bridge project.
        """
        if self.mode == "attach":
            return self.detach()

        rows = self.read_tune_ledger()
        restored: List[str] = []
        for r in reversed(rows):
            if r.get("status") != "OK" or r.get("source") != "user":
                continue
            cid = r.get("cmd_id")
            bef = r.get("before")
            if not isinstance(bef, dict):
                continue
            if cid == "set_cte" and bef.get("cte_ppm") is not None:
                self.exec_command("set_cte", bef, leg=r.get("leg"), source="restore")
                restored.append("set_cte")
            elif cid == "set_env_temp" and bef.get("temp_c") is not None:
                self.exec_command("set_env_temp", bef, leg=r.get("leg"), source="restore")
                restored.append("set_env_temp")
            elif cid == "set_cores" and bef.get("cores") is not None:
                self.exec_command("set_cores", bef, leg=r.get("leg"), source="restore")
                restored.append("set_cores")
            elif cid == "set_dd_scope" and bef.get("scope") is not None:
                self.exec_command("set_dd_scope", bef, leg=r.get("leg"), source="restore")
                restored.append("set_dd_scope")
            elif cid == "set_mesh_size" and bef.get("element_size_mm") is not None:
                self.exec_command("set_mesh_size", bef, leg=r.get("leg"), source="restore")
                restored.append("set_mesh_size")

        save_res = self.bridge.save_project()
        close_res = self.bridge.close_project(save_before_close=True)
        return {"closed": True, "restored_ops": restored, "save": save_res, "close": close_res}


def _self_test() -> int:
    import shutil
    import tempfile

    td = tempfile.mkdtemp(prefix="tune_sess_st_")
    try:
        # 1. Standalone session requires direct_profile.json
        specs = os.path.join(td, "proj", "01_specs")
        os.makedirs(specs, exist_ok=True)
        with open(os.path.join(specs, "direct_profile.json"), "w", encoding="utf-8") as f:
            json.dump({"system_map": {"leg20": "SYS"}, "material": "EMC_A01"}, f)

        b = MB.MockTuneBridge()
        sess = TuneSession.open_standalone(os.path.join(td, "proj"), bridge=b)
        r_cte = sess.exec_command("set_cte", {"material_name": "EMC_A01", "temp_c": 25.0, "cte_ppm": 13.0})
        assert r_cte["status"] == "OK" and abs(r_cte["after"]["cte_ppm"] - 13.0) < 1e-6
        assert r_cte.get("readback_reliable") is True and "readback_warning" not in r_cte
        # Forbid Tref edit
        r_tref = sess.exec_command("set_env_temp", {"tref_c": 160.0})
        assert r_tref["status"] == "REJECTED" and "TREF_FORBIDDEN" in r_tref["reason"]
        # Close replays user writes with source='restore' and saves baseline
        cl = sess.close_session()
        assert cl["closed"] and "set_cte" in cl["restored_ops"]
        snap = b.ed_get_material_snapshot("EMC_A01")
        row25 = [r["cte_per_c"] * 1e6 for r in snap["secant_cte_table"] if abs(r["temp_c"] - 25.0) < 1e-4][0]
        assert abs(row25 - 15.5) < 1e-4

        # 2. Attach 3-tier gate + PID anchoring
        ddir = os.path.join(td, "direct")
        os.makedirs(os.path.join(ddir, "_bridge"), exist_ok=True)
        with open(os.path.join(ddir, "_bridge", "started_pids.txt"), "w", encoding="utf-8") as pf:
            pf.write("12345\n")
        att = TuneSession.attach(ddir, bridge=MB.MockTuneBridge(), active_leg="leg20", bridge_pid=12345)
        # Tier 3 forbidden
        assert att.exec_command("solve")["status"] == "REJECTED"
        # Tier 2 requires pause_request
        assert att.exec_command("set_env_temp", {"temp_c": 250.0}, leg="leg20")["status"] == "REJECTED"
        with open(os.path.join(ddir, "pause_request"), "w", encoding="utf-8") as pq:
            pq.write('{"stop_at": "solve"}')
        r_env = att.exec_command("set_env_temp", {"temp_c": 250.0}, leg="leg20")
        assert r_env["status"] == "OK"
        assert r_env.get("readback_reliable") is False
        assert r_env.get("readback_warning") == "[readback: unreliable - for reference only]"
        # Detach never touches project
        assert att.detach()["touched_project"] is False
    finally:
        shutil.rmtree(td, ignore_errors=True)
    print("[PASS] session self-test")
    return 0


if __name__ == "__main__":
    if "--self-test" in sys.argv:
        sys.exit(_self_test())
