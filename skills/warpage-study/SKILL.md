---
name: warpage-study
description: Use when orchestrating an end-to-end SIP package warpage study across material calibration, independent verification, gated DOE comparison, project locking, solve budgeting, or formal Q0-Q4 reporting in Ansys 2020 R2.
---

# Package Warpage Project Orchestration (`warpage-study`)

## Overview

Orchestrates multi-leg package warpage studies (`CAL → merge → VERIFY → gated DOE → RESTORE & verified SAVE`) on top of `warpage-atoms` and `warpage-tune` with fail-closed gates, full-file lock integrity, unified residual signs, and Q0–Q4 qualification reporting.

## Non-Negotiable Engineering Rules

- **Unified residual convention:** **`residual_um = sim_um − measured_um`** everywhere (ledger, diagnosis, CSV, report).
- **Unified external CTE unit:** **`ppm/℃`** everywhere (`tunables_by_temp` supports distinct materials per temperature, including negative-CTE materials such as `-120 ppm/℃`).
- **Anti-circular evidence check:** `measured_source` must reference real physical measurements; simulation/mock/copy sources are rejected (`UNCALIBRATED_EVIDENCE_MISSING`).
- **Full-file lock & read-only guard:** `orchestrator.verify_lock()` checks `profile.json`, `cases.json`, AND every file hash in `00_input/`; `guard.py` checks double-open Workbench processes read-only (never `taskkill`).
- **Full baseline & restore verification:** `verify_baseline()` checks `Tref`, `Density`, `E(T)`, `ν(T)`, and `Secant CTE(T)`. `RESTORE` sets `clean_saved=True` ONLY when `restore_ok and save_ok and verify_ok`; otherwise marks `RESTORE_MISMATCH`.
- **Budget & license gates:** Every real solve consumes `1` from `02_state/state.json` (`BUDGET_EXHAUSTED` halts). `BLOCKED_LICENSE` never charges budget and never retries.
- **Parameter-fingerprinted resume:** Resume keys bind `(leg, temp_c, round, material, cte_ppm, tref_c)` so changing CTE at the same round number never reuses stale results.
- **Interrupt scope invalidation:** When a `"mesh"` or `"prep"` write triggers `RoundInvalidated`, affected legs are removed from `prepped_legs` so retries actually re-mesh/re-prep. Exceeding retry cap sets `ABORTED_TOO_MANY_INTERRUPTS` (never `INFEASIBLE`).
- **Strict report isolation:** Two temperatures are listed separately (never weighted). `CALIBRATED`, `FORCED_BY_USER`, and `UNCALIBRATED` ranking tables are strictly separated. Algorithm `PASS` ≠ human `engineering_approval`.

## Q0–Q4 Qualification Levels

| Level | Meaning |
|---|---|
| `Q0` | Offline `--mock` validation only (zero physical claims) |
| `Q1` | Real solve `PASS`, uncalibrated (relative same-material comparison only) |
| `Q2` | Single-temp calibrated or `FORCED_BY_USER` override |
| `Q3` | All profile temps `CONVERGED` + independent verify leg `PASS` + verified `measured_source` |
| `Q4` | `Q3` + mesh-independence study + hysteresis correlation (still requires human sign-off) |

## Secondary Calibration (Quadratic Fit & Diagnosis Card) & Gated DOE

1. **Secondary Calibration / Sensitivity Fit (`scripts/calibration_fit.py`):**
   - `2` rounds → linear sensitivity fit (`slope_um_per_ppm`, `R²`, feasible interval `[lo, hi]` for `|sim - meas| <= tol_um`, suggested next CTE).
   - `3+` distinct rounds → **quadratic response fit** (`uz(cte) = a·cte² + b·cte + c`), picking the root closest to the last tested CTE.
   - Zero-sensitivity guard: if `|slope| <= 1e-9`, flags `INFEASIBLE` and explicitly checks whether **WB-side `model_comp.Refresh()` (`sync_and_open_mechanical`)** was called after `ed_set_cte_point()` (mandatory when reusing an open Mechanical 2020 R2 window!).
   - Renders `diagnosis_card.txt` via `render_diagnosis_card()`. Script only suggests; human approves (`PASS ≠ engineering_approval`).

2. **Gated DOE Batch Comparison (`calib_direct.py` Stage C + `report.py`):**
   - Runs **BEFORE** `RESTORE` baseline CTE, strictly gated by `converged_all == True and verify_ok == True`.
   - Blocked by default when uncalibrated (`blocked_doe.json`, state `BLOCKED`). Explicit `force_doe=True` overrides with `FORCED_BY_USER` / `FORCED_BY_USER(VERIFY_FAIL)`.
   - Reports split both temperatures side-by-side (never weighted) and physically isolate `CALIBRATED`, `FORCED_BY_USER`, and `UNCALIBRATED` ranking tables.

## Live Ansys 2020 R2 Gotcha & Dual-Channel Human Intervention (Verified 2026-12-29)

- When reusing an already-open Mechanical 2020 R2 window across calibration rounds, **`ed_set_cte_point()` MUST be followed by WB-side `sync_and_open_mechanical()` (`model_comp.Refresh()`)** before the next solve—otherwise Mechanical silently reuses stale cached material properties from memory (never call Mechanical's broken `RefreshMaterials()`).
- **Dual-channel Human-AI intervention:**
  1. **Preferred — Spoken commands via `warpage-tune`:** `pause` → `set-cte` (enforces `ppm/℃` + readback + `interrupts.jsonl`) → `resume`.
  2. **Supported during pause — Manual Workbench GUI edits:** `calib_direct.pause_checkpoint_gate()` calls `reconcile_gui_material_edits()` on resume to diff live ED snapshots against pre-pause snapshots, log `source="gui_edit"` entries into `interrupts.jsonl` (zero black-box edits), prompt confirmation when `confirm_fn` is provided, trigger WB-side `Model.Refresh()`, and raise `RoundInvalidated` so subsequent solves run on the user's edits.

## Multi-System Chain Builder & Live Run Monitor

- **`scripts/direct_build.py`:** Builds multi-leg Workbench projects with deduplicated External Data `.anf` systems, strict **1-to-1 chain** Engineering Data sharing (never star), one-time material import at chain head, and mandatory **`.wbpj` XML `<DataSharedFrom>` topology assertion** (`FAIL_CHAIN_TOPOLOGY` on broken or star links).
- **`scripts/watch_run.py`:** Always-on-top Tkinter monitor refreshing `run_log.txt` every `2s` with **`【⏸ 暂停】` / `【▶ 继续】`** buttons writing/removing `<direct>/pause_request` (same contract as spoken `warpage-tune pause/resume`).

## Maintenance

Run `python skills/warpage-study/scripts/sync_install.py` after any edit.
