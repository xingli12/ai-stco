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

def _iter_active_solid_bodies():
    out = []
    idx = 0
    for part in Model.Geometry.Children:
        for body in part.Children:
            is_sup = bool(getattr(body, "Suppressed", False))
            if is_sup:
                continue
            try:
                gb = body.GetGeoBody()
                btype = str(gb.BodyType)
                if "Solid" not in btype:
                    continue
            except Exception:
                pass
            out.append((idx, body))
            idx += 1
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

def _find_surface_selection(measure_surface, surface_ns_map):
    ns_name = (surface_ns_map or {}).get(measure_surface)
    ns_obj = _find_named_selection(ns_name)
    if ns_obj is not None:
        return ns_obj, "named_selection:" + str(ns_name)

    # Geometric exterior planar Z-extremum face fallback (never body centroid!)
    bodies = _iter_active_solid_bodies()
    face_records = []
    for (_, b) in bodies:
        gb = b.GetGeoBody()
        for f in gb.Faces:
            bb = f.BoundingBox
            # BoundingBox in GeoData: (minX, minY, minZ, maxX, maxY, maxZ) or Corner properties
            try:
                zmin, zmax = float(bb[2]), float(bb[5])
            except Exception:
                zmin = float(bb.MinCorner.Z)
                zmax = float(bb.MaxCorner.Z)
            face_records.append((f.Id, zmin, zmax))

    if not face_records:
        raise RuntimeError("No geometric faces available to resolve measure_surface=" + str(measure_surface))

    global_zmin = min(r[1] for r in face_records)
    global_zmax = max(r[2] for r in face_records)
    span_z = max(abs(global_zmax - global_zmin), 1e-9)
    tol = 1e-3 * span_z

    if str(measure_surface).lower() == "top":
        hit_ids = [r[0] for r in face_records if abs(r[1] - global_zmax) <= tol and abs(r[2] - global_zmax) <= tol]
    else:
        hit_ids = [r[0] for r in face_records if abs(r[1] - global_zmin) <= tol and abs(r[2] - global_zmin) <= tol]

    if not hit_ids:
        raise RuntimeError("Could not locate planar faces for measure_surface=" + str(measure_surface))

    sel = ExtAPI.SelectionManager.CreateSelectionInfo(SelectionTypeEnum.GeometryEntities)
    sel.Ids = hit_ids
    return sel, "auto_z_plane:" + str(measure_surface)
'''
