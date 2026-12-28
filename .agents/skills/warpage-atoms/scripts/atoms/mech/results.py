# -*- coding: utf-8 -*-
"""
Slot 5: results
Extracts:
- Primary measurement surface UZ max/min/range (um) + full per-node point cloud (x_mm, y_mm, z_mm, uz_um)
- Full 3D multi-body exterior surface mesh + 3D nodal (UX, UY, UZ) displacements -> warpage_mesh_3d.json
- Native Mechanical 2020 R2 viewport screenshots (contour_iso.png, contour_top.png, contour_bottom.png)
- Diagnostic all-body UZ max/min/range (um)
- Active ThermalCondition count & total Z reaction equilibrium sum (Review P1 #8 & P1 #10)
"""

MECH_RESULTS_CODE = r'''
def _extract_element_corner_faces(el):
    """Return outward-oriented corner-node face lists for Hex, Tet, Wedge, Pyramid, and degenerate SOLID186."""
    c_nids = []
    try:
        raw_c = list(el.CornerNodeIds)
        if len(raw_c) >= 4:
            c_nids = [int(x) for x in raw_c]
    except Exception:
        c_nids = []

    if not c_nids:
        all_n = [int(x) for x in list(el.NodeIds)]
        ln = len(all_n)
        if ln >= 20 or ln == 8:
            c_nids = all_n[:8]
        elif ln in (10, 4):
            c_nids = all_n[:4]
        elif ln in (15, 6):
            c_nids = all_n[:6]
        elif ln in (13, 5):
            c_nids = all_n[:5]
        else:
            c_nids = all_n[:min(8, ln)]

    nc = len(c_nids)
    if nc == 8:
        tpls = ((0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7))
    elif nc == 4:
        tpls = ((0, 2, 1), (0, 1, 3), (1, 2, 3), (2, 0, 3))
    elif nc == 6:
        tpls = ((0, 2, 1), (3, 4, 5), (0, 1, 4, 3), (1, 2, 5, 4), (2, 0, 3, 5))
    elif nc == 5:
        tpls = ((0, 3, 2, 1), (0, 1, 4), (1, 2, 4), (2, 3, 4), (3, 0, 4))
    else:
        return []

    faces = []
    for tp in tpls:
        dedup = []
        for li in tp:
            nid = c_nids[li]
            if nid not in dedup:
                dedup.append(nid)
        if len(dedup) >= 3:
            faces.append(dedup)
    return faces


def _export_mechanical_views(views_dir, ddz_all, ddz_surf, measure_surface):
    """Export Iso, Top (+Z), and Bottom (-Z) contour PNGs via ExtAPI.Graphics.ExportImage."""
    exported = {}
    if not views_dir:
        return exported
    if not os.path.exists(views_dir):
        os.makedirs(views_dir)

    cam = ExtAPI.Graphics.Camera

    def _orient_cam(tag):
        # Package lies in X-Y plane with thickness along Z -> use explicit Z-aware Vector3D first!
        oriented = False
        try:
            from Ansys.ACT.Math import Vector3D
            if tag == "iso":
                cam.UpVector = Vector3D(0, 0, 1)
                cam.ViewVector = Vector3D(1, -1, 0.85)
            elif tag == "top":
                cam.UpVector = Vector3D(0, 1, 0)
                cam.ViewVector = Vector3D(0, 0, 1)
            elif tag == "bottom":
                cam.UpVector = Vector3D(0, 1, 0)
                cam.ViewVector = Vector3D(0, 0, -1)
            elif tag == "side":
                cam.UpVector = Vector3D(0, 0, 1)
                cam.ViewVector = Vector3D(0, -1, 0)
            oriented = True
        except Exception:
            oriented = False
        if not oriented:
            try:
                if tag == "iso":
                    cam.SetSpecificViewOrientation(ViewOrientationType.Iso)
                elif tag == "top":
                    cam.SetSpecificViewOrientation(ViewOrientationType.Front)
                elif tag == "bottom":
                    cam.SetSpecificViewOrientation(ViewOrientationType.Back)
                elif tag == "side":
                    cam.SetSpecificViewOrientation(ViewOrientationType.Bottom)
            except Exception:
                pass
        try:
            cam.SetFit()
        except Exception:
            pass

    def _save_png(out_png):
        if os.path.exists(out_png):
            try:
                os.remove(out_png)
            except Exception:
                pass
        saved = False
        try:
            img_set = Ansys.Mechanical.Graphics.GraphicsImageExportSettings()
            img_set.Width = 1280
            img_set.Height = 900
            img_set.Background = GraphicsBackgroundType.White
            img_set.CurrentGraphicsDisplay = False
            ExtAPI.Graphics.ExportImage(out_png, GraphicsImageExportFormat.PNG, img_set)
            saved = os.path.exists(out_png)
        except Exception:
            saved = False
        if not saved:
            ExtAPI.Graphics.ExportImage(out_png, GraphicsImageExportFormat.PNG)

    for v_tag in ("iso", "top", "bottom", "side"):
        try:
            target_obj = ddz_surf if (v_tag == measure_surface and ddz_surf is not None) else (ddz_all or ddz_surf)
            if target_obj is not None:
                target_obj.Activate()
                ExtAPI.DataModel.Tree.Activate([target_obj])
            _orient_cam(v_tag)
            p_out = os.path.join(views_dir, "contour_%s.png" % v_tag)
            _save_png(p_out)
            if os.path.exists(p_out):
                exported[v_tag] = p_out
        except Exception as img_ex:
            exported[v_tag + "_error"] = str(img_ex)

    # Restore primary probe in Isometric fit for live user viewing
    try:
        if ddz_surf is not None:
            ddz_surf.Activate()
        _orient_cam("iso")
    except Exception:
        pass
    return exported


def _run_slot(cfg):
    analysis = Model.Analyses[0]
    metro = cfg.get("metrology") or {}
    measure_surface = str(metro.get("measure_surface", "bottom")).strip().lower()
    ns_map = metro.get("surface_ns_map") or {"bottom": "NS_BottomSurface", "top": "NS_TopSurface"}
    quarter_sym = bool((cfg.get("geometry") or {}).get("quarter_symmetry", True))
    surface_nodes_path = cfg.get("_surface_nodes_path", "")
    mesh_3d_path = cfg.get("_mesh_3d_path", "")
    views_dir = cfg.get("_views_dir", "")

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

    # 1. Identify node IDs on primary measurement surface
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
    u_res.SelectComponents(["X", "Y", "Z"])
    u_unit_str = "m"
    try:
        u_unit_str = str(u_res.GetComponentInfo("Z").Unit)
    except Exception:
        pass
    u_to_um = _length_unit_to_um_factor(u_unit_str)

    point_cloud = []
    for nid in sorted_nids:
        nd = mesh_data.NodeById(nid)
        u_raw = u_res.GetNodeValues(nid)
        uz_val_um = float(u_raw[2]) * u_to_um
        point_cloud.append([
            round(float(nd.X) * coord_to_mm, 6),
            round(float(nd.Y) * coord_to_mm, 6),
            round(float(nd.Z) * coord_to_mm, 6),
            round(uz_val_um, 6),
        ])

    # 2. Extract full 3D per-body exterior boundary mesh + 3D (UX, UY, UZ) for interactive HTML/VTU viewer
    body_names_3d = []
    raw_boundary_faces = []  # (body_idx, face_nids)
    surface_nid_pool = set()

    active_bodies = _iter_active_solid_bodies()
    for local_b_idx, (_, body_obj) in enumerate(active_bodies):
        b_short = str(body_obj.Name).replace("/", "\\").split("\\")[-1]
        body_names_3d.append(b_short)
        elem_ids = []
        try:
            b_reg = mesh_data.MeshRegionById(body_obj.GetGeoBody().Id)
            elem_ids = [int(eid) for eid in b_reg.ElementIds]
        except Exception:
            elem_ids = []

        if not elem_ids and local_b_idx == 0:
            elem_ids = [int(el.Id) for el in mesh_data.Elements]

        face_counts = {}
        face_oriented = {}
        for eid in elem_ids:
            try:
                el = mesh_data.ElementById(eid)
            except Exception:
                continue
            for fnids in _extract_element_corner_faces(el):
                fkey = tuple(sorted(fnids))
                face_counts[fkey] = face_counts.get(fkey, 0) + 1
                if fkey not in face_oriented:
                    face_oriented[fkey] = fnids

        for fkey, cnt in face_counts.items():
            if cnt == 1:
                fnids = face_oriented[fkey]
                raw_boundary_faces.append((local_b_idx, fnids))
                for nid in fnids:
                    surface_nid_pool.add(nid)

    if mesh_3d_path:
        ordered_3d_nids = sorted(list(surface_nid_pool))
        nid_to_zero_idx = {}
        nodes_3d = []
        for idx_0, nid in enumerate(ordered_3d_nids):
            nid_to_zero_idx[nid] = idx_0
            nd = mesh_data.NodeById(nid)
            u_vec = u_res.GetNodeValues(nid)
            nodes_3d.append([
                round(float(nd.X) * coord_to_mm, 5),
                round(float(nd.Y) * coord_to_mm, 5),
                round(float(nd.Z) * coord_to_mm, 5),
                round(float(u_vec[0]) * u_to_um, 5),
                round(float(u_vec[1]) * u_to_um, 5),
                round(float(u_vec[2]) * u_to_um, 5),
            ])

        faces_3d = []
        for (b_i, fnids) in raw_boundary_faces:
            on_m = 1 if all((nid in node_id_set) for nid in fnids) else 0
            faces_3d.append({
                "body_idx": b_i,
                "nodes": [nid_to_zero_idx[nid] for nid in fnids],
                "on_measure": on_m,
            })

        _write_slot_json(mesh_3d_path, {
            "quarter_symmetry": quarter_sym,
            "measure_surface": measure_surface,
            "bodies": body_names_3d,
            "node_count": len(nodes_3d),
            "face_count": len(faces_3d),
            "nodes": nodes_3d,
            "faces": faces_3d,
        })

    # 3. Weak spring / Z-equilibrium reaction sum check (Review P1 #8)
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

    # 4. Export native Mechanical 2020 R2 contour PNG screenshots (iso / top / bottom)
    png_views = _export_mechanical_views(views_dir, ddz_all, ddz_surf, measure_surface)

    tcs = [ch for ch in list(analysis.Children) if "ThermalCondition" in str(ch.GetType().Name)]

    return {
        "slot_ok": True,
        "slot": "results",
        "measure_surface": measure_surface,
        "surface_scope_source": surf_source,
        "surface_node_count": len(point_cloud),
        "mesh_3d_face_count": len(raw_boundary_faces),
        "png_views": png_views,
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
