---
name: warpage-tune
description: Use when attaching to a running Ansys 2020 R2 Workbench bridge during a paused checkpoint or interactive session to inspect or adjust CTE, mesh size, core count, reference temperature, save, pause, resume, or inspect the interrupts.jsonl ledger.
---

# Live Warpage Tuning & Interrupt Ledger (`warpage-tune`)

## Overview

Provides safe, audited runtime interventions over the `:18080` Workbench bridge while recording monotonic sequence entries in `<run_dir>/interrupts.jsonl` for orchestrator consumption (`warpage-study`).

## Hard Rules

- **External CTE unit is strictly `ppm/℃`.** Use `--cte-ppm 14.0` (raw `1/℃` like `1.4e-5` is rejected before touching Workbench).
- **Non-math vs math write separation:** `set_cores` is **NOT** a math write and MUST NOT invalidate an active calibration round. Math writes carry an explicit `invalidation_scope`:
  - `set_cte` / `set_env_temp` → `"cte"`
  - `set_mesh_size` / `regen_mesh` → `"mesh"` (clears `_prepped_legs` on retry)
  - `set_body_material` → `"prep"` (clears `_prepped_legs` on retry)
  - `set_dd_scope` → `"post"`
- **Pause semantics:** `pause` writes `<run_dir>/pause_request` and takes effect at the **next checkpoint**, NOT as an immediate process kill.

## Quick Commands

```powershell
python skills/warpage-tune/scripts/warpage_tune.py --run-dir <run_dir> inspect
python skills/warpage-tune/scripts/warpage_tune.py --run-dir <run_dir> get-material --material EMC_A01 --system SYS
python skills/warpage-tune/scripts/warpage_tune.py --run-dir <run_dir> set-cte --material EMC_A01 --temp 25 --cte-ppm 14.0 --system SYS
python skills/warpage-tune/scripts/warpage_tune.py --run-dir <run_dir> set-cores --cores 4
python skills/warpage-tune/scripts/warpage_tune.py --run-dir <run_dir> set-mesh-size --element-size-mm 0.25 --leg leg20
python skills/warpage-tune/scripts/warpage_tune.py --run-dir <run_dir> pause --stop-at settings --leg leg20
python skills/warpage-tune/scripts/warpage_tune.py --run-dir <run_dir> resume
python skills/warpage-tune/scripts/warpage_tune.py --run-dir <run_dir> history
```

Run `python skills/warpage-tune/scripts/sync_install.py` after any edit.
