# -*- coding: utf-8 -*-
"""
Common IronPython 2.7 helper snippet injected at the top of every Mechanical 2020 R2 slot bundle.
Provides zero-dependency JSON serialization, unit conversion to mm / um, and geometry selection helpers.
"""

MECH_COMMON_CODE = r'''
import os
import traceback
import clr
clr.AddReference("System.Web.Extensions")
from System.Web.Script.Serialization import JavaScriptSerializer
from System.IO import File
from System.Text import UTF8Encoding

_JSON_SER = JavaScriptSerializer()
_JSON_SER.MaxJsonLength = 67108864
_UTF8_NOBOM = UTF8Encoding(False)

def _write_slot_json(file_path, payload):
    parent = os.path.dirname(file_path)
    if parent and not os.path.exists(parent):
        os.makedirs(parent)
    File.WriteAllText(file_path, _JSON_SER.Serialize(payload), _UTF8_NOBOM)

def _length_unit_to_um_factor(unit_str):
    u = str(unit_str or "mm").strip().lower().replace("[", "").replace("]", "")
    if u in ("m", "meter", "meters"):
        return 1.0e6
    if u in ("mm", "millimeter", "millimeters"):
        return 1.0e3
    if u in ("um", "micrometer", "micrometers", "micron"):
        return 1.0
    if u in ("cm",):
        return 1.0e4
    if u in ("in", "inch", "inches"):
        return 25400.0
    return 1.0e3

def _length_unit_to_mm_factor(unit_str):
    return _length_unit_to_um_factor(unit_str) / 1000.0

def _quantity_to_um(q_obj):
    return float(q_obj.Value) * _length_unit_to_um_factor(getattr(q_obj, "Unit", "mm"))

def _iter_active_solid_bodies_with_diag():
    """
    Safely traverse Model.Geometry.Children (Ansys 2020 R2):
    - Model.Geometry.Children may contain Parts (with .Children), direct Bodies,
      non-solid Surfaces, or bare DataModelObject placeholders (no .Children, e.g. after External Data -> Model).
    - Returns (active_solids, skipped_non_solids) where active_solids is [(0-based solid_idx, body), ...].
    """
    out = []
    skipped = []
    idx = 0

    def _check_body(body):
        if bool(getattr(body, "Suppressed", False)):
            return False
        if not hasattr(body, "GetGeoBody"):
            skipped.append({"name": str(getattr(body, "Name", "")), "reason": "NO_GETGEOBODY"})
            return False
        try:
            gb = body.GetGeoBody()
            if gb is None:
                skipped.append({"name": str(getattr(body, "Name", "")), "reason": "NULL_GEOBODY"})
                return False
            btype = str(getattr(gb, "BodyType", ""))
            if "Solid" not in btype:
                skipped.append({"name": str(getattr(body, "Name", "")), "reason": "NON_SOLID:" + btype})
                return False
        except Exception as ex:
            skipped.append({"name": str(getattr(body, "Name", "")), "reason": "GEOBODY_ERR:" + str(ex)})
            return False
        return True

    def _visit(node, depth):
        if node is None or depth > 5:
            return
        kids = getattr(node, "Children", None)
        if kids is not None:
            try:
                kids_list = list(kids)
            except Exception:
                kids_list = []
            if kids_list:
                for ch in kids_list:
                    _visit(ch, depth + 1)
                return
        if _check_body(node):
            out.append((len(out), node))

    geo_kids = getattr(getattr(Model, "Geometry", None), "Children", None) or []
    for item in list(geo_kids):
        _visit(item, 0)
    return out, skipped

def _iter_active_solid_bodies():
    out, _skipped = _iter_active_solid_bodies_with_diag()
    return out

def _all_solid_body_selection():
    bodies = _iter_active_solid_bodies()
    ids = [b.GetGeoBody().Id for (_, b) in bodies]
    sel = ExtAPI.SelectionManager.CreateSelectionInfo(SelectionTypeEnum.GeometryEntities)
    sel.Ids = ids
    return sel, len(ids)

def _find_named_selection(ns_name):
    if not ns_name:
        return None
    objs = ExtAPI.DataModel.GetObjectsByName(str(ns_name))
    if objs and len(objs) > 0:
        return objs[0]
    return None

def _face_bounds_and_area(f):
    """
    Ansys 2020 R2 safe face geometry probe (GeoFaceWrapper lacks .BoundingBox).
    Tries Vertices -> Edges(Vertices) -> BoundingBox -> Centroid.
    Returns (xmin, ymin, zmin, xmax, ymax, zmax, area, tried_attrs) or (None, ..., tried_attrs).
    """
    tried = []
    xs, ys, zs = [], [], []
    # 1. Vertices
    tried.append("Vertices")
    try:
        verts = getattr(f, "Vertices", None)
        if verts:
            for v in verts:
                xs.append(float(v.X))
                ys.append(float(v.Y))
                zs.append(float(v.Z))
    except Exception:
        pass
    # 2. Edges -> Vertices
    if not xs:
        tried.append("Edges.Vertices")
        try:
            edges = getattr(f, "Edges", None)
            if edges:
                for ed in edges:
                    ev = getattr(ed, "Vertices", None) or []
                    for v in ev:
                        xs.append(float(v.X))
                        ys.append(float(v.Y))
                        zs.append(float(v.Z))
        except Exception:
            pass
    # 3. BoundingBox (newer releases)
    if not xs:
        tried.append("BoundingBox")
        try:
            bb = getattr(f, "BoundingBox", None)
            if bb is not None:
                try:
                    xs = [float(bb[0]), float(bb[3])]
                    ys = [float(bb[1]), float(bb[4])]
                    zs = [float(bb[2]), float(bb[5])]
                except Exception:
                    xs = [float(bb.MinCorner.X), float(bb.MaxCorner.X)]
                    ys = [float(bb.MinCorner.Y), float(bb.MaxCorner.Y)]
                    zs = [float(bb.MinCorner.Z), float(bb.MaxCorner.Z)]
        except Exception:
            pass
    # 4. Centroid
    if not xs:
        tried.append("Centroid")
        try:
            cen = getattr(f, "Centroid", None)
            if cen is not None:
                xs = [float(cen[0])]
                ys = [float(cen[1])]
                zs = [float(cen[2])]
        except Exception:
            pass

    if not xs:
        return None, None, None, None, None, None, 0.0, tried

    xmin, xmax = min(xs), max(xs)
    ymin, ymax = min(ys), max(ys)
    zmin, zmax = min(zs), max(zs)
    area = 0.0
    try:
        area = float(getattr(f, "Area", 0.0) or 0.0)
    except Exception:
        area = 0.0
    if area <= 0.0:
        area = abs(xmax - xmin) * abs(ymax - ymin)
    return xmin, ymin, zmin, xmax, ymax, zmax, area, tried

def _find_surface_selection(measure_surface, surface_ns_map, single_largest=True):
    ns_name = (surface_ns_map or {}).get(measure_surface)
    ns_obj = _find_named_selection(ns_name)
    if ns_obj is not None:
        return ns_obj, "named_selection:" + str(ns_name)

    # Geometric exterior planar Z-extremum face fallback (never body centroid!)
    bodies = _iter_active_solid_bodies()
    face_records = []
    last_tried = []
    for (_, b) in bodies:
        gb = b.GetGeoBody()
        for f in gb.Faces:
            xmin, ymin, zmin, xmax, ymax, zmax, area, tried = _face_bounds_and_area(f)
            last_tried = tried
            if zmin is not None:
                face_records.append((f.Id, xmin, ymin, zmin, xmax, ymax, zmax, area))

    if not face_records:
        raise RuntimeError(
            "No geometric faces available to resolve measure_surface=%s (tried=%s)" % (str(measure_surface), str(last_tried))
        )

    global_zmin = min(r[3] for r in face_records)
    global_zmax = max(r[6] for r in face_records)
    span_z = max(abs(global_zmax - global_zmin), 1e-9)
    tol = 1e-3 * span_z

    if str(measure_surface).lower() == "top":
        coplanar = [r for r in face_records if abs(r[3] - global_zmax) <= tol and abs(r[6] - global_zmax) <= tol]
    else:
        coplanar = [r for r in face_records if abs(r[3] - global_zmin) <= tol and abs(r[6] - global_zmin) <= tol]

    if not coplanar:
        raise RuntimeError("Could not locate planar faces for measure_surface=" + str(measure_surface))

    if single_largest and len(coplanar) > 1:
        # Select single largest-area coplanar face (inner window, excluding small outer rim)
        best = max(coplanar, key=lambda r: r[7])
        hit_ids = [best[0]]
        src_tag = "auto_z_largest_face:%s:id=%s:area=%.6g:excluded=%d" % (
            str(measure_surface), str(best[0]), best[7], len(coplanar) - 1
        )
    else:
        hit_ids = [r[0] for r in coplanar]
        src_tag = "auto_z_plane:" + str(measure_surface)

    sel = ExtAPI.SelectionManager.CreateSelectionInfo(SelectionTypeEnum.GeometryEntities)
    sel.Ids = hit_ids
    return sel, src_tag
'''
