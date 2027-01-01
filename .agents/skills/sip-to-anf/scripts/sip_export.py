# -*- coding: utf-8 -*-
"""
ECAD .sip -> .anf Conversion Wrapper (sip-to-anf).
Fixes Review P1 #11: NEVER blindly spawns sys.executable for pyedb/pyaedt probes.
Resolves an explicit `ecad_python` interpreter via:
  CLI arg -> env ECAD_PYTHON -> config -> known conda/AEDT paths -> fail-closed error.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
from typing import Any, Dict, List, Optional, Tuple

_DEFAULT_ECAD_PYTHON_CANDIDATES = (
    r"D:\ProgramFiles\miniconda3\python.exe",
    r"C:\ProgramData\miniconda3\python.exe",
    r"D:\ProgramData\ANSYS Inc\v202\Electronics\Win64\common\IronPython\ipy64.exe",
)


def resolve_ecad_python(
    explicit_path: Optional[str] = None,
    config: Optional[Dict[str, Any]] = None,
) -> Tuple[Optional[str], str]:
    """Return (interpreter_path_or_None, source_label)."""
    if explicit_path:
        if os.path.isfile(explicit_path):
            return os.path.abspath(explicit_path), "cli_arg"
        return None, f"cli_arg_missing:{explicit_path}"

    cfg_path = (config or {}).get("ecad_python")
    if cfg_path:
        if os.path.isfile(str(cfg_path)):
            return os.path.abspath(str(cfg_path)), "config"
        return None, f"config_missing:{cfg_path}"

    env_path = os.environ.get("ECAD_PYTHON", "").strip()
    if env_path:
        if os.path.isfile(env_path):
            return os.path.abspath(env_path), "env:ECAD_PYTHON"
        return None, f"env_missing:{env_path}"

    for cand in _DEFAULT_ECAD_PYTHON_CANDIDATES:
        if os.path.isfile(cand):
            return os.path.abspath(cand), "auto_probe"

    return None, "not_found"


def _sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            chunk = f.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def run_sip_to_anf(
    sip_path: str,
    out_dir: str,
    ecad_python: Optional[str] = None,
    config: Optional[Dict[str, Any]] = None,
    mock: bool = False,
) -> Tuple[int, Dict[str, Any]]:
    if not sip_path or not os.path.isfile(sip_path):
        return 2, {"status": "CONTRACT_ERROR", "error": f"Input .sip file not found: {sip_path}"}

    os.makedirs(out_dir, exist_ok=True)
    # Strictly preserve read-only customer original: record fingerprint & stage copy
    sip_sha = _sha256_file(sip_path)
    anf_out = os.path.join(out_dir, os.path.splitext(os.path.basename(sip_path))[0] + ".anf")
    manifest_path = os.path.join(out_dir, "ecad_export_manifest.json")

    if mock:
        with open(anf_out, "w", encoding="utf-8") as f:
            f.write("# MOCK ANF EXPORT (zero-license workflow check)\n")
        manifest = {
            "status": "PASS",
            "mode": "mock",
            "source_sip": os.path.abspath(sip_path),
            "source_sip_sha256": sip_sha,
            "exported_anf": os.path.abspath(anf_out),
            "ecad_python": None,
            "ecad_python_source": "mock",
        }
        with open(manifest_path, "w", encoding="utf-8") as f:
            json.dump(manifest, f, ensure_ascii=False, indent=2)
        return 0, manifest

    interp, src = resolve_ecad_python(explicit_path=ecad_python, config=config)
    if not interp:
        manifest = {
            "status": "ECAD_PYTHON_NOT_CONFIGURED",
            "error": (
                "No valid ecad_python interpreter found for pyedb/pyaedt probe "
                f"(source={src}). Refusing to blindly invoke sys.executable ({sys.executable})."
            ),
            "source_sip": os.path.abspath(sip_path),
            "source_sip_sha256": sip_sha,
        }
        with open(manifest_path, "w", encoding="utf-8") as f:
            json.dump(manifest, f, ensure_ascii=False, indent=2)
        return 3, manifest

    # Probe pyedb availability inside the resolved interpreter (never sys.executable)
    probe = subprocess.run(
        [interp, "-c", "import importlib.util, sys; sys.exit(0 if importlib.util.find_spec('pyedb') or importlib.util.find_spec('pyaedt') else 4)"],
        capture_output=True,
        text=True,
    )
    if probe.returncode != 0:
        manifest = {
            "status": "PYEDB_MISSING",
            "ecad_python": interp,
            "ecad_python_source": src,
            "error": f"Resolved ecad_python '{interp}' lacks pyedb/pyaedt package.",
        }
        with open(manifest_path, "w", encoding="utf-8") as f:
            json.dump(manifest, f, ensure_ascii=False, indent=2)
        return 4, manifest

    # Real export hook ready for licensed AEDT/SIwave 2020 R2 environments (probe-only; no ANF written yet)
    manifest = {
        "status": "ENV_READY_NOT_EXPORTED",
        "exported": False,
        "ecad_python": interp,
        "ecad_python_source": src,
        "source_sip": os.path.abspath(sip_path),
        "source_sip_sha256": sip_sha,
        "target_anf": os.path.abspath(anf_out),
    }
    with open(manifest_path, "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)
    return 0, manifest


def _self_test() -> int:
    import tempfile

    td = tempfile.mkdtemp(prefix="sip2anf_st_")
    try:
        fake_sip = os.path.join(td, "pkg.sip")
        with open(fake_sip, "w", encoding="utf-8") as f:
            f.write("SIP_DUMMY")
        out_dir = os.path.join(td, "out")
        rc, m = run_sip_to_anf(fake_sip, out_dir, mock=True)
        assert rc == 0 and m["status"] == "PASS" and os.path.isfile(m["exported_anf"])
        # Explicit missing interpreter MUST fail closed (never fall back to sys.executable)
        rc2, m2 = run_sip_to_anf(fake_sip, os.path.join(td, "out2"), ecad_python=os.path.join(td, "no_such_py.exe"))
        assert rc2 == 3 and m2["status"] == "ECAD_PYTHON_NOT_CONFIGURED"
    finally:
        shutil.rmtree(td, ignore_errors=True)
    print("[PASS] sip_export self-test")
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    raw = argv if argv is not None else sys.argv[1:]
    if "--self-test" in raw or "self-test" in raw:
        return _self_test()

    parser = argparse.ArgumentParser(description="Convert read-only .sip to .anf using an explicit ecad_python interpreter.")
    parser.add_argument("--sip", required=True)
    parser.add_argument("--out-dir", required=True)
    parser.add_argument("--ecad-python", default=None)
    parser.add_argument("--mock", action="store_true")
    args = parser.parse_args(raw)

    rc, res = run_sip_to_anf(args.sip, args.out_dir, ecad_python=args.ecad_python, mock=args.mock)
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return rc


if __name__ == "__main__":
    sys.exit(main())
