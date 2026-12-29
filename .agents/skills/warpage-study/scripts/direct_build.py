#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Multi-System Chain-Shared Engineering Data Project Builder (direct_build.py).
Automates:
1. Creating deduplicated External Data systems for unique .anf trace files
2. Creating one Static Structural system per leg and transferring External Data -> Setup/Model
3. Linking Engineering Data strictly in a 1-to-1 CHAIN (SYS[i] shares from SYS[i-1], NOT star)
4. Upserting materials ONCE at the chain head (shared visibly across all downstream legs)
5. Saving .wbpj and asserting exact 1-to-1 chain topology via .wbpj XML <DataSharedFrom> parsing
   (fails closed with FAIL_CHAIN_TOPOLOGY on any star, broken, or missing link).
"""

from __future__ import annotations

import argparse
import ast
import datetime as dt
import json
import os
import re
import sys
import xml.etree.ElementTree as ET
from typing import Any, Dict, List, Optional, Sequence, Tuple

SCRIPTS_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, SCRIPTS_DIR)

import contract as C


def _strip_ns(tag: str) -> str:
    return tag.split("}", 1)[-1] if "}" in tag else tag


_WB_REF_RE = re.compile(r"\$\$([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})")


def _parse_wb_member_dict(raw: str) -> Dict[str, Any]:
    """
    Parse Workbench 2020 R2 <member-data> Python-dict literal where object references
    appear as bare $$<uuid> tokens.
    """
    sanitized = _WB_REF_RE.sub(r'"$$\1"', raw.strip())
    data = ast.literal_eval(sanitized)
    return data if isinstance(data, dict) else {}


def _parse_wb2020r2_ed_links(root: ET.Element) -> Dict[str, str]:
    """
    Parse real Ansys Workbench 2020 R2 .wbpj XML (<Storage>/<Project>/<ReferenceCache>
    + <Container Name="Schematic">/<Object Name="/Schematic/Component:...">).
    Returns {downstream_sys_name: upstream_source_sys_name} for shared Engineering Data.
    """
    uuid_to_path: Dict[str, str] = {}
    for elem in root.iter():
        if _strip_ns(elem.tag) == "ReferenceList" and elem.text and "{" in elem.text:
            try:
                parsed = json.loads(elem.text)
            except Exception:
                continue
            if isinstance(parsed, dict):
                for uid, path in parsed.items():
                    if isinstance(uid, str) and isinstance(path, str):
                        uuid_to_path[uid.lower()] = path

    if not uuid_to_path:
        return {}

    def _resolve_sys_name(ref_str: Any) -> str:
        if not isinstance(ref_str, str) or not ref_str.startswith("$$"):
            return ""
        path = uuid_to_path.get(ref_str[2:].lower(), "")
        prefix = "/Schematic/System:"
        return path[len(prefix):] if path.startswith(prefix) else ""

    def _resolve_comp_path(ref_str: Any) -> str:
        if not isinstance(ref_str, str) or not ref_str.startswith("$$"):
            return ""
        return uuid_to_path.get(ref_str[2:].lower(), "")

    # Collect Engineering Data components: comp_obj_path -> {sys_name, shared_from_comp_path}
    ed_comps: Dict[str, Dict[str, str]] = {}
    for elem in root.iter():
        if _strip_ns(elem.tag) != "Object":
            continue
        obj_path = elem.attrib.get("Name") or elem.attrib.get("name") or ""
        if not obj_path.startswith("/Schematic/Component:"):
            continue
        member_text = ""
        for ch in elem:
            if _strip_ns(ch.tag) == "member-data" and ch.text:
                member_text = ch.text
                break
        if not member_text:
            continue
        try:
            meta = _parse_wb_member_dict(member_text)
        except Exception:
            continue
        is_ed = (
            meta.get("DisplayText") == "Engineering Data"
            or meta.get("DataContainer") == "Engineering Data"
            or meta.get("ImageName") == "EngDataComponent16x16"
        )
        if not is_ed:
            continue
        sys_name = _resolve_sys_name(meta.get("InSystem"))
        src_comp_path = _resolve_comp_path(meta.get("DataSharedFrom"))
        if sys_name:
            ed_comps[obj_path] = {
                "sys_name": sys_name,
                "src_comp_path": src_comp_path,
                "data_sharing": str(meta.get("DataSharing") or ""),
            }

    links: Dict[str, str] = {}
    for info in ed_comps.values():
        src_path = info["src_comp_path"]
        if src_path and src_path in ed_comps:
            links[info["sys_name"]] = ed_comps[src_path]["sys_name"]
    return links


def parse_ed_share_links_from_wbpj_xml(xml_text: str) -> Dict[str, str]:
    """
    Parse .wbpj XML and return mapping {downstream_sys_name: upstream_source_sys_name}
    for every Engineering Data share link. Supports both:
    - Real Ansys Workbench 2020 R2 <Storage>/<Containers>/<Container Name="Schematic"> XML
    - Simplified <WorkbenchProject>/<System>/<Component>/<DataSharedFrom> test XML.
    """
    root = ET.fromstring(xml_text)

    # First try real Workbench 2020 R2 XML format
    if _strip_ns(root.tag) == "Storage" or any(
        _strip_ns(e.tag) == "Object" and (e.attrib.get("Name") or "").startswith("/Schematic/Component:")
        for e in root.iter()
    ):
        return _parse_wb2020r2_ed_links(root)

    links: Dict[str, str] = {}
    for elem in root.iter():
        if _strip_ns(elem.tag) != "System":
            continue
        sys_name = elem.attrib.get("name") or elem.attrib.get("Name") or ""
        if not sys_name:
            continue
        for comp in elem.iter():
            if _strip_ns(comp.tag) != "Component":
                continue
            comp_name = comp.attrib.get("name") or comp.attrib.get("Name") or ""
            if comp_name != "Engineering Data":
                continue
            for child in comp.iter():
                if _strip_ns(child.tag) == "DataSharedFrom":
                    src_sys = child.attrib.get("System") or child.attrib.get("system") or ""
                    if src_sys:
                        links[sys_name] = src_sys
    return links


def verify_chain_topology_xml(xml_text: str, ordered_system_names: Sequence[str]) -> Tuple[bool, List[str]]:
    """
    Machine assertion: verify ordered_system_names form an EXACT 1-to-1 chain:
    - ordered_system_names[0] is the chain head (no DataSharedFrom on Engineering Data)
    - ordered_system_names[i] shares Engineering Data strictly from ordered_system_names[i - 1]
    Rejects star topologies (e.g., both SYS 4 and SYS 5 sharing from SYS 3) and broken links.
    """
    errors: List[str] = []
    if len(ordered_system_names) < 2:
        return True, []

    try:
        links = parse_ed_share_links_from_wbpj_xml(xml_text)
    except ET.ParseError as ex:
        return False, [f"FAIL_CHAIN_TOPOLOGY: invalid wbpj XML ({ex})"]

    head = ordered_system_names[0]
    if head in links:
        errors.append(f"FAIL_CHAIN_TOPOLOGY: chain head '{head}' unexpectedly shares from '{links[head]}'.")

    for idx in range(1, len(ordered_system_names)):
        dst = ordered_system_names[idx]
        expected_src = ordered_system_names[idx - 1]
        actual_src = links.get(dst)
        if actual_src != expected_src:
            errors.append(
                f"FAIL_CHAIN_TOPOLOGY: '{dst}' expected DataSharedFrom='{expected_src}', got '{actual_src}'."
            )

    return (len(errors) == 0), errors


def assert_chain_topology_file(wbpj_path: str, ordered_system_names: Sequence[str]) -> Tuple[bool, List[str]]:
    if not os.path.isfile(wbpj_path):
        return False, [f"FAIL_CHAIN_TOPOLOGY: wbpj file missing: {wbpj_path}"]
    with open(wbpj_path, "r", encoding="utf-8", errors="replace") as f:
        xml_text = f.read()
    return verify_chain_topology_xml(xml_text, ordered_system_names)


def build_multi_direct_project(
    legs: Sequence[Dict[str, Any]],
    out_wbpj: str,
    bridge: Any,
    materials: Optional[Sequence[Dict[str, Any]]] = None,
    transfer_component: str = "Setup",
) -> Dict[str, Any]:
    """
    Build a multi-system shared Engineering Data project via Workbench Bridge:
    1. Create unique External Data systems first (deduplicated by anf_path)
    2. Create one Static Structural system per leg and link its External Data
    3. Link all leg systems' Engineering Data in a strict 1-to-1 chain
    4. Upsert materials once at chain head
    5. Save .wbpj and run XML chain topology assertion -> write build_report.json
    """
    if not legs:
        raise ValueError("build_multi_direct_project requires at least 1 leg.")

    # Step 1: Deduplicated External Data systems
    anf_to_ed_sys: Dict[str, str] = {}
    ed_records: List[Dict[str, str]] = []
    for lg in legs:
        anf_raw = str(lg.get("anf_path") or "").strip()
        if not anf_raw:
            continue
        anf_key = os.path.normcase(os.path.abspath(anf_raw))
        if anf_key not in anf_to_ed_sys:
            disp = f"ED_{os.path.splitext(os.path.basename(anf_raw))[0]}"
            ed_res = bridge.create_external_data(disp, anf_raw)
            ed_sys_name = str(ed_res["system_name"])
            anf_to_ed_sys[anf_key] = ed_sys_name
            ed_records.append({"system_name": ed_sys_name, "anf_path": anf_raw, "display_text": disp})

    # Step 2: Static Structural systems per leg + External Data transfer links
    system_map: Dict[str, str] = {}
    ordered_ss: List[str] = []
    ed_links: List[Dict[str, str]] = []
    for lg in legs:
        leg_name = str(lg["leg"])
        ss_res = bridge.create_static_structural(display_name=leg_name)
        ss_name = str(ss_res["system_name"])
        system_map[leg_name] = ss_name
        ordered_ss.append(ss_name)

        anf_raw = str(lg.get("anf_path") or "").strip()
        if anf_raw:
            anf_key = os.path.normcase(os.path.abspath(anf_raw))
            ed_src = anf_to_ed_sys[anf_key]
            bridge.transfer_external_data_to_setup(ed_src, ss_name, target_component=transfer_component)
            ed_links.append({"from": ed_src, "to": ss_name, "leg": leg_name})

    # Step 3: Strict 1-to-1 chain Engineering Data sharing
    chain_links: List[Dict[str, str]] = []
    if len(ordered_ss) >= 2:
        ch_res = bridge.share_ed_chain(ordered_ss)
        chain_links = list(ch_res.get("links") or [])

    # Step 4: Import materials ONCE at chain head
    chain_head = ordered_ss[0]
    upserted_materials: List[str] = []
    for mat_kwargs in (materials or []):
        bridge.ed_upsert_material(system_name=chain_head, **mat_kwargs)
        upserted_materials.append(str(mat_kwargs.get("material_name", "")))

    # Step 5: Save & verify exact .wbpj XML chain topology
    out_abs = os.path.abspath(out_wbpj)
    save_res = bridge.save_project(wbpj_path=out_abs, overwrite=True)
    saved_ok = bool(save_res.get("saved")) if isinstance(save_res, dict) else bool(save_res)

    topo_ok, topo_errors = assert_chain_topology_file(out_abs, ordered_ss)
    status = "PASS" if (saved_ok and topo_ok) else ("FAIL_CHAIN_TOPOLOGY" if not topo_ok else "SAVE_FAILED")

    report = {
        "status": status,
        "built_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "wbpj_path": out_abs,
        "saved": saved_ok,
        "topology_ok": topo_ok,
        "topology_errors": topo_errors,
        "system_count": len(ed_records) + len(ordered_ss),
        "external_data_systems": ed_records,
        "system_map": system_map,
        "ordered_ss_systems": ordered_ss,
        "ed_transfer_links": ed_links,
        "chain_ed_links": chain_links,
        "chain_head": chain_head,
        "upserted_materials": upserted_materials,
    }
    report_path = os.path.join(os.path.dirname(out_abs), "build_report.json")
    os.makedirs(os.path.dirname(report_path), exist_ok=True)
    with open(report_path, "w", encoding="utf-8") as rf:
        json.dump(report, rf, ensure_ascii=False, indent=2)
    return report


def _self_test() -> int:
    xml_ok = (
        '<WorkbenchProject>'
        '<System name="SYS 1"><Component name="Engineering Data" /></System>'
        '<System name="SYS 2"><Component name="Engineering Data"><DataSharedFrom System="SYS 1" /></Component></System>'
        '</WorkbenchProject>'
    )
    ok, errs = verify_chain_topology_xml(xml_ok, ["SYS 1", "SYS 2"])
    assert ok and not errs
    print("[PASS] direct_build self-test")
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    raw = argv if argv is not None else sys.argv[1:]
    if "--self-test" in raw or "self-test" in raw:
        return _self_test()

    parser = argparse.ArgumentParser(description="Build multi-system chain-shared ED Workbench project.")
    parser.add_argument("--config", required=True, help="JSON config containing legs and optional materials.")
    parser.add_argument("--out", required=True, help="Output .wbpj path.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=18080)
    args = parser.parse_args(raw)

    from ai_controller.ansys_client import Ansys2020BridgeClient

    with open(args.config, "r", encoding="utf-8") as f:
        cfg = json.load(f)
    client = Ansys2020BridgeClient(host=args.host, port=args.port, timeout=900.0)
    rep = build_multi_direct_project(
        legs=cfg["legs"],
        out_wbpj=args.out,
        bridge=client,
        materials=cfg.get("materials"),
    )
    print(json.dumps(rep, ensure_ascii=False, indent=2))
    return 0 if rep["status"] == "PASS" else 2


if __name__ == "__main__":
    sys.exit(main())
