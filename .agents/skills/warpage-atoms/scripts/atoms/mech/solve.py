# -*- coding: utf-8 -*-
"""
Slot 4: solve
Attaches BOTH:
1. Primary single-surface probe AI_DDZ_Surface scoped to metrology.measure_surface (Review P0 #2)
2. Diagnostic full-model probe AI_DDZ_All scoped to all active solid bodies
Then runs analysis.Solve(True) and validates completion.
"""

MECH_SOLVE_CODE = r'''
def _run_slot(cfg):
    analysis = Model.Analyses[0]
    metro = cfg.get("metrology") or {}
    measure_surface = str(metro.get("measure_surface", "bottom")).strip().lower()
    ns_map = metro.get("surface_ns_map") or {"bottom": "NS_BottomSurface", "top": "NS_TopSurface"}

    # Clean previous AI solution probes idempotently
    for ch in list(analysis.Solution.Children):
        if str(ch.Name).startswith("AI_"):
            ch.Delete()

    surf_loc, surf_source = _find_surface_selection(measure_surface, ns_map)
    ddz_surf = analysis.Solution.AddDirectionalDeformation()
    ddz_surf.Name = "AI_DDZ_Surface"
    ddz_surf.NormalOrientation = NormalOrientationType.ZAxis
    ddz_surf.Location = surf_loc

    all_sel, body_count = _all_solid_body_selection()
    ddz_all = analysis.Solution.AddDirectionalDeformation()
    ddz_all.Name = "AI_DDZ_All"
    ddz_all.NormalOrientation = NormalOrientationType.ZAxis
    ddz_all.Location = all_sel

    solve_cfg = cfg.get("solve") or {}
    solver_cfg = cfg.get("solver") or {}
    add_eqv = bool(solve_cfg.get("add_equivalent_stress", solver_cfg.get("add_equivalent_stress", False)))
    eqv_obj = None
    if add_eqv:
        try:
            eqv_obj = analysis.Solution.AddEquivalentStress()
            eqv_obj.Name = "AI_EqvStress_All"
            eqv_obj.Location = all_sel
        except Exception:
            eqv_obj = None

    analysis.Solve(True)

    sol_state = str(analysis.Solution.ObjectState)
    # Verify numerical availability on primary probe
    max_um = _quantity_to_um(ddz_surf.Maximum)
    min_um = _quantity_to_um(ddz_surf.Minimum)
    eqv_max_mpa = None
    if eqv_obj is not None:
        try:
            eqv_max_mpa = float(eqv_obj.Maximum.Value)
        except Exception:
            eqv_max_mpa = None
    try:
        ddz_surf.Activate()
    except Exception:
        pass

    return {
        "slot_ok": True,
        "slot": "solve",
        "solution_state": sol_state,
        "measure_surface": measure_surface,
        "surface_scope_source": surf_source,
        "preview_uz_max_um": max_um,
        "preview_uz_min_um": min_um,
        "preview_uz_range_um": max_um - min_um,
        "solid_bodies_in_all_probe": body_count,
        "add_equivalent_stress": add_eqv,
        "equivalent_stress_max": eqv_max_mpa,
    }
'''
