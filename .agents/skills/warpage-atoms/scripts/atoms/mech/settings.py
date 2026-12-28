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

    return {
        "slot_ok": True,
        "slot": "settings",
        "unit_system": applied_unit,
        "requested_cores": cores,
        "applied_cores": applied_cores,
    }
'''
