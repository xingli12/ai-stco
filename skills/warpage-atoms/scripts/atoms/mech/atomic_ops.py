# -*- coding: utf-8 -*-
"""
Fine-Grained Reusable Mechanical Atomic Operations (IronPython 2.7 compatible).
Each function can be bundled & executed independently via slot_bundler.bundle_atomic_op()
without re-running an entire composite slot (e.g., set_solver_cores for HPC fallback,
set_thermal_condition for fast temperature switch, assign_body_materials for re-audit).
"""

ATOMIC_SET_SYMMETRY_BC_CODE = r'''
def _run_slot(cfg):
    analysis = Model.Analyses[0]
    bnd = cfg.get("boundary_and_load") or {}
    geom = cfg.get("geometry") or {}
    quarter_sym = bool(geom.get("quarter_symmetry", True))
    sym_type_req = str(bnd.get("symmetry_type", "Symmetric")).strip()
    sym_applied = []
    sym_fallback_reasons = []

    for ch in list(analysis.Children):
        if str(ch.Name) in ("AI_Frictionless_SymX", "AI_Frictionless_SymY", "AI_Symmetry_SymX", "AI_Symmetry_SymY"):
            ch.Delete()

    if quarter_sym:
        for tag, ns_key, axis_idx in (("SymX", "sym_x_ns", 0), ("SymY", "sym_y_ns", 1)):
            ns_name = bnd.get(ns_key, "NS_" + tag)
            ns_obj = _find_named_selection(ns_name)
            loc = ns_obj
            if loc is None:
                bodies = _iter_active_solid_bodies()
                f_ids = []
                coords = []
                tried_attrs = []
                for (_, b) in bodies:
                    for f in b.GetGeoBody().Faces:
                        xmin, ymin, zmin, xmax, ymax, zmax, _area, tried = _face_bounds_and_area(f)
                        tried_attrs = tried
                        if xmin is None:
                            continue
                        cmin = xmin if axis_idx == 0 else ymin
                        cmax = xmax if axis_idx == 0 else ymax
                        coords.append((f.Id, cmin, cmax))
                if coords:
                    amin = min(c[1] for c in coords)
                    amax = max(c[2] for c in coords)
                    tol = max(1e-4 * abs(amax - amin), 1e-7)
                    f_ids = [c[0] for c in coords if abs(c[1] - amin) <= tol and abs(c[2] - amin) <= tol]
                if not f_ids:
                    raise RuntimeError(
                        "Missing Named Selection '%s' and auto-symmetry face detection empty (tried_attrs=%s)."
                        % (ns_name, str(tried_attrs))
                    )
                sel = ExtAPI.SelectionManager.CreateSelectionInfo(SelectionTypeEnum.GeometryEntities)
                sel.Ids = f_ids
                loc = sel

            applied_sym = False
            if sym_type_req.lower() == "symmetric":
                try:
                    sym_folder = getattr(Model, "Symmetry", None)
                    if sym_folder is None and hasattr(Model, "AddSymmetry"):
                        sym_folder = Model.AddSymmetry()
                    if sym_folder is not None and hasattr(sym_folder, "AddSymmetryRegion"):
                        sr = sym_folder.AddSymmetryRegion()
                        sr.Name = "AI_Symmetry_" + tag
                        sr.Location = loc
                        if hasattr(sr, "SymmetryNormal"):
                            sr.SymmetryNormal = SymmetryNormalType.XAxis if axis_idx == 0 else SymmetryNormalType.YAxis
                        sym_applied.append(sr.Name)
                        applied_sym = True
                except Exception as sym_ex:
                    sym_fallback_reasons.append(tag + ":" + str(sym_ex))
            if not applied_sym:
                if sym_type_req.lower() == "symmetric" and not sym_fallback_reasons:
                    sym_fallback_reasons.append(tag + ":AddSymmetryRegion_unavailable_fallback_Frictionless")
                fs = analysis.AddFrictionlessSupport()
                fs.Name = "AI_Frictionless_" + tag
                fs.Location = loc
                sym_applied.append(fs.Name)

    return {
        "slot_ok": True,
        "op": "set_symmetry_bc",
        "quarter_symmetry": quarter_sym,
        "symmetry_type_requested": sym_type_req,
        "symmetry_supports": sym_applied,
        "symmetry_fallback_reasons": sym_fallback_reasons,
    }
'''

ATOMIC_IMPORT_EXTERNAL_TRACE_CODE = r'''
def _run_slot(cfg):
    mats = cfg.get("materials") or {}
    trace_cfg = cfg.get("trace") or {}
    trace_material = str(mats.get("trace_material") or trace_cfg.get("trace_material") or "").strip()
    trace_discretization = str(trace_cfg.get("trace_discretization") or mats.get("trace_discretization") or "").strip()
    trace_scope_all_bodies = bool(trace_cfg.get("trace_scope_all_bodies", mats.get("trace_scope_all_bodies", True)))
    trace_config_applied = {
        "trace_material": trace_material or None,
        "trace_discretization": trace_discretization or None,
        "trace_scope_all_bodies": trace_scope_all_bodies,
        "applied_objects": [],
    }
    trace_status_box = ["SKIPPED_NO_TRACE"]
    trace_candidates_found = []
    tree_dump = []

    def _apply_trace_settings(obj):
        applied = {"name": str(getattr(obj, "Name", "")), "fields": []}
        if trace_material:
            for attr in ("Material", "TraceMaterial", "ConductorMaterial"):
                if hasattr(obj, attr):
                    try:
                        setattr(obj, attr, trace_material)
                        applied["fields"].append(attr + "=" + trace_material)
                        break
                    except Exception:
                        pass
        if trace_discretization:
            for attr in ("Discretization", "MappingType", "TraceDiscretization"):
                if hasattr(obj, attr):
                    try:
                        setattr(obj, attr, trace_discretization)
                        applied["fields"].append(attr + "=" + trace_discretization)
                        break
                    except Exception:
                        pass
        if trace_scope_all_bodies and hasattr(obj, "Location"):
            try:
                all_sel_tr, _cnt_tr = _all_solid_body_selection()
                obj.Location = all_sel_tr
                applied["fields"].append("Location=all_bodies")
            except Exception:
                pass
        trace_config_applied["applied_objects"].append(applied)

    def _walk_tree(node, depth, parent_path):
        if depth > 6 or node is None:
            return
        kids = []
        try:
            kids = list(getattr(node, "Children", []) or [])
        except Exception:
            kids = []
        for ch in kids:
            tname = str(ch.GetType().Name)
            cname = str(getattr(ch, "Name", ""))
            cur_path = parent_path + "/" + cname
            if depth <= 3 and len(tree_dump) < 80:
                tree_dump.append({"path": cur_path, "name": cname, "type": tname, "depth": depth})
            is_trace_cand = (
                ("Imported" in tname)
                or ("ExternalData" in tname)
                or (("Imported" in cname or "Trace" in tname) and hasattr(ch, "ImportLoad"))
            )
            if is_trace_cand:
                trace_candidates_found.append({"name": cname, "type": tname, "path": cur_path, "has_import_load": hasattr(ch, "ImportLoad")})
                _apply_trace_settings(ch)
                if hasattr(ch, "ImportLoad"):
                    try:
                        ch.ImportLoad()
                        trace_status_box[0] = "IMPORTED"
                    except Exception as ex:
                        trace_status_box[0] = "TRACE_IMPORT_ERROR:" + str(ex)
                elif trace_status_box[0] == "SKIPPED_NO_TRACE":
                    trace_status_box[0] = "FOUND_NO_IMPORTLOAD:" + tname
            _walk_tree(ch, depth + 1, cur_path)

    _walk_tree(Model, 0, "Model")
    return {
        "slot_ok": True,
        "op": "import_external_trace",
        "trace_status": trace_status_box[0],
        "trace_candidates": trace_candidates_found,
        "trace_config_applied": trace_config_applied,
        "tree_dump": tree_dump,
    }
'''

ATOMIC_ASSIGN_BODY_MATERIALS_CODE = r'''
def _run_slot(cfg):
    mats = cfg.get("materials") or {}
    body_map = {}
    for src_key in ("layer_materials", "body_materials", "body_map"):
        sub_m = mats.get(src_key)
        if isinstance(sub_m, dict):
            for k, v in sub_m.items():
                body_map[str(k)] = str(v)

    active_bodies = _iter_active_solid_bodies()
    assigned_records = []
    verified_count = 0
    mismatches = []
    mapped_total = 0

    for (b_idx, body) in active_bodies:
        b_name = str(body.Name)
        b_short = b_name.replace("/", "\\").split("\\")[-1]
        expected = body_map.get(b_name)
        if expected is None:
            expected = body_map.get(b_short)
        if expected is None:
            expected = body_map.get(str(b_idx))
        if expected is not None:
            mapped_total += 1
            body.Material = str(expected)
            actual = str(getattr(body, "Material", "") or "").strip()
            if not actual:
                state = "UNREAD"
            elif actual == str(expected):
                verified_count += 1
                state = "MATCH"
            else:
                state = "MISMATCH"
                mismatches.append({"body": b_name, "expected": str(expected), "actual": actual})
            assigned_records.append({"body": b_name, "expected": str(expected), "actual": actual, "state": state})
        else:
            actual = str(getattr(body, "Material", "") or "").strip()
            assigned_records.append({"body": b_name, "expected": None, "actual": actual, "state": "UNMAPPED"})

    if mismatches or (mapped_total == 0 and len(body_map) > 0):
        mat_verdict = "MISMATCH"
    elif mapped_total > 0 and verified_count == mapped_total:
        mat_verdict = "VERIFIED"
    elif verified_count > 0 and verified_count < mapped_total:
        mat_verdict = "PARTIAL"
    else:
        mat_verdict = "UNVERIFIED"

    return {
        "slot_ok": True,
        "op": "assign_body_materials",
        "material_audit_verdict": mat_verdict,
        "material_records": assigned_records,
        "mismatches": mismatches,
    }
'''

ATOMIC_SET_THERMAL_CONDITION_CODE = r'''
def _run_slot(cfg):
    analysis = Model.Analyses[0]
    bnd = cfg.get("boundary_and_load") or {}
    mats = cfg.get("materials") or {}
    tref_c = float(bnd.get("tref_c", mats.get("tref_c", 175.0)))
    temp_c = float(bnd.get("temp_c", 30.0))
    analysis.EnvironmentTemperature = Quantity("%.10g [C]" % tref_c)

    all_sel, body_count = _all_solid_body_selection()
    val_q = Quantity("%.10g [C]" % temp_c)
    tcs = [ch for ch in list(analysis.Children) if "ThermalCondition" in str(ch.GetType().Name)]
    extras_deleted = 0
    if tcs:
        tc_main = tcs[0]
        tc_main.Name = "AI_ThermalCondition"
        tc_main.Location = all_sel
        tc_main.Magnitude.Output.DiscreteValues = [val_q]
        for extra in tcs[1:]:
            extra.Delete()
            extras_deleted += 1
        tc_action = "re-set"
    else:
        tc_main = analysis.AddThermalCondition()
        tc_main.Name = "AI_ThermalCondition"
        tc_main.Location = all_sel
        tc_main.Magnitude.Output.DiscreteValues = [val_q]
        tc_action = "added"

    return {
        "slot_ok": True,
        "op": "set_thermal_condition",
        "action": tc_action,
        "tref_c": tref_c,
        "temp_c": temp_c,
        "bodies": body_count,
        "extras_deleted": extras_deleted,
    }
'''

ATOMIC_SET_SOLVER_CORES_CODE = r'''
def _run_slot(cfg):
    cores = int((cfg.get("solver") or {}).get("cores", 4))
    applied_cores = None
    for sc in ExtAPI.Application.SolveConfigurations:
        sc.SolveProcessSettings.MaxNumberOfCores = cores
        applied_cores = cores
    return {
        "slot_ok": True,
        "op": "set_solver_cores",
        "requested_cores": cores,
        "applied_cores": applied_cores,
    }
'''

ATOMIC_ADD_RESULT_PROBES_CODE = r'''
def _run_slot(cfg):
    analysis = Model.Analyses[0]
    metro = cfg.get("metrology") or {}
    measure_surface = str(metro.get("measure_surface", "bottom")).strip().lower()
    ns_map = metro.get("surface_ns_map") or {"bottom": "NS_BottomSurface", "top": "NS_TopSurface"}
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
    probes = ["AI_DDZ_Surface", "AI_DDZ_All"]
    if add_eqv:
        eqv = analysis.Solution.AddEquivalentStress()
        eqv.Name = "AI_EqvStress_All"
        eqv.Location = all_sel
        probes.append("AI_EqvStress_All")

    return {
        "slot_ok": True,
        "op": "add_result_probes",
        "surface_scope_source": surf_source,
        "solid_bodies": body_count,
        "probes": probes,
    }
'''

ATOMIC_EXTRACT_SURFACE_NODES_META_CODE = r'''
def _run_slot(cfg):
    metro = cfg.get("metrology") or {}
    measure_surface = str(metro.get("measure_surface", "bottom")).strip().lower()
    ns_map = metro.get("surface_ns_map") or {"bottom": "NS_BottomSurface", "top": "NS_TopSurface"}
    surf_loc, surf_source = _find_surface_selection(measure_surface, ns_map)
    return {
        "slot_ok": True,
        "op": "extract_surface_nodes_meta",
        "measure_surface": measure_surface,
        "surface_scope_source": surf_source,
        "has_location": surf_loc is not None,
    }
'''

ATOMIC_EXPORT_CONTOUR_VIEWS_CODE = r'''
def _run_slot(cfg):
    views_dir = str(cfg.get("_views_dir") or "").strip()
    exported = {}
    if views_dir and hasattr(ExtAPI.Graphics, "ExportImage"):
        import os as _os
        if not _os.path.isdir(views_dir):
            _os.makedirs(views_dir)
        for vname in ("iso", "top", "bottom", "side"):
            out_p = _os.path.join(views_dir, "contour_" + vname + ".png")
            try:
                ExtAPI.Graphics.ExportImage(out_p, GraphicsImageExportFormat.PNG)
                exported[vname] = out_p
            except Exception:
                pass
    return {
        "slot_ok": True,
        "op": "export_contour_views",
        "png_views": exported,
    }
'''

ATOMIC_OP_REGISTRY = {
    "set_symmetry_bc": ATOMIC_SET_SYMMETRY_BC_CODE,
    "import_external_trace": ATOMIC_IMPORT_EXTERNAL_TRACE_CODE,
    "assign_body_materials": ATOMIC_ASSIGN_BODY_MATERIALS_CODE,
    "set_thermal_condition": ATOMIC_SET_THERMAL_CONDITION_CODE,
    "set_solver_cores": ATOMIC_SET_SOLVER_CORES_CODE,
    "add_result_probes": ATOMIC_ADD_RESULT_PROBES_CODE,
    "extract_surface_nodes_meta": ATOMIC_EXTRACT_SURFACE_NODES_META_CODE,
    "export_contour_views": ATOMIC_EXPORT_CONTOUR_VIEWS_CODE,
}
