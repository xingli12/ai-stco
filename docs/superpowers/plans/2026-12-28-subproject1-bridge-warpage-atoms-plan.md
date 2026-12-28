# Subproject 1 Implementation Plan: `ansys_bridge` Extension & `warpage-atoms`

> **Spec Reference:** `docs/superpowers/specs/2026-12-28-subproject1-bridge-warpage-atoms-design.md`
> **Discipline:** Strict TDD (`Red -> Verify Fail -> Minimal Green -> Verify Pass -> Refactor`) for all code and `SKILL.md`, followed by live Ansys 2020 R2 verification on `D:\ProgramData\ANSYS Inc\v202`.

## Task 1: Launcher & `ansys_bridge` + `ansys_client.py` Extension
- **Files:**
  - `start_ansys_2020r2_bridge.bat`
  - `ansys_bridge/templates/sc_create_sip_1q.py`
  - `ansys_bridge/bridge_server.wbjn`
  - `ai_controller/ansys_client.py`
  - `ai_controller/test_ansys_client.py`
- **TDD Steps:**
  1. Write `ai_controller/test_ansys_client.py` using a loopback mock TCP server to test all 11 new bridge RPC client methods (`open_project`, `save_project`, `reset_project`, `share_ed_chain`, `create_external_data`, `transfer_external_data_to_setup`, `ed_upsert_material`, `ed_get_material_snapshot`, `ed_set_cte_point`, `import_geometry_file`, `build_parametric_sip_1q`, `run_mech_slot`), plus AST syntax & `ACTION_HANDLERS` completeness checks on `bridge_server.wbjn` and `sc_create_sip_1q.py`.
  2. Run `python ai_controller/test_ansys_client.py` and verify RED failure (`AttributeError` / missing handlers).
  3. Implement `start_ansys_2020r2_bridge.bat` path auto-detection (`AWP_ROOT202`, `D:\ProgramData\ANSYS Inc\v202`, `C:\Program Files\ANSYS Inc\v202`), `sc_create_sip_1q.py`, `bridge_server.wbjn` handlers (Python 2.7 / IronPython 2.7 compatible), and `ansys_client.py` methods + schemas.
  4. Re-run `python ai_controller/test_ansys_client.py` and verify GREEN.

## Task 2: `metrics_atoms.py` & Mechanical Slot Bundler (`slot_bundler.py` + `atoms/mech/*.py`)
- **Files:**
  - `skills/warpage-atoms/scripts/metrics_atoms.py`
  - `skills/warpage-atoms/scripts/atoms/mech/common.py`
  - `skills/warpage-atoms/scripts/atoms/mech/import_trace.py`
  - `skills/warpage-atoms/scripts/atoms/mech/mesh.py`
  - `skills/warpage-atoms/scripts/atoms/mech/settings.py`
  - `skills/warpage-atoms/scripts/atoms/mech/solve.py`
  - `skills/warpage-atoms/scripts/atoms/mech/results.py`
  - `skills/warpage-atoms/scripts/slot_bundler.py`
  - `skills/warpage-atoms/scripts/test_metrics_and_bundler.py`
- **TDD Steps:**
  1. Write `test_metrics_and_bundler.py` covering:
     - `ppm_to_per_c` / `per_c_to_ppm` & physical corridor warnings `[-200, +200] ppm/℃` (Review P0 #1);
     - `signed_bow` equivalence between 1/4 quadrant (`quarter_symmetry=True`) and full 4-quadrant (`quarter_symmetry=False`) on analytical paraboloid $u_z(x,y) = a - b(x^2 + y^2)$, plus `best_fit_plane_rms` (Review P0 #3);
     - Fail-closed lookup tables `audit_material_status` & `evaluate_solve_health` including `ZERO_OR_NOISE_WARPAGE` (`< 1e-3 um` or `|temp - tref| <= 1e-6`, Review P2 #13) and weak spring reaction warning (Review P1 #8);
     - `slot_bundler.bundle_slot(...)` generating valid Python 2.7/3 compatible scripts for all 5 slots, verifying `add_thermal_condition` raises explicitly on extra delete failure (no `except Exception: pass`, Review P1 #10) and `solve` separates `AI_DDZ_Surface` primary probe from `AI_DDZ_All` diagnostic probe (Review P0 #2).
  2. Run `python skills/warpage-atoms/scripts/test_metrics_and_bundler.py` and verify RED failure (`ModuleNotFoundError`).
  3. Implement `metrics_atoms.py`, `atoms/mech/*.py`, and `slot_bundler.py` (each with `--self-test` entry point).
  4. Re-run tests and verify GREEN.

## Task 3: Templates, `cases_build.py`, and `warpage_pipeline.py`
- **Files:**
  - `skills/warpage-atoms/templates/default_plan.json`
  - `skills/warpage-atoms/templates/sample_sip_materials.json` (aligned with public case A-01 `Tref=175℃`)
  - `skills/warpage-atoms/scripts/cases_build.py`
  - `skills/warpage-atoms/scripts/warpage_pipeline.py`
  - `skills/warpage-atoms/scripts/test_pipeline_offline.py`
- **TDD Steps:**
  1. Write `test_pipeline_offline.py` testing:
     - `cases_build.py` strong-type preflight validation (rejecting `1/℃` magnitude in `secant_cte_ppm`, rejecting `temp_c == tref_c`, expanding multi-temp cases into `plan_<case>.json`);
     - `warpage_pipeline.py --mock` full 5-slot run producing immutable `request_plan.json`, `actual_model_state.json`, `surface_nodes.json`, `result.json` (exit 0);
     - Immutable output directory guard (re-running on existing `result.json` exits with code 2);
     - Cropped slot run (`--slots import_trace,settings,solve,results`) preserving mesh fingerprint;
     - Simulated `BLOCKED_LICENSE` error returning exit code 5 without retry, and ordinary solve failure writing `fail_diag.json` returning exit code 4 without retry unless `--allow-safe-core-fallback` is explicitly passed (Review P1 #9).
  2. Run `python skills/warpage-atoms/scripts/test_pipeline_offline.py` and verify RED.
  3. Implement templates, `cases_build.py`, and `warpage_pipeline.py`.
  4. Re-run tests and verify GREEN.

## Task 4: Quality Gate `check_all.py` & Installer `sync_install.py`
- **Files:**
  - `skills/warpage-atoms/scripts/check_all.py`
  - `skills/warpage-atoms/scripts/sync_install.py`
  - `skills/warpage-atoms/scripts/test_gates.py`
- **TDD Steps:**
  1. Write `test_gates.py` testing discovery assertion (unregistered `.py` file causes `check_all` to fail closed) and `sync_install` refusing to copy when source check fails, then copying + MD5-verifying + re-checking when source passes.
  2. Run `test_gates.py` and verify RED.
  3. Implement `check_all.py` and `sync_install.py`.
  4. Run `check_all.py` and `test_gates.py` and verify GREEN.

## Task 5: `skills/warpage-atoms/SKILL.md` (Process TDD via `writing-skills`)
- **Files:**
  - `skills/warpage-atoms/SKILL.md`
  - `.agents/skills/warpage-atoms/` (via `sync_install.py`)
- **TDD Steps:**
  1. **RED:** Dispatch a read-only `research` subagent without `SKILL.md` on a pressure prompt ("Quickly run a single SIP package warpage check at 30C and 260C, refresh materials, report total warpage and signed bow on 1/4 model") and capture baseline mistakes/rationalizations.
  2. **GREEN:** Author concise `skills/warpage-atoms/SKILL.md` (`description: Use when...` third-person trigger-only, hard rules, slot table, exit codes, common rationalizations/red lines).
  3. Run `sync_install.py` to publish to `.agents/skills/warpage-atoms` and verify with subagent compliance test.

## Task 6: Live Ansys 2020 R2 End-to-End Verification (`verify_real_ansys.py`)
- **Files:**
  - `skills/warpage-atoms/scripts/verify_real_ansys.py`
- **Verification Steps:**
  1. Launch `D:\ProgramData\ANSYS Inc\v202\Framework\bin\Win64\RunWB2.exe -I -R ansys_bridge\bridge_server.wbjn` in background session.
  2. Execute `verify_real_ansys.py` against `:18080`:
     - Build 1/4 A-01 SIP geometry (`Substrate + Die + EMC`) in SpaceClaim V20 and assert 4 Named Selections;
     - Write A-01 temperature-dependent materials (`Tref=175℃`), mutate 1 temperature point via `ed_set_cte_point`, and assert full snapshot readback (`ed_get_material_snapshot`);
     - Solve Round 1 (`25℃`, full 5 slots) -> assert `status == "PASS"`, compare `bottom` vs `top` vs `all` `uz_range_um`, assert `signed_bow_um` sign;
     - Solve Round 2 (`250℃`, cropped mesh-reuse slots `import_trace,settings,solve,results`) -> assert mesh node count unchanged, `thermal_condition_count == 1` (closing Review P1 #10 real-machine verification!), and opposite thermal bending direction vs `25℃`;
     - Save project `.wbpj` and assert `saved == True`.
