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
    analysis.AnalysisSettings.NumberOfSteps = 1
    analysis.EnvironmentTemperature = Quantity("%.10g [C]" % tref_c)
    if weak_mode == "on":
        analysis.AnalysisSettings.WeakSprings = WeakSpringsType.On
    elif weak_mode == "off":
        analysis.AnalysisSettings.WeakSprings = WeakSpringsType.Off
    else:
        analysis.AnalysisSettings.WeakSprings = WeakSpringsType.ProgramControlled

    # 2. Idempotent 1/4 frictionless symmetry supports
    quarter_sym = bool(geom.get("quarter_symmetry", True))
    sym_applied = []
    for ch in list(analysis.Children):
        if str(ch.Name) in ("AI_Frictionless_SymX", "AI_Frictionless_SymY"):
            ch.Delete()

    if quarter_sym:
        for tag, ns_key, axis_idx in (("SymX", "sym_x_ns", 0), ("SymY", "sym_y_ns", 1)):
            ns_name = bnd.get(ns_key, "NS_" + tag)
            ns_obj = _find_named_selection(ns_name)
            loc = ns_obj
            if loc is None:
                # Auto-detect symmetry faces at min X=0 or min Y=0
                bodies = _iter_active_solid_bodies()
                f_ids = []
                coords = []
                for (_, b) in bodies:
                    for f in b.GetGeoBody().Faces:
                        cmin = None
                        cmax = None
                        # Ansys 2020 R2 GeoFaceWrapper has no .BoundingBox; prefer .Vertices, fallback .Centroid/.BoundingBox
                        if hasattr(f, "Vertices") and f.Vertices:
                            vals = []
                            for v in f.Vertices:
                                if axis_idx == 0:
                                    vals.append(float(v.X))
                                elif axis_idx == 1:
                                    vals.append(float(v.Y))
                                else:
                                    vals.append(float(v.Z))
                            if vals:
                                cmin = min(vals)
                                cmax = max(vals)
                        if cmin is None and hasattr(f, "BoundingBox"):
                            bb = f.BoundingBox
                            cmin = float(bb[axis_idx])
                            cmax = float(bb[axis_idx + 3])
                        if cmin is None and hasattr(f, "Centroid"):
                            cen = f.Centroid
                            cmin = float(cen[axis_idx])
                            cmax = cmin
                        if cmin is not None and cmax is not None:
                            coords.append((f.Id, cmin, cmax))
                if coords:
                    amin = min(c[1] for c in coords)
                    amax = max(c[2] for c in coords)
                    tol = max(1e-4 * abs(amax - amin), 1e-7)
                    f_ids = [c[0] for c in coords if abs(c[1] - amin) <= tol and abs(c[2] - amin) <= tol]
                if not f_ids:
                    raise RuntimeError("Missing Named Selection '%s' and auto-symmetry face detection empty." % ns_name)
                sel = ExtAPI.SelectionManager.CreateSelectionInfo(SelectionTypeEnum.GeometryEntities)
                sel.Ids = f_ids
                loc = sel
            fs = analysis.AddFrictionlessSupport()
            fs.Name = "AI_Frictionless_" + tag
            fs.Location = loc
            sym_applied.append(fs.Name)

    # 3. Optional Imported Trace triggering (scan both Model.Children and analysis.Children)
    trace_status = "SKIPPED_NO_TRACE"
    trace_candidates = list(Model.Children) + list(analysis.Children)
    for child in trace_candidates:
        tname = str(child.GetType().Name)
        cname = str(getattr(child, "Name", ""))
        if ("Imported" in tname) or ("Imported" in cname) or ("ExternalData" in tname):
            if hasattr(child, "ImportLoad"):
                try:
                    child.ImportLoad()
                    trace_status = "IMPORTED"
                except Exception as ex:
                    trace_status = "TRACE_IMPORT_ERROR:" + str(ex)
            elif trace_status == "SKIPPED_NO_TRACE":
                trace_status = "FOUND_NO_IMPORTLOAD:" + tname

    # 4. Body material assignment & strict 4-state readback audit
    body_map = mats.get("body_map") or {}
    active_bodies = _iter_active_solid_bodies()
    assigned_records = []
    verified_count = 0
    unread_count = 0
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
                unread_count += 1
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
        "symmetry_supports": sym_applied,
        "trace_status": trace_status,
        "material_audit_verdict": mat_verdict,
        "material_records": assigned_records,
        "thermal_condition": {
            "action": tc_action,
            "temp_c": temp_c,
            "bodies": body_count,
            "extras_deleted": extras_deleted,
            "active_count": len(remaining_tcs),
        },
    }
'''
