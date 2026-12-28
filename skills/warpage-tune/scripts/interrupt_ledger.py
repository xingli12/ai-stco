#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Runtime Interrupt Ledger (interrupts.jsonl) shared by warpage-tune and warpage-study.
Implements Review fixes:
- P1 #9 : set_cores is strictly EXCLUDED from MATH_WRITE_OPS (does not affect mechanical results).
- P0 #3B: Every math write records its exact invalidation_scope ('cte' | 'mesh' | 'prep' | 'post')
          so RoundInvalidated knows whether to clear _prepped_legs on retry.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import sys
from typing import Any, Dict, List, Optional, Sequence

LEDGER_FILENAME = "interrupts.jsonl"

# Authoritative mapping: math-affecting op -> invalidation scope
_MATH_WRITE_SCOPES: Dict[str, str] = {
    "set_cte": "cte",
    "set_env_temp": "cte",
    "set_mesh_size": "mesh",
    "regen_mesh": "mesh",
    "set_body_material": "prep",
    "set_dd_scope": "post",
}

MATH_WRITE_OPS = frozenset(_MATH_WRITE_SCOPES.keys())


def is_math_write(op: str) -> bool:
    return str(op) in MATH_WRITE_OPS


def invalidation_scope_for(op: str) -> Optional[str]:
    return _MATH_WRITE_SCOPES.get(str(op))


def ledger_path(run_dir: str) -> str:
    return os.path.join(os.path.abspath(run_dir), LEDGER_FILENAME)


def read_all_interrupts(run_dir: str) -> List[Dict[str, Any]]:
    path = ledger_path(run_dir)
    if not os.path.isfile(path):
        return []
    entries: List[Dict[str, Any]] = []
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            s = line.strip()
            if not s:
                continue
            try:
                obj = json.loads(s)
                if isinstance(obj, dict):
                    entries.append(obj)
            except json.JSONDecodeError:
                continue
    return entries


def read_interrupts_since(run_dir: str, cursor_seq: int = 0) -> List[Dict[str, Any]]:
    return [e for e in read_all_interrupts(run_dir) if int(e.get("seq", 0)) > int(cursor_seq)]


def next_seq(run_dir: str) -> int:
    entries = read_all_interrupts(run_dir)
    if not entries:
        return 1
    return max(int(e.get("seq", 0)) for e in entries) + 1


def summarize_invalidation_scopes(entries: Sequence[Dict[str, Any]]) -> List[str]:
    scopes: List[str] = []
    for e in entries:
        if e.get("is_math_write"):
            sc = e.get("invalidation_scope") or invalidation_scope_for(str(e.get("op", "")))
            if sc and sc not in scopes:
                scopes.append(str(sc))
    return scopes


def append_interrupt(
    run_dir: str,
    op: str,
    target: Optional[Dict[str, Any]] = None,
    value: Optional[Dict[str, Any]] = None,
    applied_to_bridge: bool = False,
    source: str = "cli",
    note: str = "",
) -> Dict[str, Any]:
    os.makedirs(run_dir, exist_ok=True)
    seq = next_seq(run_dir)
    scope = invalidation_scope_for(op)
    entry: Dict[str, Any] = {
        "seq": seq,
        "timestamp_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "op": str(op),
        "is_math_write": scope is not None,
        "invalidation_scope": scope,
        "target": dict(target or {}),
        "value": dict(value or {}),
        "applied_to_bridge": bool(applied_to_bridge),
        "source": str(source),
    }
    if note:
        entry["note"] = str(note)

    with open(ledger_path(run_dir), "a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return entry


def _self_test() -> int:
    import shutil
    import tempfile

    td = tempfile.mkdtemp(prefix="il_st_")
    try:
        assert not is_math_write("set_cores")
        e1 = append_interrupt(td, "set_cte", value={"cte_ppm": 14.0})
        e2 = append_interrupt(td, "set_mesh_size", value={"element_size_mm": 0.25})
        assert e1["seq"] == 1 and e2["seq"] == 2
        assert summarize_invalidation_scopes(read_interrupts_since(td, 1)) == ["mesh"]
    finally:
        shutil.rmtree(td, ignore_errors=True)
    print("[PASS] interrupt_ledger self-test")
    return 0


if __name__ == "__main__":
    if "--self-test" in sys.argv or "self-test" in sys.argv:
        sys.exit(_self_test())
