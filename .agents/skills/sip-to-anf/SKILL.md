---
name: sip-to-anf
description: Use when converting read-only ECAD .sip layout files to .anf neutral packages using an explicit ecad_python interpreter (pyedb/pyaedt) before mechanical warpage modeling.
---

# ECAD `.sip → .anf` Pre-Processing (`sip-to-anf`)

## Rules

- **Explicit `ecad_python` resolution (never blind `sys.executable`):** Resolves `--ecad-python` → `config["ecad_python"]` → `ECAD_PYTHON` env → known conda/AEDT paths; fails closed with `ECAD_PYTHON_NOT_CONFIGURED` if missing.
- **Customer `.sip` read-only:** Records SHA-256 fingerprint and writes outputs strictly to `--out-dir`.
- **Verification status:** Offline/mock `check_all.py` passes (`rc=0`); live AEDT/SIwave `.sip → .anf` conversion has **not yet been verified on real customer ECAD files** (`待主线复测`).

## Usage

```powershell
python skills/sip-to-anf/scripts/sip_export.py --sip <pkg.sip> --out-dir <out_dir> [--ecad-python <python.exe>] [--mock]
python skills/sip-to-anf/scripts/sync_install.py
```
