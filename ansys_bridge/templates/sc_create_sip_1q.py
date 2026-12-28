# Python Script, API Version = V20
# -*- coding: utf-8 -*-
"""
Standalone & Bridge-Callable SpaceClaim 2020 R2 (API V20) Template:
Builds a 1/4-symmetry multilayer SIP package (aligned by default with public benchmark A-01:
11.0 x 11.5 x 0.68 mm full package -> 5.5 x 5.75 x 0.68 mm 1/4 quadrant, origin at package center).
When DIE_HALF_X_MM <= 0, degrades cleanly to a 2-layer bi-material plate (B-03 Timoshenko check).

Creates distinct material bodies in isolated components (preventing unwanted solid auto-fusion):
- Substrate : Z in [0, SUBSTRATE_THK_MM]
- Die       : Z in [SUBSTRATE_THK_MM, SUBSTRATE_THK_MM + DIE_THK_MM] (optional)
- EMC       : Overmolded single solid covering Die periphery and top cap up to TOTAL_THK_MM

Creates 4 standard Named Selections:
- NS_SymX          : All faces on symmetry plane X = 0
- NS_SymY          : All faces on symmetry plane Y = 0
- NS_BottomSurface : Exterior bottom faces at Z = 0
- NS_TopSurface    : Exterior top faces at Z = TOTAL_THK_MM
"""

HALF_PKG_X_MM = globals().get("HALF_PKG_X_MM", 5.5)
HALF_PKG_Y_MM = globals().get("HALF_PKG_Y_MM", 5.75)
SUBSTRATE_THK_MM = globals().get("SUBSTRATE_THK_MM", 0.14)
DIE_HALF_X_MM = globals().get("DIE_HALF_X_MM", 4.241)
DIE_HALF_Y_MM = globals().get("DIE_HALF_Y_MM", 4.247)
DIE_THK_MM = globals().get("DIE_THK_MM", 0.22)
TOTAL_THK_MM = globals().get("TOTAL_THK_MM", 0.68)
SHARE_TOPOLOGY = globals().get("SHARE_TOPOLOGY", True)
RESULT_JSON_PATH = globals().get("RESULT_JSON_PATH", "")


def _write_sc_json(path, payload):
    if not path:
        return
    import clr
    clr.AddReference("System.Web.Extensions")
    from System.Web.Script.Serialization import JavaScriptSerializer
    from System.IO import File
    from System.Text import UTF8Encoding
    File.WriteAllText(path, JavaScriptSerializer().Serialize(payload), UTF8Encoding(False))


def _build_sip_1q():
    ClearAll()

    root = GetRootPart()
    z0 = 0.0
    z1 = float(SUBSTRATE_THK_MM)
    has_die = (float(DIE_HALF_X_MM) > 1e-6) and (float(DIE_HALF_Y_MM) > 1e-6) and (float(DIE_THK_MM) > 1e-6)
    z2 = z1 + (float(DIE_THK_MM) if has_die else 0.0)
    z3 = float(TOTAL_THK_MM)
    hx = float(HALF_PKG_X_MM)
    hy = float(HALF_PKG_Y_MM)
    dx = min(float(DIE_HALF_X_MM), hx) if has_die else 0.0
    dy = min(float(DIE_HALF_Y_MM), hy) if has_die else 0.0

    def _move_root_bodies_to_new_component(body_name, comp_name):
        bodies = list(root.Bodies)
        if len(bodies) > 1:
            try:
                Combine.Merge(BodySelection.Create(bodies))
            except Exception:
                pass
            bodies = list(root.Bodies)
        if not bodies:
            raise RuntimeError("No body created in RootPart for " + body_name)
        bodies[0].SetName(body_name)
        res = ComponentHelper.MoveBodiesToComponent(BodySelection.Create(bodies[0]))
        try:
            res.CreatedComponents[0].SetName(comp_name)
        except Exception:
            try:
                root.Components[-1].SetName(comp_name)
            except Exception:
                pass

    # 1. Build EMC first in empty RootPart (touching sub-blocks merge into 1 manifold overmold body)
    if has_die:
        if hx - dx > 1e-6:
            BlockBody.Create(Point.Create(MM(dx), MM(0.0), MM(z1)), Point.Create(MM(hx), MM(hy), MM(z2)))
        if hy - dy > 1e-6:
            BlockBody.Create(Point.Create(MM(0.0), MM(dy), MM(z1)), Point.Create(MM(dx), MM(hy), MM(z2)))
        if z3 - z2 > 1e-6:
            BlockBody.Create(Point.Create(MM(0.0), MM(0.0), MM(z2)), Point.Create(MM(hx), MM(hy), MM(z3)))
    else:
        BlockBody.Create(Point.Create(MM(0.0), MM(0.0), MM(z1)), Point.Create(MM(hx), MM(hy), MM(z3)))

    _move_root_bodies_to_new_component("EMC", "Comp_EMC")

    # 2. Build Die in empty RootPart and isolate into Comp_Die
    if has_die:
        BlockBody.Create(Point.Create(MM(0.0), MM(0.0), MM(z1)), Point.Create(MM(dx), MM(dy), MM(z2)))
        _move_root_bodies_to_new_component("Die", "Comp_Die")

    # 3. Build Substrate in empty RootPart and isolate into Comp_Substrate
    BlockBody.Create(Point.Create(MM(0.0), MM(0.0), MM(z0)), Point.Create(MM(hx), MM(hy), MM(z1)))
    _move_root_bodies_to_new_component("Substrate", "Comp_Substrate")

    # Enable conformal mesh ShareTopology on root assembly if requested
    if SHARE_TOPOLOGY:
        try:
            root.ShareTopology = ShareTopology.Share
        except Exception:
            pass

    # Collect all bodies across components and tag 4 Named Selections
    all_bodies = []
    for b in root.Bodies:
        all_bodies.append(b)
    for comp in root.Components:
        for b in comp.Content.Bodies:
            all_bodies.append(b)

    sym_x_faces = []
    sym_y_faces = []
    bot_faces = []
    top_faces = []
    tol_m = 1e-6  # 1 um in meters
    z_top_m = z3 / 1000.0

    for b in all_bodies:
        for f in b.Faces:
            bb = f.Shape.GetBoundingBox(Matrix.Identity)
            if abs(bb.MinCorner.X) < tol_m and abs(bb.MaxCorner.X) < tol_m:
                sym_x_faces.append(f)
            if abs(bb.MinCorner.Y) < tol_m and abs(bb.MaxCorner.Y) < tol_m:
                sym_y_faces.append(f)
            if abs(bb.MinCorner.Z) < tol_m and abs(bb.MaxCorner.Z) < tol_m:
                bot_faces.append(f)
            if abs(bb.MinCorner.Z - z_top_m) < tol_m and abs(bb.MaxCorner.Z - z_top_m) < tol_m:
                top_faces.append(f)

    created_ns = []

    def _make_ns(faces, ns_name):
        if faces:
            r = NamedSelection.Create(FaceSelection.Create(faces), Selection.Empty())
            r.CreatedNamedSelection.SetName(ns_name)
            created_ns.append(ns_name)

    _make_ns(sym_x_faces, "NS_SymX")
    _make_ns(sym_y_faces, "NS_SymY")
    _make_ns(bot_faces, "NS_BottomSurface")
    _make_ns(top_faces, "NS_TopSurface")

    group_names = list(created_ns)
    try:
        if hasattr(root, "Groups"):
            group_names = [g.GetName() for g in root.Groups]
        elif hasattr(root, "NamedSelections"):
            group_names = [g.GetName() for g in root.NamedSelections]
    except Exception:
        pass

    return {
        "ok": True,
        "bodies": [b.GetName() for b in all_bodies],
        "named_selections": group_names,
        "dimensions_mm": [hx, hy, z3],
        "has_die": bool(has_die),
        "share_topology": bool(SHARE_TOPOLOGY),
        "face_counts": {
            "NS_SymX": len(sym_x_faces),
            "NS_SymY": len(sym_y_faces),
            "NS_BottomSurface": len(bot_faces),
            "NS_TopSurface": len(top_faces),
        },
    }


try:
    _res_payload = _build_sip_1q()
    _write_sc_json(RESULT_JSON_PATH, _res_payload)
except Exception as _ex:
    import traceback as _tb
    _write_sc_json(RESULT_JSON_PATH, {
        "ok": False,
        "error": str(_ex),
        "traceback": _tb.format_exc(),
    })

