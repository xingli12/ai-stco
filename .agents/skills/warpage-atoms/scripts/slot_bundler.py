#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Mechanical Slot Script Bundler.
Compiles modular IronPython 2.7 slot snippets (atoms/mech/*.py) + normalized plan JSON
into a self-contained Mechanical script with top-level exception capture and JSON receipt output.
"""

from __future__ import annotations

import ast
import json
import sys
from typing import Any, Dict, Optional

from atoms.mech.atomic_ops import ATOMIC_OP_REGISTRY
from atoms.mech.common import MECH_COMMON_CODE
from atoms.mech.import_trace import MECH_IMPORT_TRACE_CODE
from atoms.mech.mesh import MECH_MESH_CODE
from atoms.mech.results import MECH_RESULTS_CODE
from atoms.mech.settings import MECH_SETTINGS_CODE
from atoms.mech.solve import MECH_SOLVE_CODE

SLOT_CODE_REGISTRY: Dict[str, str] = {
    "import_trace": MECH_IMPORT_TRACE_CODE,
    "mesh": MECH_MESH_CODE,
    "settings": MECH_SETTINGS_CODE,
    "solve": MECH_SOLVE_CODE,
    "results": MECH_RESULTS_CODE,
}

VALID_MECH_SLOTS = tuple(SLOT_CODE_REGISTRY.keys())
VALID_ATOMIC_OPS = tuple(ATOMIC_OP_REGISTRY.keys())


def _escape_for_raw_triple_double_quotes(text: str) -> str:
    return text.replace("\\", "\\\\").replace('"', '\\"')


def bundle_mech_slot(
    slot_name: str,
    plan: Dict[str, Any],
    result_json_path: str,
    extra_paths: Optional[Dict[str, str]] = None,
) -> str:
    """Bundle a single Mechanical slot + plan config into an IronPython 2.7 executable script."""
    if slot_name not in SLOT_CODE_REGISTRY:
        raise ValueError(f"Unknown Mechanical slot '{slot_name}'. Valid slots: {VALID_MECH_SLOTS}")

    runtime_cfg = dict(plan)
    if extra_paths:
        if "surface_nodes_path" in extra_paths:
            runtime_cfg["_surface_nodes_path"] = extra_paths["surface_nodes_path"]
        if "mesh_3d_path" in extra_paths:
            runtime_cfg["_mesh_3d_path"] = extra_paths["mesh_3d_path"]
        if "views_dir" in extra_paths:
            runtime_cfg["_views_dir"] = extra_paths["views_dir"]

    cfg_json = json.dumps(runtime_cfg, ensure_ascii=False)
    cfg_escaped = _escape_for_raw_triple_double_quotes(cfg_json)
    out_escaped = _escape_for_raw_triple_double_quotes(result_json_path)

    slot_body = SLOT_CODE_REGISTRY[slot_name]
    script = f"""# -*- coding: utf-8 -*-
{MECH_COMMON_CODE}

{slot_body}

def _execute_bundle():
    out_path = "{out_escaped}"
    raw_cfg = "{cfg_escaped}"
    try:
        cfg_obj = _JSON_SER.DeserializeObject(raw_cfg)
        # Convert .NET Dictionary/ArrayList recursively
        def _conv(o):
            if o is None or isinstance(o, (bool, int, float, str)):
                return o
            try:
                if isinstance(o, unicode):
                    return o
            except NameError:
                pass
            if hasattr(o, "Keys") and hasattr(o, "__getitem__"):
                d = {{}}
                for k in o.Keys:
                    d[str(k)] = _conv(o[k])
                return d
            if hasattr(o, "__iter__"):
                return [_conv(x) for x in o]
            return o
        py_cfg = _conv(cfg_obj)
        res = _run_slot(py_cfg)
        _write_slot_json(out_path, res)
    except Exception as ex:
        _write_slot_json(out_path, {{
            "slot_ok": False,
            "slot": "{slot_name}",
            "error": str(ex),
            "traceback": traceback.format_exc(),
        }})

_execute_bundle()
"""
    return script


def bundle_atomic_op(
    op_name: str,
    plan: Dict[str, Any],
    result_json_path: str,
    extra_paths: Optional[Dict[str, str]] = None,
) -> str:
    """Bundle a single fine-grained atomic operation into an IronPython 2.7 executable script."""
    if op_name not in ATOMIC_OP_REGISTRY:
        raise ValueError(f"Unknown atomic op '{op_name}'. Valid ops: {VALID_ATOMIC_OPS}")
    runtime_cfg = dict(plan)
    if extra_paths:
        if "views_dir" in extra_paths:
            runtime_cfg["_views_dir"] = extra_paths["views_dir"]
    cfg_escaped = _escape_for_raw_triple_double_quotes(json.dumps(runtime_cfg, ensure_ascii=False))
    out_escaped = _escape_for_raw_triple_double_quotes(result_json_path)
    op_body = ATOMIC_OP_REGISTRY[op_name]
    return f"""# -*- coding: utf-8 -*-
{MECH_COMMON_CODE}

{op_body}

def _execute_atomic():
    out_path = "{out_escaped}"
    raw_cfg = "{cfg_escaped}"
    try:
        cfg_obj = _JSON_SER.DeserializeObject(raw_cfg)
        def _conv(o):
            if o is None or isinstance(o, (bool, int, float, str)):
                return o
            try:
                if isinstance(o, unicode):
                    return o
            except NameError:
                pass
            if hasattr(o, "Keys") and hasattr(o, "__getitem__"):
                return {{str(k): _conv(o[k]) for k in o.Keys}}
            if hasattr(o, "__iter__"):
                return [_conv(x) for x in o]
            return o
        res = _run_slot(_conv(cfg_obj))
        _write_slot_json(out_path, res)
    except Exception as ex:
        _write_slot_json(out_path, {{
            "slot_ok": False,
            "op": "{op_name}",
            "error": str(ex),
            "traceback": traceback.format_exc(),
        }})

_execute_atomic()
"""


def _self_test() -> int:
    dummy_plan = {"case_id": "self_test", "boundary_and_load": {"tref_c": 175.0, "temp_c": 30.0}}
    for s in VALID_MECH_SLOTS:
        code = bundle_mech_slot(s, dummy_plan, f"F:/tmp/{s}.json")
        ast.parse(code)
        assert "RefreshMaterials(" not in code
    for op in VALID_ATOMIC_OPS:
        code_op = bundle_atomic_op(op, dummy_plan, f"F:/tmp/op_{op}.json", extra_paths={"views_dir": "F:/tmp/v"})
        ast.parse(code_op)
        assert "RefreshMaterials(" not in code_op
    print("[PASS] slot_bundler self-test")
    return 0


if __name__ == "__main__":
    if "--self-test" in sys.argv or "self-test" in sys.argv:
        sys.exit(_self_test())
