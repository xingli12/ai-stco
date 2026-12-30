# -*- coding: utf-8 -*-
"""
Slot 1: import_trace
Configures analysis steps, environment reference temperature (Tref), weak springs,
1/4 frictionless symmetry supports, optional External Data trace import, body material
assignment with strict 4-state readback audit, and idempotent single ThermalCondition
(Review P1 #10: never silently swallows extra ThermalCondition delete errors).
"""

MECH_IMPORT_TRACE_CODE = r'''
def _run_slot(cfg):
    analysis = Model.Analyses[0]
    bnd = cfg.get("boundary_and_load") or {}
    mats = cfg.get("materials") or {}
    geom = cfg.get("geometry") or {}

    tref_c = float(bnd.get("tref_c", mats.get("tref_c", 175.0)))
    temp_c = float(bnd.get("temp_c", 30.0))
    weak_mode = str(bnd.get("weak_springs", "On")).strip().lower()

    # 1. Analysis steps, Environment Temperature (Tref), and Weak Springs
    num_steps = int(bnd.get("number_of_steps", 1))
    analysis.AnalysisSettings.NumberOfSteps = max(1, num_steps)
    analysis.EnvironmentTemperature = Quantity("%.10g [C]" % tref_c)
    if weak_mode == "on":
        analysis.AnalysisSettings.WeakSprings = WeakSpringsType.On
    elif weak_mode == "off":
        analysis.AnalysisSettings.WeakSprings = WeakSpringsType.Off
    else:
        analysis.AnalysisSettings.WeakSprings = WeakSpringsType.ProgramControlled

    # 2. Idempotent 1/4 symmetry supports (default Symmetric via AddSymmetry, fallback Frictionless with receipt)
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
                # Auto-detect symmetry faces at min X or min Y using 2020 R2 safe _face_bounds_and_area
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

    # 3. Recursive Imported Trace scan + trace modeling parameter consumption (P0-3 / P1-9)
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
    trace_status = "SKIPPED_NO_TRACE"
    trace_candidates_found = []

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

    tree_dump = []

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
            # #18: avoid false positives on unrelated objects containing "Trace" in name/type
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

    trace_status_box = [trace_status]
    _walk_tree(Model, 0, "Model")
    trace_status = trace_status_box[0]

    # 4. Body material assignment (supports body_map + body_materials + layer_materials for 19-body packages)
    body_map = {}
    for src_key in ("layer_materials", "body_materials", "body_map"):
        sub_m = mats.get(src_key)
        if isinstance(sub_m, dict):
            for k, v in sub_m.items():
                body_map[str(k)] = str(v)
    active_bodies, skipped_non_solids = _iter_active_solid_bodies_with_diag()
    assigned_records = []
    verified_count = 0
    unread_count = 0
    mismatches = []
    mapped_total = 0
    numeric_map_keys = [k for k in body_map.keys() if str(k).isdigit()]
    index_warnings = []
    if numeric_map_keys and skipped_non_solids:
        index_warnings.append(
            "NUMERIC_BODY_MAP_WITH_NON_SOLID_BODIES: body_map uses 0-based active-solid-only indices "
            "(excluding %d non-solid/Surface objects); verify indices or use exact body names." % len(skipped_non_solids)
        )
    if numeric_map_keys and len(numeric_map_keys) != len(active_bodies):
        index_warnings.append(
            "NUMERIC_BODY_MAP_COUNT_DIFF: %d numeric keys vs %d active solid bodies."
            % (len(numeric_map_keys), len(active_bodies))
        )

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
                unread_count += 1
                state = "UNREAD"
            elif actual == str(expected):
                verified_count += 1
                state = "MATCH"
            else:
                state = "MISMATCH"
                mismatches.append({"body_index": b_idx, "body": b_name, "expected": str(expected), "actual": actual})
            assigned_records.append({"body_index": b_idx, "body": b_name, "expected": str(expected), "actual": actual, "state": state})
        else:
            actual = str(getattr(body, "Material", "") or "").strip()
            assigned_records.append({"body_index": b_idx, "body": b_name, "expected": None, "actual": actual, "state": "UNMAPPED"})

    if mismatches or (mapped_total == 0 and len(body_map) > 0):
        mat_verdict = "MISMATCH"
    elif mapped_total > 0 and verified_count == mapped_total:
        mat_verdict = "VERIFIED"
    elif verified_count > 0 and verified_count < mapped_total:
        mat_verdict = "PARTIAL"
    else:
        mat_verdict = "UNVERIFIED"

    # 5. Idempotent single ThermalCondition (Review P1 #10: fail-closed on extra delete errors)
    all_sel, body_count = _all_solid_body_selection()
    val_q = Quantity("%.10g [C]" % temp_c)
    tcs = [ch for ch in list(analysis.Children) if "ThermalCondition" in str(ch.GetType().Name)]
    extras_deleted = 0
    extras_delete_failed = []
    if tcs:
        tc_main = tcs[0]
        tc_main.Name = "AI_ThermalCondition"
        tc_main.Location = all_sel
        tc_main.Magnitude.Output.DiscreteValues = [val_q]
        for extra in tcs[1:]:
            try:
                extra_name = str(extra.Name)
                extra.Delete()
                extras_deleted += 1
            except Exception as del_err:
                extras_delete_failed.append({"name": str(getattr(extra, "Name", "unknown")), "error": str(del_err)})
        if extras_delete_failed:
            raise RuntimeError("extras_delete_failed: could not remove redundant ThermalConditions: " + str(extras_delete_failed))
        tc_action = "re-set"
    else:
        tc_main = analysis.AddThermalCondition()
        tc_main.Name = "AI_ThermalCondition"
        tc_main.Location = all_sel
        tc_main.Magnitude.Output.DiscreteValues = [val_q]
        tc_action = "added"

    remaining_tcs = [ch for ch in list(analysis.Children) if "ThermalCondition" in str(ch.GetType().Name)]
    if len(remaining_tcs) != 1:
        raise RuntimeError("Expected exactly 1 ThermalCondition after setup, found %d" % len(remaining_tcs))

    return {
        "slot_ok": True,
        "slot": "import_trace",
        "tref_c": tref_c,
        "temp_c": temp_c,
        "symmetry_type_requested": sym_type_req,
        "symmetry_supports": sym_applied,
        "symmetry_fallback_reasons": sym_fallback_reasons,
        "trace_status": trace_status,
        "trace_candidates": trace_candidates_found,
        "trace_config_applied": trace_config_applied,
        "tree_dump": tree_dump,
        "material_audit_verdict": mat_verdict,
        "material_records": assigned_records,
        "active_solid_count": len(active_bodies),
        "skipped_non_solid_bodies": skipped_non_solids,
        "body_map_index_warnings": index_warnings,
        "thermal_condition": {
            "action": tc_action,
            "temp_c": temp_c,
            "bodies": body_count,
            "extras_deleted": extras_deleted,
            "active_count": len(remaining_tcs),
        },
    }
'''
