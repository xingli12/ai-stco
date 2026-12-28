---
name: warpage-atoms
description: Use when running a single Ansys 2020 R2 package warpage simulation, switching thermal load temperatures on an existing mesh, expanding warpage case plans, or extracting single-surface directional Z warpage and quarter-symmetry signed bow metrics without multi-round calibration or batch DOE orchestration.
---

# Package Warpage Single-Run Atomic Pipeline (`warpage-atoms`)

## Overview

Executes a deterministic, fail-closed single package warpage simulation on Ansys Workbench/Mechanical 2020 R2 over the `:18080` non-blocking bridge (or `--mock` zero-license offline mode).

**Violation of the letter of these rules is violation of their spirit.**

## Hard Rules & Red Lines

| Baseline Rationalization / Trap | Mandatory Rule |
|---|---|
| "Call `Model.RefreshMaterials()` in Mechanical after editing ED" | **FORBIDDEN.** `Materials.RefreshMaterials()` / `Model.RefreshMaterials()` freezes Mechanical 2020 R2 GUI. Sync materials ONLY on the Workbench side via `model_comp.Refresh()` (`sync_and_open_mechanical`). |
| "Pass `1.4e-5` (`1/℃`) directly in plans or CLI when user says CTE is `14`" | **External CTE unit is strictly `ppm/℃` (`14.0`).** Raw `1/℃` magnitudes (`0 < \|val\| < 0.01`) are rejected by preflight. Conversion `× 1e-6 → 1/℃` happens ONLY at the Ansys ED write boundary. |
| "Use 2 load steps for 30℃ and 260℃, or call `AddThermalCondition()` again" | **1 load step per run, independently starting from `Tref` (default `175 ℃`).** `import_trace` enforces **exactly 1** `ThermalCondition` (re-values first, deletes extras; any delete failure aborts—never `except: pass`). |
| "Scope Directional Deformation Z to `All Bodies` or use `Total Deformation`" | **Primary warpage is `UZ max - min` (`AI_DDZ_Surface`) on a single exterior `measure_surface` (`bottom` or `top`).** `All Bodies` (`AI_DDZ_All`) mixes thickness expansion/edge singularities and is diagnostic-only. |
| "On a 1/4 model `[0..Hx, 0..Hy]`, 5% inset corner is `(0.95*Hx, 0.95*Hy)`" | **Wrong by 2×.** `Hx = L_full / 2`, so 5% inset of full package `L_full` is **`10%` of `Hx`**: outer corner is `(x0 + 0.90*Hx, y0 + 0.90*Hy)`, `signed_bow = uz(center) - uz(outer_corner)`. Always use `metrics_atoms.compute_surface_metrics(..., quarter_symmetry=True)`. |
| "Sleep and retry in a loop if license is busy or solver fails" | **NEVER poll licenses or blind-retry.** License busy exits immediately with `BLOCKED_LICENSE` (code `5`). Solver failure writes `fail_diag.json` and stops (code `4`); ONLY explicit `--allow-safe-core-fallback` may retry once at `4` cores on HPC parallel core exhaustion (recording `autofix_note.json`). |

## Quick Reference: Commands & Slots

```powershell
# 1. Validate cases spec & expand into per-case atoms_plan JSON files
python skills/warpage-atoms/scripts/cases_build.py --cases <cases.json> --out-dir <plans_dir>

# 2. Full 6-slot single solve (real Ansys Bridge on :18080, or add --mock for zero-license check)
python skills/warpage-atoms/scripts/warpage_pipeline.py --atoms-plan <plan.json> --out-dir <immutable_run_dir>

# 3. Mesh-reused temperature switch solve (skips ed_materials and mesh)
python skills/warpage-atoms/scripts/warpage_pipeline.py --atoms-plan <plan_T260.json> --out-dir <new_run_dir> `
  --slots import_trace,settings,solve,results

# 4. Quality gate & workspace sync (mandatory after any script/template edit)
python skills/warpage-atoms/scripts/sync_install.py
```

| Slot | Responsibility |
|---|---|
| `ed_materials` | Upsert temperature-dependent `E(T)`, `ν(T)`, `Tref`, `Secant CTE(T)` in WB ED + WB-side `Model.Refresh()` |
| `import_trace` | `NumberOfSteps=1`, `EnvironmentTemperature=Tref`, weak springs, 1/4 `NS_SymX`/`NS_SymY` frictionless supports, 4-state material readback audit, single `ThermalCondition` |
| `mesh` | Suppress non-solid bodies, apply element size/order, `GenerateMesh()`, record node/element fingerprint |
| `settings` | Set `StandardNMM` (`mm`) unit system and solver CPU core count |
| `solve` | Attach `AI_DDZ_Surface` (`bottom`/`top`) + diagnostic `AI_DDZ_All`, run `Solve(True)` |
| `results` | Write `surface_nodes.json`, `warpage_mesh_3d.json`, **offline WebGL interactive `warpage_3d.html`**, **ParaView `warpage_3d.vtu`**, **Mechanical viewport PNGs (`views/contour_iso.png`, `contour_top.png`, `contour_bottom.png`)**, `result.json`, weak-spring Z-reaction check, and zero-warpage guard (`\|temp - tref\| > 1e-6` and `uz_range_um >= 1e-3 μm`) |

## Exit Codes (`warpage_pipeline.py`)

- `0`: Explicit `PASS` (verified materials + healthy solve)
- `2`: Input contract violation (`1/℃` passed as `ppm/℃`, `temp == tref`, or `--out-dir` already contains `result.json`)
- `3`: Fail-closed model/health audit rejection (`MATERIAL_MISMATCH`, `MATERIAL_UNVERIFIED`, `ZERO_OR_NOISE_WARPAGE`, `LOAD_STACK_OR_MISSING`)
- `4`: Solver/slot error (`fail_diag.json` written, no silent retry)
- `5`: `BLOCKED_LICENSE` (halted immediately, zero retries)
- `6`: Workbench TCP Bridge (`:18080`) unreachable
