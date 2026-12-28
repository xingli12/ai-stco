# -*- coding: utf-8 -*-
"""
Slot 5: results
Extracts:
- Primary measurement surface UZ max/min/range (um) + full per-node point cloud (x_mm, y_mm, z_mm, uz_um)
- Diagnostic all-body UZ max/min/range (um) (and optional opposite surface comparison)
- Active ThermalCondition count & total Z reaction equilibrium sum (Review P1 #8 & P1 #10)
"""

MECH_RESULTS_CODE = r'''
def _run_slot(cfg):
    analysis = Model.Analyses[0]
    metro = cfg.get("metrology") or {}
    measure_surface = str(metro.get("measure_surface", "bottom")).strip().lower()
    ns_map = metro.get("surface_ns_map") or {"bottom": "NS_BottomSurface", "top": "NS_TopSurface"}
    quarter_sym = bool((cfg.get("geometry") or {}).get("quarter_symmetry", True))
    surface_nodes_path = cfg.get("_surface_nodes_path", "")

    ddz_surf = None
    ddz_all = None
    for ch in analysis.Solution.Children:
        nm = str(ch.Name)
        if nm == "AI_DDZ_Surface":
            ddz_surf = ch
        elif nm == "AI_DDZ_All":
            ddz_all = ch

    if ddz_surf is None:
        raise RuntimeError("AI_DDZ_Surface probe not found in Solution. Run solve slot first.")

    surf_max_um = _quantity_to_um(ddz_surf.Maximum)
    surf_min_um = _quantity_to_um(ddz_surf.Minimum)
    surf_range_um = surf_max_um - surf_min_um

    all_max_um = _quantity_to_um(ddz_all.Maximum) if ddz_all is not None else surf_max_um
    all_min_um = _quantity_to_um(ddz_all.Minimum) if ddz_all is not None else surf_min_um
    all_range_um = all_max_um - all_min_um

    # Extract per-node point cloud [(x_mm, y_mm, z_mm, uz_um)] on measurement surface
    surf_loc, surf_source = _find_surface_selection(measure_surface, ns_map)
    if hasattr(surf_loc, "Location"):
        geo_ids = list(surf_loc.Location.Ids)
    else:
        geo_ids = list(surf_loc.Ids)

    mesh_data = analysis.MeshData
    coord_to_mm = _length_unit_to_mm_factor(getattr(mesh_data, "Unit", "m"))

    node_id_set = set()
    for gid in geo_ids:
        try:
            reg = mesh_data.MeshRegionById(gid)
            for nid in reg.NodeIds:
                node_id_set.add(int(nid))
        except Exception:
            pass

    if not node_id_set:
        # Fallback: select exterior Z-plane nodes directly from mesh_data.Nodes
        all_nodes = list(mesh_data.Nodes)
        zs = [float(nd.Z) * coord_to_mm for nd in all_nodes]
        z_target = max(zs) if measure_surface == "top" else min(zs)
        z_tol = max(1e-3 * abs(max(zs) - min(zs)), 1e-4)
        for nd in all_nodes:
            if abs(float(nd.Z) * coord_to_mm - z_target) <= z_tol:
                node_id_set.add(int(nd.Id))

    sorted_nids = sorted(list(node_id_set))

    reader = analysis.GetResultsData()
    try:
        n_sets = int(reader.ListTimeFreq.Count)
    except Exception:
        n_sets = 1
    if n_sets >= 1:
        reader.CurrentResultSet = max(1, n_sets)

    u_res = reader.GetResult("U")
    u_res.SelectComponents(["Z"])
    u_unit_str = "m"
    try:
        u_unit_str = str(u_res.GetComponentInfo("Z").Unit)
    except Exception:
        pass
    u_to_um = _length_unit_to_um_factor(u_unit_str)

    point_cloud = []
    for nid in sorted_nids:
        nd = mesh_data.NodeById(nid)
        uz_raw = u_res.GetNodeValues(nid)
        uz_val_um = float(uz_raw[0]) * u_to_um
        point_cloud.append([
            round(float(nd.X) * coord_to_mm, 6),
            round(float(nd.Y) * coord_to_mm, 6),
            round(float(nd.Z) * coord_to_mm, 6),
            round(uz_val_um, 6),
        ])

    # Weak spring / Z-equilibrium reaction sum check (Review P1 #8)
    reaction_fz_n = 0.0
    try:
        import math as _math
        f_res = reader.GetResult("F")
        f_res.SelectComponents(["Z"])
        all_nids = [int(nd.Id) for nd in mesh_data.Nodes]
        fz_sum = 0.0
        for nid in all_nids:
            fv = f_res.GetNodeValues(nid)
            if fv and len(fv) > 0:
                val = float(fv[0])
                # Skip Ansys sentinel/unconstrained values (NaN, Inf, >1e20)
                if (not _math.isnan(val)) and (not _math.isinf(val)) and abs(val) < 1e20:
                    fz_sum += val
        reaction_fz_n = fz_sum
    except Exception:
        reaction_fz_n = 0.0

    try:
        reader.Dispose()
    except Exception:
        pass

    if surface_nodes_path:
        _write_slot_json(surface_nodes_path, {
            "measure_surface": measure_surface,
            "surface_scope_source": surf_source,
            "quarter_symmetry": quarter_sym,
            "node_count": len(point_cloud),
            "nodes": point_cloud,
        })

    tcs = [ch for ch in list(analysis.Children) if "ThermalCondition" in str(ch.GetType().Name)]

    return {
        "slot_ok": True,
        "slot": "results",
        "measure_surface": measure_surface,
        "surface_scope_source": surf_source,
        "surface_node_count": len(point_cloud),
        "uz_max_um": round(surf_max_um, 4),
        "uz_min_um": round(surf_min_um, 4),
        "uz_range_um": round(surf_range_um, 4),
        "diagnostic_all_bodies": {
            "dd_all_uz_max_um": round(all_max_um, 4),
            "dd_all_uz_min_um": round(all_min_um, 4),
            "dd_all_uz_range_um": round(all_range_um, 4),
        },
        "mesh_nodes": int(Model.Mesh.Nodes),
        "mesh_elements": int(Model.Mesh.Elements),
        "thermal_condition_count": len(tcs),
        "reaction_force_z_n": reaction_fz_n,
    }
'''
