#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Direct-Write Calibration, Verification & DOE Engine (calib_direct.py).
Implements ALL converged Review fixes:
- P0 #1 : External CTE strictly in ppm/C; converted to 1/C only at bridge boundary.
- P0 #3B: RoundInvalidated carries invalidation_scopes from interrupts.jsonl;
          if 'mesh' or 'prep' in scopes, removes affected leg(s) from prepped_legs!
- P0 #4 : Unified residual sign: residual_um = sim_um - measured_um.
- P1 #6 : Enforces unified solve budget gate (BUDGET_EXHAUSTED) & BLOCKED_LICENSE (no budget charge, no retry).
- P1 #7 : resume cache key binds parameter fingerprint (leg, temp_c, round, material, cte_ppm, tref_c).
- P1 #11: Supports per-temperature tunable materials (tunables_by_temp, e.g. 25C->EMC, 250C->negative-CTE).
- P1 #12: Full baseline verification checks Tref, Density, E(T), nu(T), AND Secant CTE(T).
- RESTORE: clean_saved = bool(restore_ok and save_ok and verify_ok); mismatch marks RESTORE_MISMATCH.
- P2 #14: Exceeding RoundInvalidated retry cap returns explicit ABORTED_TOO_MANY_INTERRUPTS (never bare raise / INFEASIBLE).
- CAL -> _calib_state_merge (full temps list) -> VERIFY -> DOE gate -> RESTORE (exact verified order).
"""

from __future__ import annotations

import csv
import datetime as dt
import json
import math
import os
import shutil
import sys
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

SCRIPTS_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, SCRIPTS_DIR)

import contract as C
import orchestrator as O

try:
    import interrupt_ledger as IL
except ImportError:
    class _FallbackIL:
        LEDGER_FILENAME = "interrupts.jsonl"
        _SCOPES = {
            "set_cte": "cte",
            "set_env_temp": "cte",
            "set_mesh_size": "mesh",
            "regen_mesh": "mesh",
            "set_body_material": "prep",
            "set_dd_scope": "post",
        }

        @classmethod
        def invalidation_scope_for(cls, op: str) -> Optional[str]:
            return cls._SCOPES.get(str(op))

        @classmethod
        def _path(cls, run_dir: str) -> str:
            return os.path.join(os.path.abspath(run_dir), cls.LEDGER_FILENAME)

        @classmethod
        def read_all_interrupts(cls, run_dir: str) -> List[Dict[str, Any]]:
            p = cls._path(run_dir)
            if not os.path.isfile(p):
                return []
            out: List[Dict[str, Any]] = []
            with open(p, "r", encoding="utf-8") as f:
                for ln in f:
                    if ln.strip():
                        try:
                            out.append(json.loads(ln))
                        except json.JSONDecodeError:
                            pass
            return out

        @classmethod
        def read_interrupts_since(cls, run_dir: str, cursor_seq: int = 0) -> List[Dict[str, Any]]:
            return [e for e in cls.read_all_interrupts(run_dir) if int(e.get("seq", 0)) > int(cursor_seq)]

        @classmethod
        def next_seq(cls, run_dir: str) -> int:
            rows = cls.read_all_interrupts(run_dir)
            return (max(int(r.get("seq", 0)) for r in rows) + 1) if rows else 1

        @classmethod
        def summarize_invalidation_scopes(cls, entries: List[Dict[str, Any]]) -> List[str]:
            res: List[str] = []
            for e in entries:
                if e.get("is_math_write"):
                    sc = e.get("invalidation_scope") or cls._SCOPES.get(str(e.get("op", "")))
                    if sc and sc not in res:
                        res.append(str(sc))
            return res

        @classmethod
        def append_interrupt(
            cls,
            run_dir: str,
            op: str,
            target: Optional[Dict[str, Any]] = None,
            value: Optional[Dict[str, Any]] = None,
            applied_to_bridge: bool = False,
            source: str = "cli",
            note: str = "",
        ) -> Dict[str, Any]:
            os.makedirs(run_dir, exist_ok=True)
            sc = cls._SCOPES.get(str(op))
            entry = {
                "seq": cls.next_seq(run_dir),
                "timestamp_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
                "op": str(op),
                "is_math_write": sc is not None,
                "invalidation_scope": sc,
                "target": dict(target or {}),
                "value": dict(value or {}),
                "applied_to_bridge": bool(applied_to_bridge),
                "source": str(source),
            }
            if note:
                entry["note"] = str(note)
            with open(cls._path(run_dir), "a", encoding="utf-8") as f:
                f.write(json.dumps(entry, ensure_ascii=False) + "\n")
            return entry

    IL = _FallbackIL  # type: ignore[assignment]

try:
    import metrics_atoms as M
except ImportError:
    class _FallbackM:
        @staticmethod
        def validate_cte_ppm_input(ppm: float) -> Tuple[float, Optional[str]]:
            v = float(ppm)
            if abs(v) > 0.0 and abs(v) < 1e-2:
                raise ValueError(f"CTE {v} looks like 1/C rather than ppm/C.")
            return v, None

        @staticmethod
        def ppm_to_per_c(ppm: float) -> Tuple[float, Optional[str]]:
            v, w = _FallbackM.validate_cte_ppm_input(ppm)
            return v * 1e-6, w

        @staticmethod
        def per_c_to_ppm(per_c: float) -> float:
            return float(per_c) * 1e6

    M = _FallbackM  # type: ignore[assignment]

MAX_ROUND_RETRIES = 2


class RoundInvalidated(RuntimeError):
    """Raised when a math-affecting interrupt arrives during an in-flight round."""

    def __init__(
        self,
        message: str,
        scopes: List[str],
        legs: Optional[List[str]] = None,
        source: str = "cli",
        updated_cte_ppm: Optional[Dict[str, Dict[str, float]]] = None,
    ) -> None:
        super().__init__(message)
        self.scopes = list(scopes)
        self.legs = list(legs or [])
        self.source = str(source)
        self.updated_cte_ppm = dict(updated_cte_ppm or {})


class LicenseBlockedError(RuntimeError):
    """Raised on BLOCKED_LICENSE (must not consume budget or retry)."""


def _utc_now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat()


def _write_json(path: str, payload: Any) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)


def _read_json(path: str) -> Dict[str, Any]:
    if not os.path.isfile(path):
        return {}
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def evaluate_round_verdict(residuals_by_leg: Dict[str, Optional[float]], tol_um: float) -> str:
    """
    Fail-closed L-infinity verdict over calibration legs.
    Empty residuals or any None => PENDING_MEASUREMENT_CONTRACT (never vacuous CONVERGED).
    """
    if not residuals_by_leg:
        return "PENDING_MEASUREMENT_CONTRACT"
    vals = [v for v in residuals_by_leg.values() if v is not None]
    if len(vals) < len(residuals_by_leg):
        return "PENDING_MEASUREMENT_CONTRACT"
    if all(abs(v) <= tol_um for v in vals):
        return "CONVERGED"
    if any(v > tol_um for v in vals) and any(v < -tol_um for v in vals):
        return "INFEASIBLE_OPPOSITE_SIGN"
    # Unified residual = sim - meas:
    # Classify direction using out-of-tolerance residuals (not mixed in-tolerance signs).
    return "ITERATING_SIM_HIGH" if any(v > tol_um for v in vals) else "ITERATING_SIM_LOW"


def merge_calib_state(
    direct_dir: str,
    temp_updates: Dict[str, Dict[str, Any]],
    full_temps_c: List[float],
) -> Dict[str, Any]:
    """
    Merge per-temperature calibration verdicts without clobbering sibling temperatures.
    converged_all is ALWAYS judged over the FULL profile temperature list (fail-closed).
    """
    state_path = os.path.join(direct_dir, "calib_state.json")
    old = _read_json(state_path)
    merged_temps = dict(old.get("temps") or {})
    merged_temps.update(temp_updates)
    converged_all = bool(full_temps_c) and all(
        (merged_temps.get(f"{float(t):g}") or {}).get("verdict") == "CONVERGED"
        for t in full_temps_c
    )
    out = dict(old)
    out["temps"] = merged_temps
    out["all_temps_c"] = [float(t) for t in full_temps_c]
    out["converged_all"] = converged_all
    out["updated_at"] = _utc_now()
    _write_json(state_path, out)
    return out


def _write_iteration_plan_csv(csv_path: str, rows: List[Dict[str, Any]]) -> None:
    os.makedirs(os.path.dirname(csv_path), exist_ok=True)
    fieldnames = [
        "phase",
        "temp_c",
        "round",
        "material",
        "cal_leg",
        "cte_ppm",
        "status",
        "verdict",
        "sim_uz_range_um",
        "residual_um",
        "resume_key",
        "started_at",
        "finished_at",
        "run_dir",
        "note",
    ]
    with open(csv_path, "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for r in rows:
            writer.writerow({k: r.get(k, "") for k in fieldnames})


def _consume_interrupts_for_round(
    direct_dir: str,
    cursor_holder: Dict[str, int],
    in_flight: bool,
) -> None:
    new_entries = IL.read_interrupts_since(direct_dir, cursor_holder["seq"])
    if not new_entries:
        return
    cursor_holder["seq"] = max(int(e.get("seq", 0)) for e in new_entries)
    scopes = IL.summarize_invalidation_scopes(new_entries)
    if in_flight and scopes:
        affected_legs = [
            str(e["target"]["leg"])
            for e in new_entries
            if e.get("is_math_write") and (e.get("target") or {}).get("leg")
        ]
        raise RoundInvalidated(
            f"Math-affecting interrupt(s) received in flight: scopes={scopes}",
            scopes=scopes,
            legs=affected_legs,
        )


def _apply_invalidation_to_prepped_legs(
    prepped_legs: Set[str],
    scopes: List[str],
    affected_legs: List[str],
    all_active_legs: List[str],
) -> List[str]:
    """Review P0 #3B: remove affected legs from prepped_legs when scope includes 'mesh' or 'prep'."""
    if not any(sc in ("mesh", "prep") for sc in scopes):
        return []
    targets = affected_legs if affected_legs else all_active_legs
    cleared: List[str] = []
    for lg in targets:
        if lg in prepped_legs:
            prepped_legs.discard(lg)
            cleared.append(lg)
    return cleared


def _pause_request_matches(direct_dir: str, label: str, leg: Optional[str] = None) -> bool:
    pr_path = os.path.join(direct_dir, "pause_request")
    if not os.path.exists(pr_path):
        return False
    try:
        with open(pr_path, "r", encoding="utf-8") as f:
            raw = f.read().strip()
        req = json.loads(raw) if raw else {"stop_at": "next"}
    except Exception:
        req = {"stop_at": "next"}
    stop_at = str(req.get("stop_at", "next")).strip().lower()
    req_leg = req.get("leg")
    if req_leg and str(req_leg) != str(leg or ""):
        return False
    return stop_at == "next" or stop_at == str(label).strip().lower()


def reconcile_gui_material_edits(
    direct_dir: str,
    before_snaps: Dict[str, Dict[str, Any]],
    ed_snapshot_fn: Callable[[str], Dict[str, Any]],
    confirm_fn: Optional[Callable[[List[Dict[str, Any]]], bool]] = None,
    ed_refresh_fn: Optional[Callable[[], Any]] = None,
) -> Dict[str, Any]:
    """
    Compare live Engineering Data snapshots against pre-pause snapshots.
    When manual GUI edits are detected:
    - Extracts changed Secant CTE columns in external ppm/C
    - Prompts optional confirm_fn(changes) before adopting (fail-closed record either way)
    - Logs source='gui_edit' entries into interrupts.jsonl (zero black-box edits!)
    - Triggers WB-side ed_refresh_fn() (Model.Refresh()) when adopted
    """
    changes: List[Dict[str, Any]] = []
    updated_cte_ppm: Dict[str, Dict[str, float]] = {}
    scopes: List[str] = []

    for mat_name, before_snap in before_snaps.items():
        after_snap = ed_snapshot_fn(mat_name)
        diffs = C.compare_material_snapshots(before_snap, after_snap)
        if not diffs:
            continue

        cte_changes: Dict[str, float] = {}
        b_cte = {
            f"{float(r['temp_c']):g}": float(r["cte_per_c"])
            for r in (before_snap.get("secant_cte_table") or [])
            if r.get("temp_c") is not None
        }
        a_cte = {
            f"{float(r['temp_c']):g}": float(r["cte_per_c"])
            for r in (after_snap.get("secant_cte_table") or [])
            if r.get("temp_c") is not None
        }
        for tk, av in a_cte.items():
            if tk not in b_cte or abs(av - b_cte[tk]) > 1e-11:
                cte_changes[tk] = round(M.per_c_to_ppm(av), 6)

        only_cte = all(d.startswith("CTE@") for d in diffs)
        op = "set_cte" if only_cte else "set_body_material"
        sc = IL.invalidation_scope_for(op)
        if sc and sc not in scopes:
            scopes.append(sc)
        if cte_changes:
            updated_cte_ppm[mat_name] = cte_changes

        changes.append({
            "material": mat_name,
            "op": op,
            "diffs": diffs,
            "cte_changes_ppm": cte_changes,
            "after_snapshot": after_snap,
        })

    if not changes:
        return {"changed": False, "adopted": False, "status": "NO_GUI_EDIT", "changes": [], "invalidation_scopes": [], "updated_cte_ppm": {}}

    adopted = True if confirm_fn is None else bool(confirm_fn(changes))
    for ch in changes:
        IL.append_interrupt(
            direct_dir,
            op=ch["op"],
            target={"material": ch["material"]},
            value={"cte_changes_ppm": ch["cte_changes_ppm"], "diffs": ch["diffs"], "adopted": adopted},
            applied_to_bridge=True,
            source="gui_edit",
            note=f"Detected manual Workbench GUI edit (adopted={adopted})",
        )

    if not adopted:
        return {
            "changed": True,
            "adopted": False,
            "status": "GUI_EDIT_REJECTED",
            "changes": changes,
            "invalidation_scopes": [],
            "updated_cte_ppm": updated_cte_ppm,
        }

    if ed_refresh_fn is not None:
        ed_refresh_fn()

    return {
        "changed": True,
        "adopted": True,
        "status": "GUI_EDIT_ADOPTED",
        "changes": changes,
        "invalidation_scopes": scopes,
        "updated_cte_ppm": updated_cte_ppm,
    }


def pause_checkpoint_gate(
    direct_dir: str,
    label: str,
    leg: Optional[str] = None,
    tracked_materials: Optional[List[str]] = None,
    ed_snapshot_fn: Optional[Callable[[str], Dict[str, Any]]] = None,
    ed_refresh_fn: Optional[Callable[[], Any]] = None,
    confirm_fn: Optional[Callable[[List[Dict[str, Any]]], bool]] = None,
    wait_fn: Optional[Callable[[], None]] = None,
    in_flight: bool = True,
) -> Dict[str, Any]:
    """
    Unified pause checkpoint gate supporting dual-channel Human-AI Co-building:
    - When pause_request matches, captures pre-pause ED snapshots, waits for resume,
      and runs reconcile_gui_material_edits() to detect manual GUI edits on resume.
    - If GUI edits are adopted while in_flight, raises RoundInvalidated with exact scopes.
    """
    if not _pause_request_matches(direct_dir, label, leg):
        return {"paused": False, "gui_reconcile": None}

    before_snaps: Dict[str, Dict[str, Any]] = {}
    if ed_snapshot_fn is not None and tracked_materials:
        for mat_name in tracked_materials:
            before_snaps[mat_name] = ed_snapshot_fn(mat_name)

    if wait_fn is not None:
        wait_fn()
    else:
        import time as _time
        pr_path = os.path.join(direct_dir, "pause_request")
        while os.path.exists(pr_path):
            _time.sleep(1.0)

    gui_rec = None
    if before_snaps and ed_snapshot_fn is not None:
        gui_rec = reconcile_gui_material_edits(
            direct_dir=direct_dir,
            before_snaps=before_snaps,
            ed_snapshot_fn=ed_snapshot_fn,
            confirm_fn=confirm_fn,
            ed_refresh_fn=ed_refresh_fn,
        )
        if in_flight and gui_rec["adopted"] and gui_rec["invalidation_scopes"]:
            raise RoundInvalidated(
                f"Adopted manual Workbench GUI edit(s) during pause at '{label}': scopes={gui_rec['invalidation_scopes']}",
                scopes=gui_rec["invalidation_scopes"],
                legs=[leg] if leg else [],
                source="gui_edit",
                updated_cte_ppm=gui_rec["updated_cte_ppm"],
            )

    return {"paused": True, "gui_reconcile": gui_rec}


def validate_direct_cfg(direct_cfg: Dict[str, Any]) -> List[str]:
    """Validate direct_cfg for clear field-named errors instead of bare KeyError/TypeError (F15 / #27)."""
    errs: List[str] = []
    if not isinstance(direct_cfg, dict):
        return ["INVALID_CONFIG: direct_cfg must be a JSON object."]
    temps_raw = direct_cfg.get("temps_c")
    valid_temps: List[float] = []
    if not isinstance(temps_raw, list) or len(temps_raw) == 0:
        errs.append("INVALID_CONFIG: temps_c must be a non-empty list of temperatures.")
    else:
        for idx, t in enumerate(temps_raw):
            if isinstance(t, bool):
                errs.append(f"INVALID_CONFIG: temps_c[{idx}] must be numeric, got {t!r}.")
                continue
            try:
                tf = float(t)
                if not math.isfinite(tf):
                    errs.append(f"INVALID_CONFIG: temps_c[{idx}] must be finite, got {t!r}.")
                    continue
                valid_temps.append(tf)
            except (TypeError, ValueError):
                errs.append(f"INVALID_CONFIG: temps_c[{idx}] must be numeric, got {t!r}.")
    tol_val = direct_cfg.get("tol_um", 1.0)
    try:
        if isinstance(tol_val, bool) or not math.isfinite(float(tol_val)) or float(tol_val) < 0.0:
            errs.append(f"INVALID_CONFIG: tol_um must be a finite number >= 0, got {tol_val}.")
    except (TypeError, ValueError):
        errs.append(f"INVALID_CONFIG: tol_um must be numeric, got {tol_val!r}.")
    if "baseline_cte_ppm" in direct_cfg and isinstance(direct_cfg.get("baseline_cte_ppm"), dict):
        for _bk, _bv in direct_cfg["baseline_cte_ppm"].items():
            if isinstance(_bv, bool):
                errs.append(f"INVALID_CONFIG: baseline_cte_ppm[{_bk}] must be numeric, got {_bv!r}.")
                continue
            try:
                _bf = float(_bv)
                if not math.isfinite(_bf):
                    errs.append(f"INVALID_CONFIG: baseline_cte_ppm[{_bk}] must be finite, got {_bv!r}.")
            except (TypeError, ValueError):
                errs.append(f"INVALID_CONFIG: baseline_cte_ppm[{_bk}] must be numeric, got {_bv!r}.")
    if "system_map" in direct_cfg and direct_cfg.get("system_map") is not None and not isinstance(direct_cfg.get("system_map"), dict):
        errs.append("INVALID_CONFIG: system_map must be a dict mapping leg -> Workbench system name.")
    cal_legs = list(direct_cfg.get("cal_legs") or [])
    meas_raw = direct_cfg.get("measured_uz_range_um")
    if isinstance(meas_raw, dict) and valid_temps and cal_legs:
        for t_num in valid_temps:
            t_key = f"{t_num:g}"
            t_block = meas_raw.get(t_key)
            if not isinstance(t_block, dict):
                errs.append(f"INVALID_CONFIG: missing measured_uz_range_um[{t_key}] mapping.")
                continue
            for leg in cal_legs:
                if leg not in t_block or t_block.get(leg) is None:
                    errs.append(f"INVALID_CONFIG: missing measured_uz_range_um[{t_key}][{leg}].")
    return errs


def run_direct_study(
    project_dir: str,
    direct_cfg: Dict[str, Any],
    solve_fn: Callable[[str, float, str, float, int, bool, str], Dict[str, Any]],
    ed_set_cte_fn: Callable[[str, float, float], Dict[str, Any]],
    ed_snapshot_fn: Callable[[str], Dict[str, Any]],
    save_project_fn: Callable[[], Dict[str, Any]],
    force_doe: bool = False,
    ed_refresh_fn: Optional[Callable[[], Any]] = None,
    confirm_fn: Optional[Callable[[List[Dict[str, Any]]], bool]] = None,
    pause_wait_fn: Optional[Callable[[], None]] = None,
) -> Dict[str, Any]:
    """
    Execute full direct calibration lifecycle:
      PREFLIGHT & EVIDENCE -> FULL BASELINE CHECK -> CAL (per-temp independent) ->
      MERGE CALIB_STATE -> VERIFY -> DOE (gated) -> RESTORE BASELINE & SAVE (clean_saved requires verify_ok).

    solve_fn(leg, temp_c, material, cte_ppm, rnd, prep_needed, out_dir) -> {'uz_range_um': float, 'status': 'PASS', ...}
    """
    direct_dir = os.path.join(project_dir, "03_runs", "direct")
    solves_dir = os.path.join(direct_dir, "solves")
    os.makedirs(solves_dir, exist_ok=True)

    # 0. Explicit config guard (F15) before touching Workbench/budget
    cfg_errors = validate_direct_cfg(direct_cfg)
    if cfg_errors:
        res_cfg = {"overall": "INVALID_CONFIG", "errors": cfg_errors}
        _write_json(os.path.join(direct_dir, "summary.json"), res_cfg)
        return res_cfg

    # 0b. Project lock check (#07): trigger whenever lock file exists OR state.json marks project as locked!
    lock_file = os.path.join(project_dir, "01_specs", "run_plan.lock.json")
    state_file_lk = os.path.join(project_dir, "02_state", "state.json")
    state_is_locked = bool(_read_json(state_file_lk).get("locked")) if os.path.isfile(state_file_lk) else False
    if (os.path.isfile(lock_file) or state_is_locked) and not bool(direct_cfg.get("allow_unlocked", False)):
        lock_ok, lock_errs = O.verify_lock(project_dir)
        if not lock_ok:
            res_lk = {"overall": "LOCK_MISMATCH", "lock_errors": lock_errs}
            _write_json(os.path.join(direct_dir, "summary.json"), res_lk)
            return res_lk

    # 1. Anti-circular evidence check
    ev_ok, ev_verdict, ev_status = C.evidence_check(direct_cfg.get("measured_source"))
    if not ev_ok:
        res = {"overall": "BLOCKED_EVIDENCE_MISSING", "evidence_status": ev_status, "evidence_verdict": ev_verdict}
        _write_json(os.path.join(direct_dir, "summary.json"), res)
        return res

    temps_c: List[float] = [float(t) for t in direct_cfg["temps_c"]]
    tol_um: float = float(direct_cfg.get("tol_um", 1.0))
    tref_c: float = float(direct_cfg.get("tref_c", 175.0))
    cal_legs: List[str] = list(direct_cfg.get("cal_legs") or [])
    verify_legs: List[str] = list(direct_cfg.get("verify_legs") or [])
    doe_legs: List[str] = list(direct_cfg.get("doe_legs") or [])
    tunables_by_temp: Dict[str, str] = {str(k): str(v) for k, v in (direct_cfg.get("tunables_by_temp") or {}).items()}
    rounds_plan_ppm: Dict[str, List[float]] = {
        str(k): [float(x) for x in vals] for k, vals in (direct_cfg.get("rounds_plan_ppm") or {}).items()
    }
    baseline_cte_ppm: Dict[str, float] = {str(k): float(v) for k, v in (direct_cfg.get("baseline_cte_ppm") or {}).items()}
    measured_uz: Dict[str, Dict[str, float]] = direct_cfg.get("measured_uz_range_um") or {}

    # 2. Full baseline verification (auto-capture ANY missing tracked material snapshot!)
    baseline_snaps: Dict[str, Dict[str, Any]] = dict(direct_cfg.get("baseline_snapshots") or {})
    def _snap_has_temp(snap_obj: Any, target_temp: float) -> bool:
        if not isinstance(snap_obj, dict):
            return False
        tbl = snap_obj.get("secant_cte_table") or []
        return any(
            isinstance(r, dict) and r.get("temp_c") is not None and abs(float(r["temp_c"]) - float(target_temp)) < 1e-4
            for r in tbl
        )

    active_temp_keys = {f"{t:g}" for t in temps_c}
    # Derive required materials directly from the actual material used by each active temp
    # (covering explicit tunables_by_temp, config default_material, AND built-in "EMC_A01"!).
    required_temps_by_mat: Dict[str, List[float]] = {}
    for _t in temps_c:
        _tk = f"{_t:g}"
        _mn = tunables_by_temp.get(_tk, str(direct_cfg.get("default_material", "EMC_A01")))
        required_temps_by_mat.setdefault(_mn, []).append(float(_t))
    required_mats = sorted(required_temps_by_mat.keys())
    tracked_set = list(required_mats)

    auto_captured_baseline = False
    for tm in tracked_set:
        req_ts = required_temps_by_mat.get(tm) or []
        existing = baseline_snaps.get(tm)
        has_all_pts = (existing is not None) and all(_snap_has_temp(existing, rt) for rt in req_ts)
        if has_all_pts:
            continue
        try:
            sn = ed_snapshot_fn(tm)
            if isinstance(sn, dict) and (sn.get("secant_cte_table") or sn.get("elasticity_table") or sn.get("tref_c") is not None):
                baseline_snaps[tm] = sn
                auto_captured_baseline = True
        except Exception:
            pass
    baseline_mismatches: Dict[str, List[str]] = {}
    for mat_name, exp_snap in baseline_snaps.items():
        act_snap = ed_snapshot_fn(mat_name)
        mm = C.compare_material_snapshots(exp_snap, act_snap)
        if mm:
            baseline_mismatches[mat_name] = mm
    # Pre-write point-level check: require snapshot, target temp point, finite values,
    # and matching baseline_cte_ppm for EVERY active temperature BEFORE the first write!
    for _t in temps_c:
        _tk = f"{_t:g}"
        _mn = tunables_by_temp.get(_tk, str(direct_cfg.get("default_material", "EMC_A01")))
        _snap = baseline_snaps.get(_mn)
        if _tk not in baseline_cte_ppm:
            baseline_mismatches.setdefault(_mn, []).append(f"BASELINE_CTE_MISSING:{_mn}@{_tk}C")
        if _snap is None:
            baseline_mismatches.setdefault(_mn, []).append(f"BASELINE_SNAPSHOT_MISSING:{_mn}@{_tk}C")
            continue
        _tbl = _snap.get("secant_cte_table") or []
        _pt_rows = [
            r for r in _tbl
            if isinstance(r, dict) and r.get("temp_c") is not None and abs(float(r["temp_c"]) - float(_t)) < 1e-4
        ]
        if not _pt_rows:
            baseline_mismatches.setdefault(_mn, []).append(f"BASELINE_SNAPSHOT_POINT_MISSING:{_mn}@{_tk}C")
        elif _tk in baseline_cte_ppm:
            _snap_ppm = float(_pt_rows[0]["cte_per_c"]) * 1.0e6
            _cfg_ppm = float(baseline_cte_ppm[_tk])
            if not math.isfinite(_snap_ppm) or not math.isfinite(_cfg_ppm):
                baseline_mismatches.setdefault(_mn, []).append(
                    f"BASELINE_CTE_NON_FINITE:{_mn}@{_tk}C snap={_snap_ppm!r} cfg={_cfg_ppm!r}"
                )
            elif abs(_snap_ppm - _cfg_ppm) > 1.0e-3:
                baseline_mismatches.setdefault(_mn, []).append(
                    f"BASELINE_CTE_CONFLICT:{_mn}@{_tk}C snap={_snap_ppm:g} cfg={_cfg_ppm:g}"
                )
    _write_json(
        os.path.join(direct_dir, "baseline_check.json"),
        {
            "mismatches": baseline_mismatches,
            "checked_materials": sorted(baseline_snaps.keys()),
            "auto_captured": auto_captured_baseline,
            "ok": not baseline_mismatches,
        },
    )
    if baseline_mismatches:
        res_bm = {
            "overall": "BASELINE_MISMATCH",
            "baseline_mismatches": baseline_mismatches,
            "clean_saved": False,
            "restore_status": "NOT_RUN",
            "data_status": "MOCK" if str(direct_cfg.get("data_status") or "").upper() == "MOCK" else "REAL",
        }
        _write_json(os.path.join(direct_dir, "summary.json"), res_bm)
        return res_bm

    def _log_direct(tag: str, msg: str) -> None:
        line = f"{_utc_now()} [{tag}] {msg}"
        try:
            with open(os.path.join(direct_dir, "run_log.txt"), "a", encoding="utf-8") as rlf:
                rlf.write(line + "\n")
                rlf.flush()
        except OSError:
            pass
        print(f"[{tag}] {msg}", flush=True)

    data_mode = str(direct_cfg.get("data_status") or "").strip().upper()
    is_mock_mode = (data_mode == "MOCK")
    resume_filename = "resume_state_mock.json" if is_mock_mode else "resume_state.json"
    resume_path = os.path.join(direct_dir, resume_filename)
    resume_state = _read_json(resume_path)
    raw_cached_solves = dict(resume_state.get("solves") or {})
    if is_mock_mode:
        done_solves: Dict[str, Dict[str, Any]] = raw_cached_solves
    else:
        # Never reuse mock/untagged cached solves inside a real run
        done_solves = {
            k: v for k, v in raw_cached_solves.items()
            if isinstance(v, dict) and str(v.get("source") or "").lower() == "real_solve"
        }
    prepped_legs: Set[str] = set(resume_state.get("prepped_legs") or [])
    cursor_holder = {"seq": int(resume_state.get("interrupt_cursor", 0))}

    # #08: Drain pending interrupts BEFORE checking resume cache so mesh/prep edits invalidate stale solves!
    pending_irqs = IL.read_interrupts_since(direct_dir, cursor_holder["seq"])
    for irq in pending_irqs:
        seq_i = int(irq.get("seq", 0))
        if seq_i > cursor_holder["seq"]:
            cursor_holder["seq"] = seq_i
        op_i = str(irq.get("op") or "").lower()
        scope_i = str(irq.get("invalidation_scope") or "").lower()
        tgt_leg = str((irq.get("target") or {}).get("leg") or "").strip()
        if op_i in ("set_mesh_size", "regen_mesh", "set_body_material", "set_dd_scope") or scope_i in ("mesh", "prep", "geometry", "material"):
            if tgt_leg:
                prepped_legs.discard(tgt_leg)
                done_solves = {k: v for k, v in done_solves.items() if tgt_leg not in k}
            else:
                prepped_legs.clear()
                done_solves.clear()

    plan_csv_rows: List[Dict[str, Any]] = []
    temp_results: Dict[str, Dict[str, Any]] = {}
    final_cte_ppm: Dict[str, float] = dict(baseline_cte_ppm)
    aborted_reason: Optional[str] = None
    doe_rows: List[Dict[str, Any]] = []
    doe_state = "NOT_RUN"
    verify_ok: bool = True
    verify_records: List[Dict[str, Any]] = []

    def _refund_budget_one() -> None:
        state_path = os.path.join(project_dir, "02_state", "state.json")
        if os.path.isfile(state_path):
            st = _read_json(state_path)
            b = st.get("budget")
            if isinstance(b, dict) and int(b.get("consumed", 0)) > 0:
                b["consumed"] = int(b["consumed"]) - 1
                b["remaining"] = int(b.get("max_solves", 0)) - int(b["consumed"])
                _write_json(state_path, st)

    def _validate_solve_result(res: Dict[str, Any], leg_name: str, t_val: float) -> Dict[str, Any]:
        if not isinstance(res, dict):
            raise RuntimeError(f"SOLVE_FAILED ({leg_name} T={t_val:g}C): invalid result type {type(res).__name__}")
        status_s = str(res.get("status", "PASS")).upper()
        if status_s != "PASS":
            if res.get("rc") == 5 or str(res.get("failure_category", "")).upper() == "BLOCKED_LICENSE" or status_s == "BLOCKED_LICENSE":
                _refund_budget_one()
                raise LicenseBlockedError(str(res.get("reason") or "BLOCKED_LICENSE"))
            raise RuntimeError(f"SOLVE_FAILED ({leg_name} T={t_val:g}C): {res.get('reason') or status_s}")
        if "uz_range_um" not in res:
            raise RuntimeError(f"SOLVE_FAILED ({leg_name} T={t_val:g}C): missing uz_range_um in PASS result")
        return res

    def _set_cte_and_refresh(m_name: str, t_val: float, c_ppm: float) -> Any:
        res = ed_set_cte_fn(m_name, t_val, c_ppm)
        if ed_refresh_fn is not None:
            ed_refresh_fn()
        return res

    def _restore_verify_and_save() -> Tuple[bool, bool, bool, str, List[str], Dict[str, List[str]]]:
        """Shared restore -> snapshot readback -> full-coverage check -> save gate."""
        all_temps_have_baseline = bool(baseline_cte_ppm) and all(f"{t:g}" in baseline_cte_ppm for t in temps_c)
        r_ok = all_temps_have_baseline
        for _t_key, _b_cte in baseline_cte_ppm.items():
            # Never overwrite temperatures/materials that were NOT part of this run (--temps filter)
            if _t_key not in active_temp_keys:
                continue
            _mat_name = tunables_by_temp.get(_t_key, str(direct_cfg.get("default_material", "EMC_A01")))
            try:
                _set_cte_and_refresh(_mat_name, float(_t_key), _b_cte)
            except Exception as _re_exc:
                r_ok = False
                _log_direct("ERROR", f"baseline restore failed for {_mat_name}@{_t_key}C: {_re_exc}")
        mismatches: Dict[str, List[str]] = {}
        for _mat_name, _exp_snap in baseline_snaps.items():
            try:
                _act_snap = ed_snapshot_fn(_mat_name)
                _mm = C.compare_material_snapshots(_exp_snap, _act_snap)
                if _mm:
                    mismatches[_mat_name] = _mm
            except Exception as _sn_exc:
                mismatches[_mat_name] = [f"SNAPSHOT_READ_FAILED: {_sn_exc}"]
        checked = sorted(baseline_snaps.keys())
        pts_ok = all(
            all(_snap_has_temp(baseline_snaps.get(m), rt) for rt in (required_temps_by_mat.get(m) or []))
            for m in required_mats
        )
        coverage_ok = bool(checked) and all(m in checked for m in required_mats) and pts_ok
        v_ok = coverage_ok and (len(mismatches) == 0)
        v_status = (
            "VERIFIED" if (coverage_ok and v_ok and r_ok)
            else ("UNVERIFIED_NO_SNAPSHOT" if not checked else "RESTORE_MISMATCH")
        )
        if r_ok and v_ok:
            sv_res = save_project_fn()
            s_ok = bool(sv_res.get("saved")) if isinstance(sv_res, dict) else bool(sv_res)
        else:
            s_ok = False
            _log_direct("ERROR", f"skipping save_project_fn: restore_ok={r_ok} verify_ok={v_ok} checked={checked} required={required_mats}")
        return r_ok, s_ok, v_ok, v_status, checked, mismatches

    try:
        # 3. STAGE A: Calibration (per-temperature independent)
        for temp in temps_c:
            t_key = f"{temp:g}"
            mat_name = tunables_by_temp.get(t_key, str(direct_cfg.get("default_material", "EMC_A01")))
            cand_ctes = rounds_plan_ppm.get(t_key) or [baseline_cte_ppm.get(t_key, 15.0)]
            best_verdict = "PENDING_MEASUREMENT_CONTRACT"

            for rnd, cte_ppm in enumerate(cand_ctes, 1):
                M.validate_cte_ppm_input(cte_ppm)
                _set_cte_and_refresh(mat_name, temp, cte_ppm)
                final_cte_ppm[t_key] = cte_ppm

                retries = 0
                round_residuals: Dict[str, Optional[float]] = {}
                tracked_mats = list(baseline_snaps.keys()) if baseline_snaps else [mat_name]
                while True:
                    try:
                        # Checkpoint 1: round-start (supports pause -> GUI edit -> auto-adopt & refresh)
                        pause_checkpoint_gate(
                            direct_dir=direct_dir,
                            label="round-start",
                            tracked_materials=tracked_mats,
                            ed_snapshot_fn=ed_snapshot_fn,
                            ed_refresh_fn=ed_refresh_fn,
                            confirm_fn=confirm_fn,
                            wait_fn=pause_wait_fn,
                            in_flight=True,
                        )
                        for leg in cal_legs:
                            # Checkpoint 2: right before each leg solve (dual-channel pause + GUI edit check)
                            pause_checkpoint_gate(
                                direct_dir=direct_dir,
                                label="solve",
                                leg=leg,
                                tracked_materials=tracked_mats,
                                ed_snapshot_fn=ed_snapshot_fn,
                                ed_refresh_fn=ed_refresh_fn,
                                confirm_fn=confirm_fn,
                                wait_fn=pause_wait_fn,
                                in_flight=True,
                            )
                            rkey = C.make_solve_resume_key(leg, temp, rnd, mat_name, cte_ppm, tref_c)
                            out_dir = os.path.join(solves_dir, rkey)
                            if rkey in done_solves:
                                sim_res = done_solves[rkey]
                            else:
                                # Unified budget gate (Review P1 #6)
                                allowed, b_state = O.consume_budget(project_dir, 1)
                                if not allowed:
                                    aborted_reason = "BUDGET_EXHAUSTED"
                                    _write_json(os.path.join(direct_dir, "budget_exhausted.json"), b_state)
                                    raise StopIteration("BUDGET_EXHAUSTED")
                                prep_needed = leg not in prepped_legs
                                _log_direct("PROG", f"cal solve start leg={leg} T={temp:g}C r={rnd} cte={cte_ppm:.4f}ppm prep={prep_needed}")
                                raw_res = solve_fn(leg, temp, mat_name, cte_ppm, rnd, prep_needed, out_dir)
                                sim_res = _validate_solve_result(raw_res, leg, temp)
                                if prep_needed:
                                    prepped_legs.add(leg)
                                done_solves[rkey] = sim_res
                                _log_direct("PROG", f"cal solve done leg={leg} T={temp:g}C r={rnd} uz={float(sim_res['uz_range_um']):.4f}um")
                                # Check spoken warpage-tune interrupts immediately after each leg solve
                                _consume_interrupts_for_round(direct_dir, cursor_holder, in_flight=True)

                            sim_uz = float(sim_res["uz_range_um"])
                            meas_uz = (measured_uz.get(t_key) or {}).get(leg)
                            res_um = C.compute_residual_um(sim_uz, meas_uz) if meas_uz is not None else None
                            round_residuals[leg] = res_um
                            plan_csv_rows.append({
                                "phase": "cal",
                                "temp_c": temp,
                                "round": rnd,
                                "material": mat_name,
                                "cal_leg": leg,
                                "cte_ppm": cte_ppm,
                                "status": "DONE",
                                "verdict": "",
                                "sim_uz_range_um": sim_uz,
                                "signed_bow_um": sim_res.get("signed_bow_um", ""),
                                "fit": sim_res.get("fit"),
                                "residual_um": res_um if res_um is not None else "",
                                "resume_key": rkey,
                                "started_at": _utc_now(),
                                "finished_at": _utc_now(),
                                "run_dir": out_dir,
                                "note": "",
                            })
                        break
                    except RoundInvalidated as inv:
                        retries += 1
                        # Review P0 #3B: clear _prepped_legs when scope includes mesh or prep!
                        _apply_invalidation_to_prepped_legs(prepped_legs, inv.scopes, inv.legs, cal_legs)
                        for leg in cal_legs:
                            rk = C.make_solve_resume_key(leg, temp, rnd, mat_name, cte_ppm, tref_c)
                            done_solves.pop(rk, None)
                            bad_dir = os.path.join(solves_dir, rk)
                            if os.path.exists(bad_dir):
                                shutil.move(bad_dir, bad_dir + f"_invalidated_{retries}")
                        if retries > MAX_ROUND_RETRIES:
                            # Review P2 #14: explicit abort status, never bare exception / INFEASIBLE
                            aborted_reason = "ABORTED_TOO_MANY_INTERRUPTS"
                            raise StopIteration("ABORTED_TOO_MANY_INTERRUPTS")
                        if inv.source == "gui_edit":
                            # Advance cursor past freshly logged gui_edit entry to avoid double-invalidation
                            latest_entries = IL.read_interrupts_since(direct_dir, cursor_holder["seq"])
                            if latest_entries:
                                cursor_holder["seq"] = max(int(e.get("seq", 0)) for e in latest_entries)
                            # Adopt user's manual GUI CTE edit instead of overwriting it back!
                            new_mat_ctes = inv.updated_cte_ppm.get(mat_name) or {}
                            if t_key in new_mat_ctes:
                                cte_ppm = float(new_mat_ctes[t_key])
                                final_cte_ppm[t_key] = cte_ppm
                        else:
                            _set_cte_and_refresh(mat_name, temp, cte_ppm)

                best_verdict = evaluate_round_verdict(round_residuals, tol_um)
                round_rows = plan_csv_rows[-len(cal_legs):] if cal_legs else []
                prev_round_by_leg: Dict[str, Dict[str, Any]] = {}
                for pr in plan_csv_rows[:-len(cal_legs)] if cal_legs else []:
                    if abs(float(pr.get("temp_c", -9999)) - float(temp)) < 1e-6 and int(pr.get("round", -1)) == int(rnd) - 1:
                        prev_round_by_leg[str(pr.get("cal_leg"))] = pr
                for row in round_rows:
                    row["verdict"] = best_verdict
                # Per-round Markdown summary (L.1 / P1-7) written to direct_dir AND each solves/<rkey>/round_report.md
                ts_now = _utc_now()
                r_md_lines = [
                    f"# Calibration Round Report | T={temp:g}℃ | Round {rnd}",
                    "",
                    f"- **Timestamp (UTC)**: `{ts_now}`",
                    f"- **Material**: `{mat_name}`",
                    f"- **CTE**: `{cte_ppm:.4f}` ppm/℃ (`{cte_ppm * 1e-6:.6e}` 1/℃)",
                    f"- **Verdict**: `{best_verdict}` (tol=±{tol_um} μm)",
                    "",
                    "| Leg | Sim UZ (μm) | Signed Bow (μm) | Residual (μm) | ΔCTE (ppm) | ΔSim (μm) | Fit R² / RMS (μm) | Artifacts |",
                    "|---|---:|---:|---:|---:|---:|---|---|",
                ]
                for rr in round_rows:
                    leg_k = str(rr["cal_leg"])
                    prev_r = prev_round_by_leg.get(leg_k)
                    d_cte = f"{float(rr['cte_ppm']) - float(prev_r['cte_ppm']):+.4f}" if prev_r is not None else "N/A"
                    d_sim = f"{float(rr['sim_uz_range_um']) - float(prev_r['sim_uz_range_um']):+.4f}" if prev_r is not None else "N/A"
                    fit_obj = rr.get("fit") if isinstance(rr.get("fit"), dict) else None
                    fit_str = (
                        f"R²={float(fit_obj['r2']):.4f} / {float(fit_obj['rms_um']):.3f}"
                        if (fit_obj and "r2" in fit_obj and "rms_um" in fit_obj)
                        else "N/A"
                    )
                    rdir_rel = os.path.relpath(str(rr["run_dir"]), direct_dir).replace("\\", "/")
                    links = f"[result.json]({rdir_rel}/result.json) · [3D HTML]({rdir_rel}/warpage_3d.html)"
                    sbow = rr.get("signed_bow_um", "")
                    r_md_lines.append(
                        f"| `{leg_k}` | {rr['sim_uz_range_um']} | {sbow} | {rr['residual_um']} | {d_cte} | {d_sim} | {fit_str} | {links} |"
                    )
                r_md_text = "\n".join(r_md_lines) + "\n"
                r_md_path = os.path.join(direct_dir, f"round_T{temp:g}_r{rnd}_report.md")
                with open(r_md_path, "w", encoding="utf-8") as rmf:
                    rmf.write(r_md_text)
                for rr in round_rows:
                    try:
                        os.makedirs(str(rr["run_dir"]), exist_ok=True)
                        with open(os.path.join(str(rr["run_dir"]), "round_report.md"), "w", encoding="utf-8") as srmf:
                            srmf.write(r_md_text)
                    except OSError:
                        pass
                prog_line = f"{ts_now} [PROG] round T={temp:g}C r={rnd} cte={cte_ppm:.4f}ppm verdict={best_verdict}"
                try:
                    with open(os.path.join(direct_dir, "run_log.txt"), "a", encoding="utf-8") as rlf:
                        rlf.write(prog_line + "\n")
                        rlf.flush()
                except OSError:
                    pass
                print(f"[PROG] round T={temp:g}C r={rnd} cte={cte_ppm:.4f}ppm verdict={best_verdict}", flush=True)
                if best_verdict in ("CONVERGED", "INFEASIBLE_OPPOSITE_SIGN"):
                    break

            temp_results[t_key] = {
                "material": mat_name,
                "final_cte_ppm": final_cte_ppm[t_key],
                "verdict": best_verdict,
                "residuals_um": round_residuals,
            }

        # Merge across FULL profile temperature list (not narrowed --temps subset!)
        full_temps_list = [float(t) for t in (direct_cfg.get("full_temps_c") or temps_c)]
        cal_state = merge_calib_state(direct_dir, temp_results, full_temps_list)

        # 4. STAGE B2: Independent verification legs (must be non-empty & disjoint from cal_legs for PASS)
        verify_ok = bool(verify_legs) and len(set(verify_legs) & set(cal_legs)) == 0
        verify_records: List[Dict[str, Any]] = []
        for temp in temps_c:
            t_key = f"{temp:g}"
            mat_name = tunables_by_temp.get(t_key, str(direct_cfg.get("default_material", "EMC_A01")))
            cte_ppm = final_cte_ppm[t_key]
            _set_cte_and_refresh(mat_name, temp, cte_ppm)
            for leg in verify_legs:
                rkey = C.make_solve_resume_key(leg, temp, 0, mat_name, cte_ppm, tref_c)
                if rkey in done_solves:
                    sim_res = done_solves[rkey]
                else:
                    allowed, _ = O.consume_budget(project_dir, 1)
                    if not allowed:
                        aborted_reason = "BUDGET_EXHAUSTED"
                        raise StopIteration("BUDGET_EXHAUSTED")
                    raw_res = solve_fn(leg, temp, mat_name, cte_ppm, 0, leg not in prepped_legs, os.path.join(solves_dir, rkey))
                    sim_res = _validate_solve_result(raw_res, leg, temp)
                    prepped_legs.add(leg)
                    done_solves[rkey] = sim_res
                meas_uz = (measured_uz.get(t_key) or {}).get(leg)
                sim_uz_v = float(sim_res["uz_range_um"])
                res_um = C.compute_residual_um(sim_uz_v, meas_uz) if meas_uz is not None else None
                passed = (res_um is not None) and (abs(res_um) <= tol_um)
                if not passed:
                    verify_ok = False
                v_rec = {
                    "leg": leg,
                    "temp_c": temp,
                    "sim_uz_range_um": sim_uz_v,
                    "measured_uz_range_um": meas_uz,
                    "residual_um": res_um,
                    "passed": passed,
                }
                verify_records.append(v_rec)
                plan_csv_rows.append({
                    "phase": "verify",
                    "temp_c": temp,
                    "round": 0,
                    "material": mat_name,
                    "cal_leg": leg,
                    "cte_ppm": cte_ppm,
                    "status": "DONE",
                    "verdict": "PASS" if passed else "FAIL",
                    "sim_uz_range_um": sim_uz_v,
                    "residual_um": res_um if res_um is not None else "",
                    "resume_key": rkey,
                    "started_at": _utc_now(),
                    "finished_at": _utc_now(),
                    "run_dir": os.path.join(solves_dir, rkey),
                    "note": "verify",
                })
                _log_direct("PROG", f"verify leg={leg} T={temp:g}C sim={sim_uz_v:.4f} res={res_um} passed={passed}")

        if verify_records:
            _write_json(os.path.join(direct_dir, "verify_report.json"), {"verify_ok": verify_ok, "records": verify_records})

        # 5. STAGE C: Gated DOE execution (BEFORE restore!)
        cal_converged = cal_state["converged_all"] is True
        if doe_legs:
            if not (cal_converged and verify_ok) and not force_doe:
                doe_state = "BLOCKED"
                _write_json(
                    os.path.join(direct_dir, "blocked_doe.json"),
                    {"reason": "CAL_OR_VERIFY_NOT_CONVERGED", "converged_all": cal_converged, "verify_ok": verify_ok},
                )
            else:
                if cal_converged and verify_ok:
                    doe_state = "FINAL"
                    cal_group = "CALIBRATED"
                elif cal_converged and not verify_ok:
                    doe_state = "FORCED_BY_USER(VERIFY_FAIL)"
                    cal_group = "FORCED_BY_USER"
                else:
                    doe_state = "FORCED_BY_USER"
                    cal_group = "FORCED_BY_USER"

                for temp in temps_c:
                    t_key = f"{temp:g}"
                    mat_name = tunables_by_temp.get(t_key, str(direct_cfg.get("default_material", "EMC_A01")))
                    cte_ppm = final_cte_ppm[t_key]
                    _set_cte_and_refresh(mat_name, temp, cte_ppm)
                    for leg in doe_legs:
                        rkey = C.make_solve_resume_key(leg, temp, 0, mat_name, cte_ppm, tref_c)
                        if rkey in done_solves:
                            sim_res = done_solves[rkey]
                        else:
                            allowed, _ = O.consume_budget(project_dir, 1)
                            if not allowed:
                                aborted_reason = "BUDGET_EXHAUSTED"
                                raise StopIteration("BUDGET_EXHAUSTED")
                            raw_res = solve_fn(leg, temp, mat_name, cte_ppm, 0, leg not in prepped_legs, os.path.join(solves_dir, rkey))
                            sim_res = _validate_solve_result(raw_res, leg, temp)
                            prepped_legs.add(leg)
                            done_solves[rkey] = sim_res
                        doe_rows.append({
                            "leg": leg,
                            "temp_c": temp,
                            "uz_range_um": float(sim_res["uz_range_um"]),
                            "signed_bow_um": sim_res.get("signed_bow_um"),
                            "calibration_group": cal_group,
                            "forced": bool(doe_state != "FINAL"),
                            "visual_artifacts": sim_res.get("visual_artifacts"),
                        })
                        plan_csv_rows.append({
                            "phase": "doe",
                            "temp_c": temp,
                            "round": 0,
                            "material": mat_name,
                            "cal_leg": leg,
                            "cte_ppm": cte_ppm,
                            "status": "DONE",
                            "verdict": cal_group,
                            "sim_uz_range_um": float(sim_res["uz_range_um"]),
                            "residual_um": "",
                            "resume_key": rkey,
                            "started_at": _utc_now(),
                            "finished_at": _utc_now(),
                            "run_dir": os.path.join(solves_dir, rkey),
                            "note": doe_state,
                        })
                        _log_direct("PROG", f"doe leg={leg} T={temp:g}C uz={float(sim_res['uz_range_um']):.4f} group={cal_group}")

        overall = "PASS" if (cal_converged and verify_ok) else ("FORCED_COMPLETE" if doe_state.startswith("FORCED") else "NOT_CONVERGED")

    except LicenseBlockedError:
        aborted_reason = "BLOCKED_LICENSE"
        overall = "BLOCKED_LICENSE"
    except RuntimeError as rt_err:
        if str(rt_err).startswith("SOLVE_FAILED"):
            aborted_reason = str(rt_err)
            overall = "SOLVE_FAILED"
        else:
            aborted_reason = f"RuntimeError: {rt_err}"
            overall = "ERROR"
            _log_direct("ERROR", f"run_direct_study aborted: {aborted_reason}")
            try:
                _restore_verify_and_save()
            except Exception as _rv_exc:
                _log_direct("ERROR", f"abort restore/verify failed: {_rv_exc}")
            raise
    except StopIteration as stop:
        overall = str(stop)
        aborted_reason = str(stop)
    except Exception as exc:
        overall = "ERROR"
        aborted_reason = f"{type(exc).__name__}: {exc}"
        _log_direct("ERROR", f"run_direct_study aborted: {aborted_reason}")
        try:
            _restore_verify_and_save()
        except Exception as _rv_exc:
            _log_direct("ERROR", f"abort restore/verify failed: {_rv_exc}")
        raise
    # 6. RESTORE baseline CTE AFTER DOE, verify readback across ALL tracked materials, THEN save!
    pause_checkpoint_gate(
        direct_dir=direct_dir,
        label="restore",
        tracked_materials=list(baseline_snaps.keys()) if baseline_snaps else None,
        ed_snapshot_fn=ed_snapshot_fn,
        ed_refresh_fn=ed_refresh_fn,
        confirm_fn=confirm_fn,
        wait_fn=pause_wait_fn,
        in_flight=False,
    )
    restore_ok, save_ok, verify_ok_restore, verify_status, checked_mats, restore_mismatches = _restore_verify_and_save()

    clean_saved = bool(restore_ok and save_ok and verify_ok_restore and checked_mats)

    _write_json(
        os.path.join(direct_dir, "restore_check.json"),
        {
            "restore_ok": restore_ok,
            "save_ok": save_ok,
            "verify_ok": verify_ok_restore,
            "verify_status": verify_status,
            "checked_materials": checked_mats,
            "clean_saved": clean_saved,
            "mismatches": restore_mismatches,
            "status": "OK" if clean_saved else "RESTORE_MISMATCH",
        },
    )
    _log_direct("RESTORE", f"status={'OK' if clean_saved else 'RESTORE_MISMATCH'} verify_status={verify_status} checked={checked_mats}")

    _write_json(
        resume_path,
        {
            "solves": done_solves,
            "prepped_legs": sorted(list(prepped_legs)),
            "interrupt_cursor": cursor_holder["seq"],
        },
    )
    _write_iteration_plan_csv(os.path.join(direct_dir, "iteration_plan.csv"), plan_csv_rows)

    summary = {
        "overall": overall if (clean_saved or aborted_reason is not None) else "RESTORE_MISMATCH",
        "aborted_reason": aborted_reason,
        "residual_convention": "sim_um - measured_um",
        "clean_saved": clean_saved,
        "restore_status": "OK" if clean_saved else "RESTORE_MISMATCH",
        "restore_verify_status": verify_status,
        "prepped_legs": sorted(list(prepped_legs)),
        "verify": verify_records,
        "verify_ok": verify_ok,
        "data_status": "MOCK" if is_mock_mode else "REAL",
        "doe_state": doe_state,
        "doe_rows": doe_rows,
        "temps": temp_results,
        "measured_source": direct_cfg.get("measured_source"),
    }
    _write_json(os.path.join(direct_dir, "summary.json"), summary)
    return summary


def _self_test() -> int:
    assert evaluate_round_verdict({}, 1.0) == "PENDING_MEASUREMENT_CONTRACT"
    assert evaluate_round_verdict({"leg20": 0.4}, 1.0) == "CONVERGED"
    assert evaluate_round_verdict({"leg20": 2.0, "leg21": -2.0}, 1.0) == "INFEASIBLE_OPPOSITE_SIGN"
    print("[PASS] calib_direct self-test")
    return 0


def _load_warpage_pipeline_execute() -> Callable[..., int]:
    """Lazily load warpage_pipeline.execute_warpage_plan (keeps warpage-study standalone-isolated)."""
    repo_root = C.resolve_repo_root()
    atoms_dir = os.path.join(repo_root, "skills", "warpage-atoms", "scripts")
    if os.path.isdir(atoms_dir) and atoms_dir not in sys.path:
        sys.path.insert(0, atoms_dir)
    try:
        import warpage_pipeline as WP
        return WP.execute_warpage_plan
    except ImportError as ex:
        raise RuntimeError(
            "warpage_pipeline.execute_warpage_plan not available for live solve "
            f"(checked {atoms_dir}). Ensure warpage-atoms is installed or set AI_STCO_REPO_ROOT."
        ) from ex


def normalize_direct_cfg(raw_cfg: Dict[str, Any]) -> Dict[str, Any]:
    """
    Normalize external project profile / direct_cfg aliases into canonical direct_cfg keys:
    - Merges layer_materials / body_materials / body_map -> body_map (preserving per-leg overrides)
    - Supports mesh.element_size_mm / mesh.element_order / solver.cores / materials_xml pass-through.
    """
    cfg = json.loads(json.dumps(raw_cfg or {}))
    merged_bm: Dict[str, str] = {}
    for k in ("layer_materials", "body_materials", "body_map"):
        sub = cfg.get(k)
        if isinstance(sub, dict):
            for bk, mv in sub.items():
                merged_bm[str(bk)] = str(mv)
    if merged_bm:
        cfg["body_map"] = merged_bm
    mesh_blk = cfg.get("mesh")
    if isinstance(mesh_blk, dict):
        if "element_size_mm" in mesh_blk and "element_size_mm" not in cfg:
            cfg["element_size_mm"] = float(mesh_blk["element_size_mm"])
        if "element_order" in mesh_blk and "element_order" not in cfg:
            cfg["element_order"] = str(mesh_blk["element_order"])
    solver_blk = cfg.get("solver")
    if isinstance(solver_blk, dict) and "cores" in solver_blk and "cores" not in cfg:
        cfg["cores"] = int(solver_blk["cores"])
    return cfg


def build_live_solve_fn(
    client: Any,
    direct_cfg: Dict[str, Any],
    pipeline_fn: Optional[Callable[..., int]] = None,
) -> Callable[[str, float, str, float, int, bool, str], Dict[str, Any]]:
    """
    Build real-bridge solve_fn reusing direct_build systems (NEVER calls create_static_structural):
    - Maps leg -> existing Workbench system via direct_cfg['system_map']
    - prep_needed=True  -> slots ('import_trace', 'mesh', 'settings', 'solve', 'results')
    - prep_needed=False -> slots ('import_trace', 'settings', 'solve', 'results') (mesh reuse)
    - Skips ed_materials so shared chain-head ED written by ed_set_cte_fn is preserved
    - Reads result.json -> uz_range_um, signed_bow_um, mesh_nodes, source='real_solve'
    - Fails closed with status='FAIL' + reason on any error / missing file (NEVER falls back to mock)
    - Does NOT touch orchestrator.consume_budget (budget is charged once in run_direct_study).
    """
    direct_cfg = normalize_direct_cfg(direct_cfg)
    exec_fn = pipeline_fn if pipeline_fn is not None else _load_warpage_pipeline_execute()
    sys_map: Dict[str, str] = dict(direct_cfg.get("system_map") or {})
    tref_c = float(direct_cfg.get("tref_c", 175.0))
    base_plan_path = direct_cfg.get("base_plan_path")
    base_plans_by_leg: Dict[str, Any] = dict(direct_cfg.get("plans_by_leg") or {})

    def _live_solve(
        leg: str,
        temp_c: float,
        mat: str,
        cte_ppm: float,
        ridx: int,
        prep_needed: bool,
        out_dir: str,
    ) -> Dict[str, Any]:
        sys_name = sys_map.get(str(leg))
        if not sys_name:
            return {
                "status": "FAIL",
                "source": "real_solve",
                "reason": f"SYSTEM_MAP_MISSING: leg '{leg}' not found in direct_cfg.system_map",
            }

        leg_plan_src = base_plans_by_leg.get(str(leg))
        if isinstance(leg_plan_src, dict):
            plan = json.loads(json.dumps(leg_plan_src))
        elif isinstance(leg_plan_src, str) and os.path.isfile(leg_plan_src):
            plan = _read_json(leg_plan_src)
        elif base_plan_path and os.path.isfile(str(base_plan_path)):
            plan = _read_json(str(base_plan_path))
        else:
            plan = {
                "case_id": f"{leg}_T{temp_c:g}_r{ridx}",
                "geometry": {"quarter_symmetry": bool(direct_cfg.get("quarter_symmetry", True))},
                "materials": {"tref_c": tref_c, "body_map": dict(direct_cfg.get("body_map") or {}), "definitions": []},
                "mesh": {
                    "element_size_mm": float(direct_cfg.get("element_size_mm", 0.4)),
                    "element_order": str(direct_cfg.get("element_order", "linear")),
                },
                "boundary_and_load": {"tref_c": tref_c, "temp_c": float(temp_c)},
                "solver": {"cores": int(direct_cfg.get("cores", 4)), "large_deflection": True},
                "metrology": {"measure_surface": str(direct_cfg.get("measure_surface", "bottom"))},
            }

        plan["case_id"] = f"{leg}_T{temp_c:g}_r{ridx}"
        plan["system_name"] = sys_name
        # Strip creation-time geometry input fields so reusing an existing direct_build system
        # never triggers REUSE_SYSTEM_INPUT_CONFLICT in warpage_pipeline.
        geom_blk = plan.get("geometry")
        if isinstance(geom_blk, dict):
            geom_blk.pop("anf_path", None)
            geom_blk.pop("scdoc_path", None)
            if geom_blk.get("source") == "geometry_file":
                geom_blk.pop("source", None)
        plan.setdefault("boundary_and_load", {})["temp_c"] = float(temp_c)
        plan["boundary_and_load"]["tref_c"] = tref_c
        override_slots = (
            ("import_trace", "mesh", "settings", "solve", "results")
            if prep_needed
            else ("import_trace", "settings", "solve", "results")
        )

        allow_fb = bool(direct_cfg.get("allow_safe_core_fallback", True))
        try:
            rc = int(
                exec_fn(
                    raw_plan=plan,
                    out_dir=out_dir,
                    mock=False,
                    override_slots=override_slots,
                    allow_safe_core_fallback=allow_fb,
                    client=client,
                )
            )
        except Exception as ex:
            return {
                "status": "FAIL",
                "source": "real_solve",
                "reason": f"PIPELINE_EXCEPTION: {ex}",
                "slots_used": list(override_slots),
            }

        result_path = os.path.join(os.path.abspath(out_dir), "result.json")
        if rc != 0:
            fail_diag_p = os.path.join(os.path.abspath(out_dir), "fail_diag.json")
            reason = f"PIPELINE_RC_{rc}"
            fail_cat = "BLOCKED_LICENSE" if rc == 5 else ""
            if os.path.isfile(fail_diag_p):
                try:
                    fd = _read_json(fail_diag_p)
                    fail_cat = str(fd.get("failure_category") or fail_cat)
                    reason = f"{reason}: {fail_cat} {fd.get('error') or ''}".strip()
                except Exception:
                    pass
            return {
                "status": "FAIL",
                "source": "real_solve",
                "reason": reason,
                "failure_category": fail_cat or None,
                "rc": rc,
                "slots_used": list(override_slots),
            }

        if not os.path.isfile(result_path):
            return {
                "status": "FAIL",
                "source": "real_solve",
                "reason": f"MISSING_RESULT_JSON: {result_path}",
                "slots_used": list(override_slots),
            }

        res_doc = _read_json(result_path)
        if str(res_doc.get("status")) != "PASS":
            return {
                "status": "FAIL",
                "source": "real_solve",
                "reason": f"RESULT_STATUS_{res_doc.get('status')}",
                "slots_used": list(override_slots),
            }

        mesh_fp = res_doc.get("mesh_fingerprint") or {}
        return {
            "status": "PASS",
            "source": "real_solve",
            "uz_range_um": float(res_doc["uz_range_um"]),
            "signed_bow_um": float(res_doc.get("signed_bow_um", 0.0)),
            "fit": res_doc.get("fit"),
            "visual_artifacts": res_doc.get("visual_artifacts"),
            "mesh_nodes": int(mesh_fp.get("nodes", 0)),
            "system_name": sys_name,
            "slots_used": list(override_slots),
            "result_json": result_path,
        }

    return _live_solve


def summary_to_exit_code(summary: Dict[str, Any], strict: bool = False) -> int:
    """Map summary.overall to deterministic CLI exit codes (#25 / #27)."""
    ov = str((summary or {}).get("overall") or "")
    if ov in ("INVALID_CONFIG", "LOCK_MISMATCH"):
        return 2
    if ov in ("RESTORE_MISMATCH", "BASELINE_MISMATCH") or str((summary or {}).get("restore_status") or "") == "RESTORE_MISMATCH":
        return 6
    if not strict:
        return 0
    if ov in ("PASS", "FORCED_COMPLETE"):
        return 0
    if ov in ("NOT_CONVERGED", "BLOCKED", "BLOCKED_EVIDENCE_MISSING", "BUDGET_EXHAUSTED"):
        return 3
    if ov == "SOLVE_FAILED":
        return 4
    if ov == "BLOCKED_LICENSE":
        return 5
    if ov in ("RESTORE_MISMATCH", "BASELINE_MISMATCH"):
        return 6
    return 1


def main(argv: Optional[List[str]] = None) -> int:
    import argparse

    raw = argv if argv is not None else sys.argv[1:]
    if "--self-test" in raw or "self-test" in raw:
        return _self_test()

    parser = argparse.ArgumentParser(description="Run direct CTE calibration + gated DOE study (live or --mock).")
    parser.add_argument("--project", required=True, help="Study project directory.")
    parser.add_argument("--config", required=True, help="Direct study config JSON.")
    parser.add_argument("--mock", action="store_true", help="Zero-license offline mock execution.")
    parser.add_argument("--force-doe", action="store_true", help="Explicitly force DOE even if calibration did not converge.")
    parser.add_argument("--legs", default="", help="Optional comma-separated subset of legs to run.")
    parser.add_argument("--temps", default="", help="Optional comma-separated subset of temperatures (C) to run.")
    parser.add_argument("--strict-exit", action="store_true", help="Return non-zero exit codes for NOT_CONVERGED/BLOCKED/SOLVE_FAILED/etc.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=18080)
    args = parser.parse_args(raw)

    direct_cfg = _read_json(args.config)
    direct_dir_early = os.path.join(args.project, "03_runs", "direct")
    os.makedirs(direct_dir_early, exist_ok=True)

    # #27: Validate config BEFORE any dict()/next(iter()) preprocessing or bridge connection!
    early_errs = validate_direct_cfg(direct_cfg)
    if early_errs:
        bad_summary = {"overall": "INVALID_CONFIG", "errors": early_errs}
        _write_json(os.path.join(direct_dir_early, "summary.json"), bad_summary)
        print(json.dumps(bad_summary, ensure_ascii=False, indent=2))
        return summary_to_exit_code(bad_summary, strict=args.strict_exit)

    if args.legs.strip():
        allowed_legs = {x.strip() for x in args.legs.split(",") if x.strip()}
        for lk in ("cal_legs", "verify_legs", "doe_legs"):
            if isinstance(direct_cfg.get(lk), list):
                direct_cfg[lk] = [lg for lg in direct_cfg[lk] if lg in allowed_legs]
    full_temps_before_filter = [float(t) for t in direct_cfg.get("temps_c", [])]
    if args.temps.strip():
        allowed_t = {float(x.strip()) for x in args.temps.split(",") if x.strip()}
        direct_cfg["temps_c"] = [float(t) for t in direct_cfg["temps_c"] if float(t) in allowed_t]
        direct_cfg["full_temps_c"] = full_temps_before_filter

    if args.mock:
        direct_cfg["data_status"] = "MOCK"
        cte_state: Dict[Tuple[str, float], float] = {}
        _m_tunables = {str(k): str(v) for k, v in (direct_cfg.get("tunables_by_temp") or {}).items()}
        _m_def_mat = str(direct_cfg.get("default_material", "EMC_A01"))
        for _tk, _bv in (direct_cfg.get("baseline_cte_ppm") or {}).items():
            cte_state[(_m_tunables.get(str(_tk), _m_def_mat), float(_tk))] = float(_bv)

        def _mock_set_cte(mat: str, temp_c: float, cte_ppm: float) -> None:
            cte_state[(mat, float(temp_c))] = float(cte_ppm)

        def _mock_snap(mat: str) -> Dict[str, Any]:
            rows = [{"temp_c": t, "cte_per_c": v * 1e-6} for (m, t), v in cte_state.items() if m == mat]
            return {"material_name": mat, "tref_c": 175.0, "secant_cte_table": rows}

        def _mock_solve(leg: str, temp_c: float, mat: str, cte_ppm: float, ridx: int, prep: bool, out_dir: str) -> Dict[str, Any]:
            uz = 18.0 + 0.72 * float(cte_ppm) if temp_c < 100.0 else 4.0 + 0.33 * float(cte_ppm)
            return {"status": "PASS", "uz_range_um": round(uz, 4), "signed_bow_um": round(-0.85 * uz, 4), "mesh_nodes": 3339}

        summary = run_direct_study(
            project_dir=args.project,
            direct_cfg=direct_cfg,
            solve_fn=_mock_solve,
            ed_set_cte_fn=_mock_set_cte,
            ed_snapshot_fn=_mock_snap,
            save_project_fn=lambda: True,
            force_doe=args.force_doe,
        )
        summary["data_status"] = "MOCK"
        _write_json(os.path.join(args.project, "03_runs", "direct", "summary.json"), summary)
    else:
        from ai_controller.ansys_client import Ansys2020BridgeClient

        client = Ansys2020BridgeClient(host=args.host, port=args.port, timeout=900.0)
        sys_map: Dict[str, str] = dict(direct_cfg.get("system_map") or {})
        head_sys = str(direct_cfg.get("chain_head") or next(iter(sys_map.values()), "SYS"))

        def _live_set_cte(mat: str, temp_c: float, cte_ppm: float) -> None:
            client.ed_set_cte_point(material_name=mat, temp_c=temp_c, cte_per_c=float(cte_ppm) * 1e-6, system_name=head_sys)

        def _live_snap(mat: str) -> Dict[str, Any]:
            return client.ed_get_material_snapshot(material_name=mat, system_name=head_sys)

        def _live_refresh() -> None:
            target_names = list(sys_map.values())
            if hasattr(client, "refresh_models") and target_names:
                client.refresh_models(system_names=target_names)
            elif hasattr(client, "exec_custom_script") and target_names:
                code_lines = []
                for sname in target_names:
                    esc = str(sname).replace('"', '\\"')
                    code_lines.append(f'_s = GetSystem(Name="{esc}")')
                    code_lines.append('if _s is not None: _s.GetComponent(Name="Model").Refresh()')
                client.exec_custom_script("workbench", "\n".join(code_lines))
            else:
                for sname in target_names:
                    client.sync_and_open_mechanical(system_name=sname)

        if hasattr(client, "hud_status"):
            try:
                client.hud_status(text="正在执行多温度直写标定与 DOE...", bg_rgb=[255, 244, 206], run_dir=direct_dir_early)
            except Exception:
                pass

        def _live_save() -> bool:
            res = client.save_project(overwrite=True)
            return bool(res.get("saved", True))

        _live_solve = build_live_solve_fn(client=client, direct_cfg=direct_cfg)

        summary = run_direct_study(
            project_dir=args.project,
            direct_cfg=direct_cfg,
            solve_fn=_live_solve,
            ed_set_cte_fn=_live_set_cte,
            ed_snapshot_fn=_live_snap,
            save_project_fn=_live_save,
            force_doe=args.force_doe,
            ed_refresh_fn=_live_refresh,
        )

    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return summary_to_exit_code(summary, strict=args.strict_exit)


if __name__ == "__main__":
    sys.exit(main())
