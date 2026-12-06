#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Ansys 2020 R2 Human-AI Co-building Full Closed-Loop PoC Verification Wizard

Usage:
  1. On Windows with Ansys 2020 R2, double-click `start_ansys_2020r2_bridge.bat`
     (Wait until Workbench GUI opens and top-right green HUD says "空闲 (人机共建就绪)").
  2. Run this script (on the same Windows PC or remotely from Mac/Linux):
       python3 ai_controller/poc_human_ai_collab.py --host 127.0.0.1 --port 18080
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import List

from ansys_client import Ansys2020BridgeClient, AnsysBridgeError


def _pretty(data: object) -> str:
    return json.dumps(data, indent=2, ensure_ascii=False)


def _banner(step_num: int, title: str) -> None:
    print("\n" + "=" * 76)
    print(f"  [阶段 {step_num}/5] {title}")
    print("=" * 76)


def run_poc(host: str, port: int) -> int:
    client = Ansys2020BridgeClient(host=host, port=port)

    # ------------------------------------------------------------------
    # Stage 1: Verify Live Non-Blocking Connection
    # ------------------------------------------------------------------
    _banner(1, "连接 Ansys Workbench 2020 R2 前台会话 (非阻塞握手)")
    try:
        ping_res = client.ping()
    except Exception as exc:
        print(f"[连接失败] 无法连接到 {host}:{port} -> {exc}")
        print("请确认已在 Windows 上运行 start_ansys_2020r2_bridge.bat，且防火墙允许该端口。")
        return 1

    print("[握手成功] Workbench 通信桥在线:")
    print(_pretty(ping_res))

    # ------------------------------------------------------------------
    # Stage 2: AI Creates Workbench System + Builds SpaceClaim Geometry
    # ------------------------------------------------------------------
    _banner(2, "AI 自动创建静力学系统 + 驱动前台 SpaceClaim 建模")
    input(">> 按 [Enter] 让 AI 自动创建 Static Structural 系统并打开 SpaceClaim 建模...")

    sys_res = client.create_static_structural(display_name="Human_AI_Cantilever")
    sys_name = sys_res["system_name"]
    print(f"[AI 已创建系统] {sys_name} ({sys_res['display_text']})")

    mats_before_resp = client.list_materials(system_name=sys_name)
    mats_before: List[str] = [m["name"] for m in mats_before_resp["materials"]]
    print(f"[初始材料列表] {mats_before}")

    print("[AI 正在驱动 SpaceClaim] 正在打开 SpaceClaim 前台窗口并生成 100x20x10mm 悬臂梁及命名选择...")
    sc_res = client.build_demo_beam_in_spaceclaim(
        length_mm=100.0,
        width_mm=20.0,
        height_mm=10.0,
        system_name=sys_name,
    )
    print("[SpaceClaim 建模完成]:")
    print(_pretty(sc_res))

    # ------------------------------------------------------------------
    # Stage 3: HUMAN-IN-THE-LOOP INTERVENTION (GUI Unlocked!)
    # ------------------------------------------------------------------
    _banner(3, "人工介入检查点 (GUI 完全不卡死，用户随时接管修改)")
    print("现在控制权已完全交还给你！请在 Ansys 前台界面中任意体验以下手动操作：")
    print("  1. 在 Workbench 中双击打开 [Engineering Data]：")
    print("     - 手动新建一个材料（例如命名为 My_Ti6Al4V 或 Custom_Alloy），")
    print("       勾选 Isotropic Elasticity 并填入弹性模量（如 1.1e11 Pa）与泊松比（如 0.34）；")
    print("     - 或者从 Engineering Data Sources 材料库中点击 '+' 添加任意新材料；")
    print("     - （如果你不想手敲，直接按回车，脚本也支持演示由 AI 替你补建材料）。")
    print("  2. 你也可以切到已打开的 SpaceClaim 窗口旋转查看模型与 Groups 面板里的 NS_FixedFace / NS_LoadFace。")
    input("\n>> 当你在 GUI 中完成手动修改后，按 [Enter] 让 AI 感知你的改动并接管后续流程...")

    # ------------------------------------------------------------------
    # Stage 4: AI State Perception (Read-before-Write)
    # ------------------------------------------------------------------
    _banner(4, "AI 状态探针感知人工改动 (Read-before-Write) + 自动同步刷新")
    proj_state = client.inspect_project()
    print("[AI 读取到最新项目状态]:")
    print(_pretty(proj_state))

    mats_after_resp = client.list_materials(system_name=sys_name)
    mats_after: List[str] = [m["name"] for m in mats_after_resp["materials"]]
    added_by_human = [m for m in mats_after if m not in mats_before]

    if added_by_human:
        chosen_material = added_by_human[-1]
        print(f"\n[AI 成功感知人工新增材料!] 检测到你手动添加了: {added_by_human}")
        print(f"-> AI 将自动选用你刚添加的材料: '{chosen_material}'")
    else:
        print("\n[提示] 未检测到新增材料名称（可能你修改了既有材料属性，或跳过了手动新建）。")
        choice = input(">> 是否让 AI 自动演示新增一种铝合金 'AI_Al6061_T6' 并使用它？[Y/n]: ").strip().lower()
        if choice in ("", "y", "yes"):
            created = client.create_isotropic_material(
                material_name="AI_Al6061_T6",
                density_kg_m3=2700.0,
                youngs_modulus_pa=6.89e10,
                poissons_ratio=0.33,
                system_name=sys_name,
            )
            chosen_material = created["created_material"]
            print(f"[AI 已自动补建材料] {chosen_material}")
        else:
            chosen_material = mats_after[0]
            print(f"-> 将继续使用现有材料: '{chosen_material}'")

    print("\n[AI 正在同步上游改动并打开前台 Mechanical 窗口 (Refresh + Edit Interactive)]...")
    sync_res = client.sync_and_open_mechanical(system_name=sys_name)
    print(_pretty(sync_res))

    mech_tree = client.inspect_mechanical(system_name=sys_name)
    print("[AI 读取当前 Mechanical 模型树]:")
    print(_pretty(mech_tree))

    # ------------------------------------------------------------------
    # Stage 5: AI Automated Mesh, BC Setup, Solve & Contour Activation
    # ------------------------------------------------------------------
    _banner(5, "AI 自动赋材质、划分网格、施加载荷求解并激活云图")
    input(f">> 按 [Enter] 让 AI 将材料设为 '{chosen_material}'，划分 5mm 网格，施加 -1000N 载荷并求解...")

    solve_res = client.setup_and_solve_beam(
        material_name=chosen_material,
        mesh_size_mm=5.0,
        force_z_newton=-1000.0,
        system_name=sys_name,
    )
    print("\n[求解完成! AI 提取的后处理结果]:")
    print(_pretty(solve_res))

    print("\n" + "=" * 76)
    print("  人机共建全流程闭环验证成功！")
    print("  现在你可以直接在已打开的 Mechanical 前台窗口查看等效应力云图，")
    print("  或者手动修改网格/载荷，随时再次通过脚本或 GUI 继续迭代！")
    print("=" * 76)
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(description="Ansys 2020 R2 Human-AI Co-building PoC Wizard")
    parser.add_argument("--host", default="127.0.0.1", help="Ansys Bridge IP (Windows workstation IP)")
    parser.add_argument("--port", type=int, default=18080, help="Ansys Bridge TCP port (default: 18080)")
    args = parser.parse_args()

    try:
        sys.exit(run_poc(args.host, args.port))
    except AnsysBridgeError as bridge_err:
        print(f"\n[Ansys 执行异常] {bridge_err}", file=sys.stderr)
        if bridge_err.remote_traceback:
            print("\n--- Ansys IronPython Traceback ---", file=sys.stderr)
            print(bridge_err.remote_traceback, file=sys.stderr)
        sys.exit(2)
    except KeyboardInterrupt:
        print("\n已取消运行。")
        sys.exit(130)


if __name__ == "__main__":
    main()
