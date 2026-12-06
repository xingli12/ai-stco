#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Ansys 2020 R2 Human-AI Co-building Full Closed-Loop PoC Verification Wizard (v2)

Usage:
  1. On Windows with Ansys 2020 R2:
     - Either install the ACT extension (`install_act_extension.bat`) and open Workbench,
     - Or run `start_ansys_2020r2_bridge.bat`.
  2. Run this script:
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


def run_poc(host: str, port: int, token: str = "") -> int:
    client = Ansys2020BridgeClient(host=host, port=port, auth_token=token)

    # ------------------------------------------------------------------
    # Stage 1: Verify Live Non-Blocking Connection & UI Timer Tick Count
    # ------------------------------------------------------------------
    _banner(1, "连接 Ansys Workbench 2020 R2 前台会话 (验证 UI Timer 心跳)")
    ping_res = client.ping()
    print("[握手成功] Workbench 通信桥在线 (tick_count > 0 即证明主线程 Timer 调度正常):")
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

    print("[AI 正在驱动 SpaceClaim] 打开 SpaceClaim 前台窗口并生成 100x20x10mm 悬臂梁及命名选择...")
    sc_res = client.build_demo_beam_in_spaceclaim(
        length_mm=100.0,
        width_mm=20.0,
        height_mm=10.0,
        keep_open=True,
        system_name=sys_name,
    )
    print("[SpaceClaim 建模完成]:")
    print(_pretty(sc_res))

    # ------------------------------------------------------------------
    # Stage 3: HUMAN-IN-THE-LOOP INTERVENTION (With Optional Hold Lock!)
    # ------------------------------------------------------------------
    _banner(3, "人工介入检查点 (支持右上角 [暂停人工独占] 锁与模态弹窗自动避让)")
    print("现在控制权已交还给你！请在 Ansys 前台界面中体验手动修改：")
    print("  1. (可选) 点击右上角悬浮窗的 [⏸ 人工独占] 按钮，体验硬件级挂起保护（改完记得点 [▶ 恢复 AI]）；")
    print("  2. 在 Workbench 中双击打开 [Engineering Data]：")
    print("     - 手动新建材料（如 My_Ti6Al4V），拖入 Isotropic Elasticity 填入 E=1.1e11 Pa, nu=0.34；")
    print("     - 或从材料库 '+' 添加任意材料（若直接回车跳过，脚本支持由 AI 自动演示创建铝合金）；")
    print("  3. 你也可以在已打开的 SpaceClaim 窗口检视几何与 NS_FixedFace / NS_LoadFace。")
    input("\n>> 完成手动修改（并确认未处于人工独占锁定态）后，按 [Enter] 让 AI 接管...")

    # ------------------------------------------------------------------
    # Stage 4: AI State Perception + Safe SpaceClaim Exit + Refresh + Open Mechanical
    # ------------------------------------------------------------------
    _banner(4, "AI 状态探针感知人工改动 + 安全释放几何锁并刷新打开 Mechanical")
    proj_state = client.inspect_project()
    print("[AI 读取到最新项目状态]:")
    print(_pretty(proj_state))

    mats_after_resp = client.list_materials(system_name=sys_name)
    mats_after: List[str] = [m["name"] for m in mats_after_resp["materials"]]
    added_by_human = [m for m in mats_after if m not in mats_before]

    if added_by_human:
        chosen_material = added_by_human[-1]
        print(f"\n[AI 成功感知人工新增材料!] 检测到你手动添加了: {added_by_human}")
        print(f"-> AI 将选用你刚添加的材料: '{chosen_material}'")
    else:
        print("\n[提示] 未检测到新增材料名。")
        choice = input(">> 是否让 AI 自动补建铝合金 'AI_Al6061_T6' (E=68.9 GPa) 并使用它？[Y/n]: ").strip().lower()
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
            print(f"-> 将使用现有材料: '{chosen_material}'")

    print("\n[AI 正在安全退出 SpaceClaim 释放几何锁 -> 执行 Model.Refresh() -> 打开前台 Mechanical]...")
    sync_res = client.sync_and_open_mechanical(system_name=sys_name)
    print(_pretty(sync_res))

    mech_tree = client.inspect_mechanical(system_name=sys_name)
    print("[AI 读取当前 Mechanical 模型树]:")
    print(_pretty(mech_tree))

    # ------------------------------------------------------------------
    # Stage 5: Zero-Restart Setup & Solve Inside Live Mechanical Session
    # ------------------------------------------------------------------
    _banner(5, "AI 在已打开的 Mechanical 内零重启赋材质、划分网格、求解并激活云图")
    input(f">> 按 [Enter] 让 AI 将材料设为 '{chosen_material}'，划分 5mm 网格，施加 -1000N 载荷并求解...")

    solve_res = client.setup_and_solve_beam(
        material_name=chosen_material,
        mesh_size_mm=5.0,
        force_z_newton=-1000.0,
        force_refresh=False,
        system_name=sys_name,
    )
    print("\n[求解完成! AI 提取的后处理结果]:")
    print(_pretty(solve_res))
    print("\n[理论量级参考 (100x20x10mm 悬臂梁, -1000N 端载)]:")
    print("  名义固端弯曲应力 sigma = 6*F*L/(b*h^2) = 300 MPa (局部集中力/泊松效应下三维有限元极值通常略高)")
    print("  欧拉梁理论端挠度 delta = 1.00 mm (钢 200GPa) / 1.82 mm (钛 110GPa) / 2.90 mm (铝 68.9GPa)")

    print("\n" + "=" * 76)
    print("  人机共建全流程闭环验证完成！Mechanical 窗口保持打开，可直接检视云图或继续多轮调参。")
    print("=" * 76)
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(description="Ansys 2020 R2 Human-AI Co-building PoC Wizard v2")
    parser.add_argument("--host", default="127.0.0.1", help="Ansys Bridge IP (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=18080, help="Ansys Bridge TCP port (default: 18080)")
    parser.add_argument("--token", default="", help="Optional shared secret token (ANSYS_BRIDGE_TOKEN)")
    args = parser.parse_args()

    try:
        sys.exit(run_poc(args.host, args.port, args.token))
    except AnsysBridgeError as bridge_err:
        print(f"\n[Ansys 通信/执行异常] {bridge_err}", file=sys.stderr)
        if bridge_err.remote_traceback:
            print("\n--- Ansys IronPython / Subprocess Traceback ---", file=sys.stderr)
            print(bridge_err.remote_traceback, file=sys.stderr)
        sys.exit(2)
    except KeyboardInterrupt:
        print("\n已取消运行。")
        sys.exit(130)


if __name__ == "__main__":
    main()
