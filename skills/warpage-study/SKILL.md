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

## Maintenance

Run `python skills/warpage-study/scripts/sync_install.py` after any edit.
