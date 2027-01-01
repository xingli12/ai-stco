# -*- coding: utf-8 -*-
"""
Slot 2: mesh
Suppresses non-solid helper bodies (if enabled), sets element size and quadratic/linear order,
generates mesh, and returns mesh node/element fingerprint.
"""

MECH_MESH_CODE = r'''
def _run_slot(cfg):
    mesh_cfg = cfg.get("mesh") or {}
    elem_size_mm = float(mesh_cfg.get("element_size_mm", 0.35))
    order_str = str(mesh_cfg.get("element_order", "Quadratic")).strip().lower()
    sup_non_solid = bool(mesh_cfg.get("suppress_non_solid", True))

    suppressed_names = []
    if sup_non_solid:
        for part in Model.Geometry.Children:
            for body in part.Children:
                try:
                    btype = str(body.GetGeoBody().BodyType)
                    if "Solid" not in btype and not bool(body.Suppressed):
                        body.Suppressed = True
                        suppressed_names.append(str(body.Name))
                except Exception:
                    pass

    # Always apply element size via a Body Sizing child object under Mesh (idempotent: AI_BodySizing)
    sizing_name = str(mesh_cfg.get("sizing_name") or "AI_BodySizing")
    sizing_behavior = str(mesh_cfg.get("sizing_behavior") or "Soft").strip().lower()
    active_solid_ids = []
    for part in Model.Geometry.Children:
        for body in part.Children:
            try:
                if bool(body.Suppressed):
                    continue
                gb = body.GetGeoBody()
                if "Solid" in str(gb.BodyType):
                    active_solid_ids.append(gb.Id)
            except Exception:
                pass

    sizing_obj = None
    for ch in Model.Mesh.Children:
        try:
            if str(ch.Name) == sizing_name:
                sizing_obj = ch
                break
        except Exception:
            pass
    if sizing_obj is None:
        sizing_obj = Model.Mesh.AddSizing()
        sizing_obj.Name = sizing_name

    if active_solid_ids:
        sel = ExtAPI.SelectionManager.CreateSelectionInfo(SelectionTypeEnum.GeometryEntities)
        sel.Ids = active_solid_ids
        sizing_obj.Location = sel
    sizing_obj.Type = SizingType.ElementSize
    sizing_obj.ElementSize = Quantity("%.10g [mm]" % elem_size_mm)
    try:
        sizing_obj.Behavior = SizingBehavior.Hard if sizing_behavior == "hard" else SizingBehavior.Soft
    except Exception:
        pass
    try:
        if order_str == "linear":
            Model.Mesh.ElementOrder = ElementOrder.Linear
        elif order_str == "quadratic":
            Model.Mesh.ElementOrder = ElementOrder.Quadratic
    except Exception:
        pass
    if mesh_cfg.get("resolution") is not None:
        try:
            Model.Mesh.Resolution = int(mesh_cfg["resolution"])
        except Exception:
            pass
    if mesh_cfg.get("transition"):
        try:
            t_val = str(mesh_cfg["transition"]).strip().lower()
            Model.Mesh.TransitionOption = TransitionOption.Fast if t_val == "fast" else TransitionOption.Slow
        except Exception:
            pass
    if mesh_cfg.get("span_angle_center"):
        try:
            sa = str(mesh_cfg["span_angle_center"]).strip().lower()
            if sa == "coarse":
                Model.Mesh.SpanAngleCenter = SpanAngleCenter.Coarse
            elif sa == "fine":
                Model.Mesh.SpanAngleCenter = SpanAngleCenter.Fine
            else:
                Model.Mesh.SpanAngleCenter = SpanAngleCenter.Medium
        except Exception:
            pass

    Model.Mesh.GenerateMesh()
    nodes = int(Model.Mesh.Nodes)
    elems = int(Model.Mesh.Elements)
    if nodes <= 0 or elems <= 0:
        raise RuntimeError("Mesh generation produced zero nodes/elements (nodes=%d, elements=%d)." % (nodes, elems))

    return {
        "slot_ok": True,
        "slot": "mesh",
        "element_size_mm": elem_size_mm,
        "sizing_object": sizing_name,
        "sizing_body_count": len(active_solid_ids),
        "sizing_mode": "mesh_sizing_child",
        "suppressed_non_solid": suppressed_names,
        "mesh_nodes": nodes,
        "mesh_elements": elems,
    }
'''
