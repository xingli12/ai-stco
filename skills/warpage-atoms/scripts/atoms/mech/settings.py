# -*- coding: utf-8 -*-
"""
Slot 3: settings
Configures Mechanical active unit system (StandardNMM) and solver CPU core count.
"""

MECH_SETTINGS_CODE = r'''
def _run_slot(cfg):
    solver_cfg = cfg.get("solver") or {}
    cores = int(solver_cfg.get("cores", 4))
    unit_sys = str(solver_cfg.get("unit_system", "mm")).strip().lower()

    applied_unit = "unchanged"
    try:
        if unit_sys == "mm":
            ExtAPI.Application.ActiveUnitSystem = MechanicalUnitSystem.StandardNMM
            applied_unit = "StandardNMM"
    except Exception:
        pass

    applied_cores = None
    try:
        for sc in ExtAPI.Application.SolveConfigurations:
            sc.SolveProcessSettings.MaxNumberOfCores = cores
            applied_cores = cores
    except Exception:
        pass

    large_defl = bool(solver_cfg.get("large_deflection", True))
    try:
        Model.Analyses[0].AnalysisSettings.LargeDeflection = large_defl
    except Exception:
        pass

    save_after = bool(solver_cfg.get("save_after_solution", False))
    if save_after:
        try:
            Model.Analyses[0].AnalysisSettings.SaveMAPDLDB = True
        except Exception:
            pass

    return {
        "slot_ok": True,
        "slot": "settings",
        "unit_system": applied_unit,
        "result_unit": str(solver_cfg.get("result_unit", "um")),
        "large_deflection": large_defl,
        "save_after_solution": save_after,
        "requested_cores": cores,
        "applied_cores": applied_cores,
    }
'''
