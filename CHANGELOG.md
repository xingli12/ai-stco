# Changelog

All notable changes to `ai-stco` are documented in this file.
Current version matches [`VERSION`](VERSION) (`0.2.0`).

## [0.2.0] - 2026-12-29

### Added
- **Unified Lifecycle & Full-Stack Atomic CLI** (`skills/warpage-atoms/scripts/wb_atoms.py`, commit `ffcdb6f`): 33 JSON-outputting subcommands across Workbench, SpaceClaim, Engineering Data, Mechanical, HUD, and zero-license diagnostics (`hpc-precheck`, `read-solve-out`, `fit-surface`).
- **Fine-Grained Mechanical Atomic Ops** (`skills/warpage-atoms/scripts/atoms/mech/atomic_ops.py`, commit `a111226`): Extracted 8 reusable ops (`set_symmetry_bc`, `import_external_trace`, `assign_body_materials`, `set_thermal_condition`, `set_solver_cores`, `add_result_probes`, `extract_surface_nodes_meta`, `export_contour_views`) and registered `lifecycle_atoms` (`plan_allowed: false`).
- **Project W Behavioral Fixtures** (`test_project_w_fixture.py` `a`–`j` & `test_project_w_behavior.py` `A1`–`F15`, commit `7669e9d`): Offline coverage for 19-body packages, 5-column CTE/E(T)/ν(T) curves, GUI edit adoption, mesh invalidation cascade, budget exhaustion, and bad-config guards.
- **Knowledge Base** (`kb/`, commit `31d3005`): Empirical Ansys 2020 R2 API gotchas, HPC licensing & `solve.out` diagnostics, and warpage metrology rules.
- **Live HUD & Consumer-Chain Fixes** (commits `5cb9bbf`, `d986491`, `7669e9d`): Resizable/draggable `CopilotHudForm` with `StepLabel`, 40-line incremental `LogBox`, live action echo, `refresh_models` decoupled from `ALLOW_CUSTOM_EXEC=0`, `xml_snapshot_fallback` for ED XML export/import on 2020 R2, `fit.json` auto-integration, and atomic port locking (`O_CREAT|O_EXCL`).

### Verified
- Local Ansys 2020 R2 live smoke tests recorded in `docs/LIVE_VERIFICATION_REPORT_2026-12-29.md` and `docs/rebuild/REBUILD_OPTIMIZATION_REPORT_2026-12-29.md` §3.10.
- All 4 skills (`sip-to-anf`, `warpage-atoms`, `warpage-tune`, `warpage-study`) pass both repo-root and isolated standalone `check_all.py` (`rc=0`).
- **Pending external verification**: Real `.sip → .anf` conversion (`sip-to-anf`) and real `.anf` External Data → Mechanical Imported Trace verification (no real ECAD files in repo).
